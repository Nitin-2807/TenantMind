"""Request-scoped FastAPI dependencies.

Several kinds live here, and keeping them in one module is deliberate:
:func:`get_current_identity` establishes *who* the caller is, :data:`AppSettings`
hands a route its configuration, and :func:`get_file_store` builds the document
store that route will write into. The retrieval side adds three more of the same
shape — :func:`get_embedding_provider`, :func:`get_generation_provider` and
:data:`VectorStore` — so that a handler takes what it needs as parameters rather
than reaching for module-level state.

:func:`get_file_store` was the first dependency here that builds a resource, and is
here for the same reason the other two authentication/config dependencies are:
``storage_root`` is a live setting, and a test that uploads a document must be able
to redirect it. It is also the only one whose construction is side-effect free, which
its docstring records. The three retrieval dependencies build heavier objects — a
cached Qdrant store, two providers — and each exists for the same overriding reason:
every one of them is chosen by configuration or by an interface with several
implementations, so a test has to be able to substitute its own through
``app.dependency_overrides`` rather than mutating process state.

``get_current_identity`` is the only door into tenant-scoped application code.
It answers one question — *who is this request, and which tenant do they belong
to?* — and it answers it from a verified bearer token and nothing else.

Authentication versus authorization
----------------------------------
These are deliberately different functions and this module does not contain the
second one:

* **Authentication** (:func:`get_current_identity`) proves *who*. It verifies a
  signature, an expiry, a token type and a claim shape, then returns an
  :class:`~app.core.identity.AuthenticatedIdentity`.
* **Authorization** — *what they may do* — is route-level RBAC over
  ``identity.role``, and belongs to Phase 2 Step 3. Nothing here checks a role,
  and no function in this module should grow one: a dependency that both
  authenticates and authorizes is impossible to reuse in a route that needs
  authentication but a different role rule.

Why ``auto_error=False``
------------------------
FastAPI's :class:`~fastapi.HTTPBearer` can raise its own ``403`` for a missing
or malformed header. This dependency sets ``auto_error=False`` and raises a
single ``401`` itself, for two reasons: ``401`` is the correct status for a
missing credential (``403`` means "authenticated, but not allowed", which is
false here), and one uniform failure is what keeps the reason — absent header,
bad scheme, bad signature, expired, wrong type — from becoming an oracle.

What is not in the error
-----------------------
The detail string is a single fixed sentence. It never contains a PyJWT
exception type, a claim name, a token fragment, a user id, or a database error.
:func:`app.core.security.decode_token` raises with the precise reason in its
message precisely so it can be *logged*; this module logs it and returns
nothing. Operators need it; an attacker does not.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.identity import AuthenticatedIdentity
from app.core.security import TokenValidationError
from app.db.session import DbSession
from app.models.user import User
from app.rag.embeddings import (
    EmbeddingProvider,
    EmbeddingProviderUnavailable,
    build_embedding_provider,
)
from app.rag.generation import (
    MODEL_COOLDOWNS,
    GeminiGenerationProvider,
    GenerationProvider,
    GenerationProviderUnavailable,
    ResilientGenerationProvider,
    build_generation_provider,
)
from app.rag.verification import AnswerVerifier
from app.storage.local import LocalFileStore
from app.storage.qdrant import QdrantVectorStore
from app.storage.qdrant import get_vector_store as build_cached_vector_store

#: The single message returned for every authentication failure.
UNAUTHORIZED_DETAIL = "Could not validate credentials"

#: Attached to the 401 so a client knows which scheme to retry with, per
#: RFC 6750 §3.
WWW_AUTHENTICATE_VALUE = "Bearer"

_logger = logging.getLogger(__name__)

#: Scheme extraction only. ``auto_error=False`` is required, not stylistic:
#: with the default ``True`` FastAPI raises its own ``403`` before this
#: function runs, which would both use the wrong status code and let the
#: "missing vs malformed header" distinction leak.
_bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAccessToken",
    description=(
        "A TenantMind access token. Obtain it from the login exchange; do not "
        "construct one."
    ),
)


def get_current_identity(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(_bearer_scheme),
    ],
    app_settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedIdentity:
    """Resolve the caller's identity from a bearer access token.

    Args:
        credentials: injected by :class:`~fastapi.HTTPBearer`. ``None`` when no
            ``Authorization`` header was sent, or when the scheme was not
            ``Bearer``.
        app_settings: injected by :func:`app.core.config.get_settings`. Taken
            by dependency injection rather than read from a module global, so a
            test substitutes a known configuration through
            ``app.dependency_overrides`` instead of mutating process state.

    Returns:
        The verified :class:`~app.core.identity.AuthenticatedIdentity`. Its
        ``tenant_id`` is the tenant context for the rest of the request, and it
        came from a signed claim — never from the request body, a header, or a
        query parameter.

    Raises:
        fastapi.HTTPException: ``401`` for every authentication failure. The
            ``WWW-Authenticate`` header is always set.
    """
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=UNAUTHORIZED_DETAIL,
        headers={"WWW-Authenticate": WWW_AUTHENTICATE_VALUE},
    )

    if credentials is None or not credentials.credentials:
        raise unauthorized
    if credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        return AuthenticatedIdentity.from_access_token(
            credentials.credentials, app_settings=app_settings
        )
    except TokenValidationError as exc:
        # Log the reason, return nothing. `exc` carries the PyJWT exception
        # type and which claim failed, which is exactly what is wanted in a log
        # and exactly what must not reach the client.
        _logger.warning("access token rejected: %s", exc)
        raise unauthorized from exc


def get_live_identity(
    identity: Annotated[AuthenticatedIdentity, Depends(get_current_identity)],
    session: Session = DbSession,
) -> AuthenticatedIdentity:
    """The token's identity, confirmed against the user's current row.

    The token proves who the caller *was* when it was issued. Before this check,
    a removed or deactivated user, or one whose role had just been lowered, kept
    their old access until the token expired (up to 15 minutes). This costs one
    primary-key lookup per request.

    The role is still the token's. A token whose role no longer matches the user
    is refused rather than silently upgraded or downgraded; the client's refresh
    then issues one with the current role (a role change also revokes refresh
    tokens, so in practice the user signs in again). Every role-guarded route
    reaches this through :func:`app.api.rbac.require_role`.

    Raises:
        fastapi.HTTPException: the same ``401`` as any other authentication failure.
    """
    user = session.get(User, identity.user_id)
    if user is None or user.tenant_id != identity.tenant_id:
        reason: str | None = "the user no longer exists in this tenant"
    elif not user.is_active:
        reason = "the user is deactivated"
    elif user.role != identity.role:
        reason = "the user's role has changed since the token was issued"
    else:
        reason = None
    if reason is not None:
        _logger.warning("access token rejected: %s", reason)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=UNAUTHORIZED_DETAIL,
            headers={"WWW-Authenticate": WWW_AUTHENTICATE_VALUE},
        )
    return identity


#: The annotated form to use as a route parameter type. Declared here rather
#: than repeated per route so that every protected endpoint depends on the same
#: function object, which is what makes
#: ``app.dependency_overrides[get_current_identity]`` work in tests.
CurrentIdentity = Annotated[AuthenticatedIdentity, Depends(get_current_identity)]

#: :data:`CurrentIdentity`, additionally confirmed against the user's current row
#: (exists, active, same role). What :func:`app.api.rbac.require_role` uses.
LiveIdentity = Annotated[AuthenticatedIdentity, Depends(get_live_identity)]

#: The annotated form for a route that needs the application settings but does
#: not need an identity — the unauthenticated endpoints.
#:
#: The same optional-settings-by-dependency-injection argument that applies to
#: :func:`get_current_identity` applies here: a handler that read
#: :data:`app.core.config.settings` directly would be untestable without mutating
#: process state, because ``app.dependency_overrides[get_settings]`` could not
#: reach it. Declared with ``Annotated`` rather than as a ``= Depends(...)``
#: default so the call is not made in a default argument value, which is a
#: FastAPI pattern the linter rightly flags (B008).
AppSettings = Annotated[Settings, Depends(get_settings)]


def get_file_store(app_settings: AppSettings) -> LocalFileStore:
    """Build the document store for this request.

    Present as a dependency rather than constructed inside the handler for one
    reason that is about testability: ``storage_root`` is now a *live* setting, so
    a test that exercises upload or delete has to redirect it. A handler calling
    ``LocalFileStore(app_settings.storage_root)`` internally could only be
    redirected by mutating settings inside the handler's own process, whereas
    ``app.dependency_overrides[get_file_store]`` lets a test supply a store over
    ``tmp_path`` outright — which is also how the rest of this project avoids
    writing to the developer's real ``storage/`` directory during a test run.

    A store is cheap: it resolves one path in ``__init__`` and creates no directory
    until something is written, so building one per request costs a path resolution
    and no filesystem mutation.

    Args:
        app_settings: injected by :func:`app.core.config.get_settings`, so the
            resolved :attr:`~app.core.config.Settings.storage_root` follows the
            same override path as every other setting.
    """
    return LocalFileStore(app_settings.storage_root)


#: The annotated form for a route that needs the document store.
FileStore = Annotated[LocalFileStore, Depends(get_file_store)]


class _UnavailableEmbeddingProvider(EmbeddingProvider):
    """Stands in for a provider that could not be built, failing only when used.

    Raising from the dependency itself turned a missing API key into a bare ``500``:
    FastAPI resolves dependencies before the route body runs, so the route's own
    ``EmbeddingError`` -> ``503`` mapping never saw it. Deferring the failure to the
    first ``embed_texts`` call lets the route report it as the ``503`` it documents,
    and lets requests that never embed (a cache hit) still succeed.
    """

    def __init__(self, app_settings: Settings, error: EmbeddingProviderUnavailable) -> None:
        self._dimensions = app_settings.embedding_dimension
        self._model_name = app_settings.embedding_model
        self._error = error

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise self._error


class _UnavailableGenerationProvider(GenerationProvider):
    """The generation counterpart of :class:`_UnavailableEmbeddingProvider`.

    A question with no matching documents is answered without calling the model, so
    it keeps working when no generation key is configured; only a request that
    reaches ``generate`` fails, and it fails as the route's documented ``503``.
    """

    def __init__(self, app_settings: Settings, error: GenerationProviderUnavailable) -> None:
        self._model_name = app_settings.llm_model
        self._error = error

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate(self, *, instructions: str, question: str, evidence: str) -> str:
        raise self._error


def get_embedding_provider(app_settings: AppSettings) -> EmbeddingProvider:
    """Build the embedding provider this request's retrieval will use.

    The read-side counterpart to :func:`app.rag.embeddings.build_embedding_provider`'s
    ingestion caller, and a dependency for the reason :func:`get_file_store` is one: the
    provider is chosen by configuration (``embedding_provider``), so a test that needs
    retrieval to work offline must be able to redirect it without mutating process state.
    ``app.dependency_overrides[get_embedding_provider]`` does that; constructing the
    provider inside the handler or the service could not.

    A provider that cannot be built (no credential) is returned as a stand-in that
    raises :class:`EmbeddingProviderUnavailable` when used, so the route surfaces it
    as a ``503`` rather than a ``500``: it is a deployment misconfiguration, not a
    fault in the request.
    """
    try:
        return build_embedding_provider(app_settings)
    except EmbeddingProviderUnavailable as exc:
        return _UnavailableEmbeddingProvider(app_settings, exc)


def get_generation_provider(app_settings: AppSettings) -> GenerationProvider:
    """Build the generation provider this request's answer will come from.

    Present so a test can supply a deterministic provider — see
    ``tests/generation.py`` — and so ``POST /query`` never constructs one inline. The
    Gemini provider makes no network call until :meth:`GenerationProvider.generate` is
    invoked, so this is a cheap object to build per request; it is not cached the way
    :func:`app.storage.qdrant.get_vector_store` is, and the difference is deliberate.

    With no API key configured, a stand-in is returned that raises
    :class:`GenerationProviderUnavailable` from ``generate``; see
    :class:`_UnavailableGenerationProvider`.
    """
    try:
        return build_generation_provider(app_settings)
    except GenerationProviderUnavailable as exc:
        return _UnavailableGenerationProvider(app_settings, exc)


def get_vector_store(app_settings: AppSettings) -> QdrantVectorStore:
    """Hand the request the process-wide store, resolving settings by injection.

    This is a one-line wrapper, and it exists because of a defect it fixes rather than
    for any symmetry with the three dependencies above.

    :func:`app.storage.qdrant.get_vector_store` is the cached *factory*: it takes the
    settings object as an ordinary argument, because
    :mod:`app.services.ingestion` calls it directly and that call must keep working.
    Used directly as a FastAPI dependency it is a fault, and a silent one. A dependency
    parameter that is a plain pydantic model is not an error — FastAPI treats it as
    *another request body field*. So ``Annotated[QdrantVectorStore,
    Depends(get_vector_store)]`` produced an implicit body model containing the handler's
    own body plus a required ``settings`` field, and ``POST /query`` answered ``422`` for
    every request a client could correctly send. Nothing raised; the OpenAPI document
    simply described a two-field body that no caller could satisfy, and only a request
    through the real application would ever notice.

    The wrapper's parameter is :data:`AppSettings`, so ``Depends(get_settings)`` is what
    fills it, exactly as for :func:`get_file_store`. This module is the layer that knows
    about dependency injection, and the fix is placed here rather than by importing
    ``fastapi`` into :mod:`app.storage.qdrant`, which has to stay usable from ingestion
    and from a script.

    Args:
        app_settings: injected by :func:`app.core.config.get_settings`, so the store is
            built from the same settings object every other dependency sees — including
            a test's ``dependency_overrides[get_settings]``.
    """
    return build_cached_vector_store(app_settings)


#: The annotated provider forms for a route that retrieves or generates.
#:
#: Declared with :data:`Annotated` for the reason :data:`AppSettings` documents: a
#: dependency called in a default argument value is a FastAPI pattern the linter rightly
#: flags (B008), and building these in a handler body would put them beyond the reach of
#: ``dependency_overrides``.
EmbeddingProviderDep = Annotated[EmbeddingProvider, Depends(get_embedding_provider)]
GenerationProviderDep = Annotated[GenerationProvider, Depends(get_generation_provider)]


def get_answer_verifier(app_settings: AppSettings) -> AnswerVerifier | None:
    """The second model that checks answers, or ``None`` when verification is off.

    Off when ``answer_verification_enabled`` is false or no Gemini key is set (the
    main model would fail too, with its own ``503``). One attempt, no fallback: a
    checker that cannot answer quickly returns ``not_checked`` and the answer is
    kept, so verification can never turn an answer into an error.
    """
    key = app_settings.gemini_api_key
    if (
        not app_settings.answer_verification_enabled
        or key is None
        or not key.get_secret_value().strip()
    ):
        return None
    # Wrapped only for the shared cooldowns: one attempt, no fallback, but a checker
    # model that just answered "rate-limited, retry in N seconds" is skipped (verdict
    # ``not_checked``) instead of being called again on every answer.
    return AnswerVerifier(
        ResilientGenerationProvider(
            [
                GeminiGenerationProvider(
                    app_settings.model_copy(
                        update={"llm_model": app_settings.answer_verification_model}
                    )
                )
            ],
            retries=0,
            cooldowns=MODEL_COOLDOWNS,
        )
    )


#: The annotated form for a route that verifies answers.
AnswerVerifierDep = Annotated[AnswerVerifier | None, Depends(get_answer_verifier)]
VectorStore = Annotated[QdrantVectorStore, Depends(get_vector_store)]