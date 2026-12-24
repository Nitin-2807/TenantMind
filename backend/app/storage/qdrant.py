"""The tenant-scoped Qdrant vector store (Phase 2.5).

One collection per tenant, named :func:`collection_name_for` — ``tenant_<uuid hex>`` —
created at :attr:`~app.core.config.Settings.embedding_dimension` with the Cosine metric.
A tenant's search can therefore only ever reach its own collection: isolation is a
property of *which collection is addressed*, not of a filter somebody has to remember.

This module does I/O and nothing else. Point identity and payload shape live in
:mod:`app.rag.vectors`; this module translates finished :class:`VectorPoint` objects
into client calls and translates every client failure into a :class:`VectorStoreError`
whose message names the operation and the exception class, never collection contents.

Width checks happen *before* the network is touched. A collection cannot be resized,
so a configured width that disagrees with an existing collection is refused with
:class:`VectorDimensionMismatch` rather than written into.
"""

from __future__ import annotations

import functools
import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from qdrant_client import QdrantClient, models
from qdrant_client.common import client_exceptions
from qdrant_client.http import exceptions as http_exceptions

from app.core.config import Settings
from app.models.user import UserRole
from app.rag.vectors import (
    PAYLOAD_ALLOWED_ROLES,
    PAYLOAD_CHUNK_INDEX,
    PAYLOAD_DOCUMENT_ID,
    PAYLOAD_TENANT_ID,
    VectorPoint,
    payload_for,
    point_id,
)

logger = logging.getLogger(__name__)

#: Every collection this project creates starts with this, so an operator can tell
#: TenantMind's collections from anything else on a shared server.
COLLECTION_PREFIX: Final = "tenant_"

#: The metric every collection is created with.
DISTANCE_METRIC: Final = models.Distance.COSINE

#: Payload indexes created on every collection. ``document_id`` and ``chunk_index``
#: serve deletes, counts and ordered scrolls; ``tenant_id`` serves the exhaustiveness
#: check; ``allowed_roles`` serves the role filter every search sends.
PAYLOAD_INDEXES: Final[dict[str, models.PayloadSchemaType]] = {
    PAYLOAD_DOCUMENT_ID: models.PayloadSchemaType.KEYWORD,
    PAYLOAD_TENANT_ID: models.PayloadSchemaType.KEYWORD,
    PAYLOAD_CHUNK_INDEX: models.PayloadSchemaType.INTEGER,
    PAYLOAD_ALLOWED_ROLES: models.PayloadSchemaType.KEYWORD,
}

#: What the client raises for a transport, server or local-validation failure. Not
#: ``Exception``: a ``TypeError`` from a changed signature is a bug and must propagate.
CLIENT_FAILURES: Final[tuple[type[BaseException], ...]] = (
    http_exceptions.ApiException,
    client_exceptions.QdrantException,
)

#: After losing a create race, how many more times to try describing the collection,
#: and how long to wait between tries. Qdrant 1.19 makes a just-created collection
#: visible to ``collection_exists`` slightly before it can be described.
SETTLE_ATTEMPTS: Final = 20
SETTLE_INTERVAL_SECONDS: Final = 0.05

#: Upper bound on chunks read back for one document in a single scroll.
SCROLL_LIMIT: Final = 50_000

_HTTP_CONFLICT: Final = 409


class VectorStoreError(RuntimeError):
    """A vector-store operation failed. The message carries no tenant content."""


class VectorDimensionMismatch(VectorStoreError):
    """A vector, or an existing collection, is not as wide as the configuration.

    A configuration-class fault: retrying cannot change a width.
    """


@dataclass(frozen=True, slots=True)
class CollectionInfo:
    """What Qdrant reports about one collection.

    ``points`` is ``None`` when Qdrant reports the count as approximate, because an
    approximate figure presented as exact is worse than no figure.
    """

    name: str
    vector_size: int | None
    distance: str | None
    points: int | None
    payload_schema: dict[str, Any] | None = None


def collection_name_for(tenant_id: uuid.UUID) -> str:
    """The collection holding ``tenant_id``'s vectors."""
    return f"{COLLECTION_PREFIX}{tenant_id.hex}"


def build_vector_point(
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    chunk_index: int,
    page: int | None,
    text: str,
    allowed_roles: list[str] | None,
    filename: str,
    vector: Sequence[float],
) -> VectorPoint:
    """Build one point, deriving its id and payload from the same arguments."""
    payload = payload_for(
        tenant_id=tenant_id,
        document_id=document_id,
        chunk_index=chunk_index,
        page=page,
        text=text,
        allowed_roles=allowed_roles,
        filename=filename,
    )
    return VectorPoint(
        id=point_id(tenant_id=tenant_id, document_id=document_id, chunk_index=chunk_index),
        vector=[float(component) for component in vector],
        payload=payload,
    )


def _failure(action: str, exc: BaseException) -> VectorStoreError:
    return VectorStoreError(f"{action} ({type(exc).__name__})")


def _document_condition(document_id: uuid.UUID) -> models.FieldCondition:
    return models.FieldCondition(
        key=PAYLOAD_DOCUMENT_ID, match=models.MatchValue(value=str(document_id))
    )


def _role_filter(role: UserRole) -> models.Filter:
    """``allowed_roles`` is null (unrestricted) **or** contains the caller's role.

    Two ``should`` clauses: Qdrant's disjunction. An empty list matches neither.
    """
    return models.Filter(
        should=[
            models.IsNullCondition(is_null=models.PayloadField(key=PAYLOAD_ALLOWED_ROLES)),
            models.FieldCondition(
                key=PAYLOAD_ALLOWED_ROLES, match=models.MatchAny(any=[role.value])
            ),
        ]
    )


class QdrantVectorStore:
    """Reads and writes tenant vectors in Qdrant."""

    def __init__(self, settings: Settings, *, client: QdrantClient | None = None) -> None:
        self._dimension = settings.embedding_dimension
        self._url = settings.qdrant_url
        self._client = client if client is not None else self._build_client(settings)

    @staticmethod
    def _build_client(settings: Settings) -> QdrantClient:
        """Build the real client. The API key is passed through and never kept."""
        api_key = (
            settings.qdrant_api_key.get_secret_value()
            if settings.qdrant_api_key is not None
            else None
        )
        return QdrantClient(
            url=settings.qdrant_url,
            api_key=api_key or None,
            timeout=settings.qdrant_timeout_seconds,
            check_compatibility=False,
        )

    @property
    def dimension(self) -> int:
        """The configured vector width."""
        return self._dimension

    def __repr__(self) -> str:
        return f"QdrantVectorStore(url={self._url!r}, dimension={self._dimension})"

    def close(self) -> None:
        """Release the client's connections."""
        self._client.close()

    # ---------------------------------------------------------------- probes

    @property
    def is_available(self) -> bool:
        """Whether Qdrant answers at all. A client failure is ``False``, not a raise."""
        try:
            self._client.get_collections()
        except CLIENT_FAILURES as exc:
            logger.debug("qdrant availability probe failed: %s", exc)
            return False
        return True

    def _exists(self, name: str) -> bool:
        try:
            return bool(self._client.collection_exists(collection_name=name))
        except CLIENT_FAILURES as exc:
            raise _failure("the vector store could not be reached", exc) from exc

    def collection_exists(self, tenant_id: uuid.UUID) -> bool:
        """Whether ``tenant_id`` has a collection.

        Raises:
            VectorStoreError: Qdrant could not be reached — never reported as ``False``.
        """
        return self._exists(collection_name_for(tenant_id))

    # ------------------------------------------------------------ describing

    def _describe(self, name: str) -> CollectionInfo:
        info = self._client.get_collection(collection_name=name)
        vectors = info.config.params.vectors
        size: int | None = None
        distance: str | None = None
        if isinstance(vectors, models.VectorParams):
            size = vectors.size
            distance = str(getattr(vectors.distance, "value", vectors.distance))
        approximate = bool(getattr(info, "points_count_approximate", False))
        points = None if approximate else info.points_count
        schema = getattr(info, "payload_schema", None)
        return CollectionInfo(
            name=name,
            vector_size=size,
            distance=distance,
            points=points,
            payload_schema=dict(schema) if isinstance(schema, dict) else None,
        )

    def describe_collection(self, tenant_id: uuid.UUID) -> CollectionInfo:
        """Describe ``tenant_id``'s collection.

        Raises:
            VectorStoreError: there is no collection, or it could not be described.
        """
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            raise VectorStoreError("there is no vector collection for this tenant")
        try:
            return self._describe(name)
        except CLIENT_FAILURES as exc:
            raise _failure("the vector collection could not be described", exc) from exc

    def _describe_after_race(self, name: str) -> CollectionInfo:
        """Describe a collection another worker has just created, waiting it out."""
        for attempt in range(SETTLE_ATTEMPTS + 1):
            try:
                return self._describe(name)
            except CLIENT_FAILURES as exc:
                if attempt == SETTLE_ATTEMPTS:
                    raise _failure(
                        "the vector collection could not be described", exc
                    ) from exc
                time.sleep(SETTLE_INTERVAL_SECONDS)
        raise AssertionError("unreachable")  # pragma: no cover

    def _check_width(self, info: CollectionInfo) -> None:
        if info.vector_size is not None and info.vector_size != self._dimension:
            raise VectorDimensionMismatch(
                f"the existing vector collection holds {info.vector_size}-dimensional "
                f"vectors, but EMBEDDING_DIMENSION is {self._dimension}. A collection "
                "cannot be resized: revert the setting, or delete the collection and "
                "re-ingest this tenant's documents"
            )

    # -------------------------------------------------------------- creating

    def ensure_collection(self, tenant_id: uuid.UUID) -> str:
        """Create ``tenant_id``'s collection if needed and return its name.

        Idempotent, and a lost create race is not an error. Payload indexes are
        attempted every time; a failed index is logged, never fatal.

        Raises:
            VectorDimensionMismatch: an existing collection has another width.
            VectorStoreError: the collection could not be created or described.
        """
        name = collection_name_for(tenant_id)
        created = False
        lost_race = False
        if not self._exists(name):
            try:
                self._client.create_collection(
                    collection_name=name,
                    vectors_config=models.VectorParams(
                        size=self._dimension, distance=DISTANCE_METRIC
                    ),
                )
                created = True
            except http_exceptions.UnexpectedResponse as exc:
                if exc.status_code != _HTTP_CONFLICT:
                    raise _failure(
                        "the vector collection could not be created", exc
                    ) from exc
                lost_race = True
            except CLIENT_FAILURES as exc:
                raise _failure("the vector collection could not be created", exc) from exc

        if lost_race:
            self._check_width(self._describe_after_race(name))
        elif not created:
            try:
                info = self._describe(name)
            except CLIENT_FAILURES as exc:
                raise _failure(
                    "the vector collection could not be described", exc
                ) from exc
            self._check_width(info)

        self._ensure_indexes(name)
        return name

    def _ensure_indexes(self, name: str) -> None:
        for field, schema in PAYLOAD_INDEXES.items():
            try:
                self._client.create_payload_index(
                    collection_name=name, field_name=field, field_schema=schema
                )
            except CLIENT_FAILURES as exc:
                # Usually "already exists". An index speeds a filter up; its absence
                # never changes a result, so it must not fail an ingestion.
                logger.debug("payload index on %s not created: %s", field, type(exc).__name__)

    def delete_collection(self, tenant_id: uuid.UUID) -> bool:
        """Delete ``tenant_id``'s collection. Returns whether there was one."""
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return False
        try:
            self._client.delete_collection(collection_name=name)
        except CLIENT_FAILURES as exc:
            raise _failure("the vector collection could not be deleted", exc) from exc
        return True

    # --------------------------------------------------------------- writing

    def _check_vector(self, vector: Sequence[float], *, label: str) -> None:
        if len(vector) != self._dimension:
            raise VectorDimensionMismatch(
                f"{label} is {len(vector)} wide, but the collection is "
                f"{self._dimension}-dimensional"
            )

    def upsert_points(self, tenant_id: uuid.UUID, points: Sequence[VectorPoint]) -> int:
        """Write ``points`` into ``tenant_id``'s collection, waiting for them to land.

        Every width is checked before anything is sent, so a bad batch writes nothing.

        Returns:
            The number of points written.
        """
        if not points:
            raise VectorStoreError("refusing to upsert zero points")
        for position, point in enumerate(points):
            self._check_vector(point.vector, label=f"point {position}")
        structs = [
            models.PointStruct(id=point.id, vector=list(point.vector), payload=point.payload)
            for point in points
        ]
        try:
            self._client.upsert(
                collection_name=collection_name_for(tenant_id), points=structs, wait=True
            )
        except CLIENT_FAILURES as exc:
            raise _failure(f"{len(points)} vector point(s) could not be written", exc) from exc
        return len(points)

    # -------------------------------------------------------------- deleting

    def _count(self, name: str, count_filter: models.Filter) -> int:
        try:
            result = self._client.count(
                collection_name=name, count_filter=count_filter, exact=True
            )
        except CLIENT_FAILURES as exc:
            raise _failure("the vector points could not be counted", exc) from exc
        return int(result.count)

    def _delete(self, name: str, selector: models.Filter) -> None:
        try:
            self._client.delete(
                collection_name=name,
                points_selector=models.FilterSelector(filter=selector),
                wait=True,
            )
        except CLIENT_FAILURES as exc:
            raise _failure("the vector points could not be deleted", exc) from exc

    def delete_document_points(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> int:
        """Remove every point of one document. Returns how many there were."""
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return 0
        selector = models.Filter(must=[_document_condition(document_id)])
        existing = self._count(name, selector)
        self._delete(name, selector)
        return existing

    def delete_stale_points(
        self, tenant_id: uuid.UUID, document_id: uuid.UUID, *, keep_below_index: int
    ) -> int:
        """Remove one document's points at ``chunk_index >= keep_below_index``.

        Returns:
            How many points the document holds afterwards.
        """
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return 0
        self._delete(
            name,
            models.Filter(
                must=[
                    _document_condition(document_id),
                    models.FieldCondition(
                        key=PAYLOAD_CHUNK_INDEX, range=models.Range(gte=keep_below_index)
                    ),
                ]
            ),
        )
        # Through the public counter, so there is one definition of "how many
        # points this document holds" for the orchestrator to verify against.
        return self.count_points_for_document(tenant_id, document_id)

    # --------------------------------------------------------------- reading

    def count_points_for_document(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> int:
        """Exact number of points one document holds."""
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return 0
        return self._count(name, models.Filter(must=[_document_condition(document_id)]))

    def scroll_document_points(
        self, tenant_id: uuid.UUID, document_id: uuid.UUID, *, limit: int = SCROLL_LIMIT
    ) -> list[models.Record]:
        """One document's points, payloads and vectors, ordered by ``chunk_index``."""
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return []
        try:
            records, _next = self._client.scroll(
                collection_name=name,
                scroll_filter=models.Filter(must=[_document_condition(document_id)]),
                limit=limit,
                with_payload=True,
                with_vectors=True,
                order_by=models.OrderBy(key=PAYLOAD_CHUNK_INDEX, direction=models.Direction.ASC),
            )
        except CLIENT_FAILURES as exc:
            raise _failure("the document's vector points could not be read", exc) from exc
        return list(records)

    def search_points(
        self,
        tenant_id: uuid.UUID,
        *,
        vector: Sequence[float],
        limit: int,
        role: UserRole,
    ) -> list[models.ScoredPoint]:
        """The ``limit`` nearest points ``role`` may see, nearest first.

        Ties are broken by point id, so the same query returns the same order.
        """
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        self._check_vector(vector, label="the query vector")
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return []
        try:
            response = self._client.query_points(
                collection_name=name,
                query=list(vector),
                query_filter=_role_filter(role),
                limit=limit,
                with_payload=True,
                with_vectors=False,
            )
        except CLIENT_FAILURES as exc:
            raise _failure("the vector collection could not be searched", exc) from exc
        hits = list(response.points)
        hits.sort(key=lambda hit: (-hit.score, str(hit.id)))
        return hits

    def payload_tenant_id_is_exhaustive(self, tenant_id: uuid.UUID) -> bool:
        """Whether every point in the collection carries this tenant's id."""
        name = collection_name_for(tenant_id)
        if not self._exists(name):
            return True
        total = self._count(name, models.Filter())
        own = self._count(
            name,
            models.Filter(
                must=[
                    models.FieldCondition(
                        key=PAYLOAD_TENANT_ID, match=models.MatchValue(value=str(tenant_id))
                    )
                ]
            ),
        )
        return total == own


@functools.cache
def get_vector_store(settings: Settings) -> QdrantVectorStore:
    """The process-wide store for ``settings``. Building it opens no connection."""
    return QdrantVectorStore(settings)
