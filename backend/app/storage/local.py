"""Tenant-scoped document storage on the local filesystem (Phase 2.4).

Layout::

    <root>/<tenant uuid hex>/<storage key>

The central rule is that **no client-supplied string ever becomes a path
component**. The tenant directory is the tenant's UUID in lowercase hex, which
comes from a verified identity; the file name is a storage key this module mints
itself (:meth:`LocalFileStore.new_storage_key`) and that the database holds. Every
key is checked against :data:`STORAGE_KEY_PATTERN` before a path is built, and
every built path is checked, after symlink resolution, to sit inside the tenant's
own directory under the resolved root. A value that fails either check is
refused; there is no third outcome.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Final

#: A storage key is a UUID4 in its 32-character lowercase hex form.
STORAGE_KEY_MAX_LENGTH: Final = 32

#: ``\A``/``\Z`` rather than ``^``/``$``: ``$`` matches before a trailing
#: newline, and a key that can be written one way and looked up another is the
#: class of bug this prevents.
STORAGE_KEY_PATTERN: Final = re.compile(r"\A[0-9a-f]{32}\Z")

#: How much of an upload is held in memory at once while it is written.
WRITE_CHUNK_BYTES: Final = 64 * 1024


class StorageKeyError(ValueError):
    """A value that is not a valid storage key reached the store."""


class InvalidStorageKeyError(StorageKeyError):
    """The key does not match :data:`STORAGE_KEY_PATTERN`."""


class StorageContainmentError(RuntimeError):
    """A built path resolved outside the tenant's directory.

    Not a :class:`StorageKeyError`: the key was fine, and the configured layout is
    not where it claims to be — a different problem with a different fix.
    """


class StoredObjectMissingError(LookupError):
    """A document row references an object that is not on disk.

    Deliberately not an :class:`OSError`: a missing object will not reappear on a
    retry, so ingestion records it as a permanent failure.
    """


class FileTooLargeError(ValueError):
    """The object is larger than the permitted maximum."""

    def __init__(self, *, max_bytes: int) -> None:
        super().__init__(f"the file exceeds the maximum of {max_bytes} bytes")
        self.max_bytes = max_bytes


class LocalFileStore:
    """Reads and writes tenant documents under one root directory.

    Constructing a store resolves the root and touches no disk: no directory is
    created until something is written.
    """

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).expanduser().resolve()

    @property
    def root(self) -> Path:
        """The resolved, absolute root. Read-only."""
        return self._root

    @staticmethod
    def new_storage_key() -> str:
        """Mint a fresh, unguessable storage key."""
        return uuid.uuid4().hex

    # ------------------------------------------------------------------ paths

    def _tenant_dir(self, tenant_id: uuid.UUID) -> Path:
        return self._root / tenant_id.hex

    def path_for(self, tenant_id: uuid.UUID, storage_key: str) -> Path:
        """The path of ``storage_key`` inside ``tenant_id``'s directory.

        Raises:
            InvalidStorageKeyError: ``storage_key`` is not a storage key.
            StorageContainmentError: the path resolves outside the tenant directory,
                for example because the tenant directory is a symlink elsewhere.
        """
        if not isinstance(storage_key, str) or not STORAGE_KEY_PATTERN.fullmatch(
            storage_key
        ):
            raise InvalidStorageKeyError("the value is not a valid storage key")

        tenant_dir = self._tenant_dir(tenant_id)
        candidate = (tenant_dir / storage_key).resolve()
        # The expected parent is the *unresolved* tenant directory under the
        # resolved root; resolving it as well would accept a symlinked tenant
        # directory pointing anywhere.
        if candidate.parent != tenant_dir or not candidate.is_relative_to(self._root):
            raise StorageContainmentError(
                "a storage path resolved outside its tenant directory"
            )
        return candidate

    def iter_paths(self, tenant_id: uuid.UUID) -> Iterator[Path]:
        """Every stored object of one tenant. An absent directory yields nothing."""
        tenant_dir = self._tenant_dir(tenant_id)
        if not tenant_dir.is_dir():
            return
        for path in sorted(tenant_dir.iterdir()):
            if path.is_file() and STORAGE_KEY_PATTERN.fullmatch(path.name):
                yield path

    # ---------------------------------------------------------------- writing

    def copy_stream_into(
        self,
        tenant_id: uuid.UUID,
        storage_key: str,
        source: IO[bytes],
        *,
        max_bytes: int,
    ) -> int:
        """Stream ``source`` into a new object, refusing anything over ``max_bytes``.

        The limit is inclusive. The object is opened with ``xb`` so an existing one
        is never overwritten, and any failure removes the partial file before the
        error propagates.

        Returns:
            The number of bytes written.

        Raises:
            InvalidStorageKeyError, StorageContainmentError: see :meth:`path_for`.
            FileTooLargeError: the source is larger than ``max_bytes``.
            FileExistsError: an object already exists under this key.
        """
        path = self.path_for(tenant_id, storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)

        written = 0
        with path.open("xb") as target:
            try:
                while True:
                    chunk = source.read(WRITE_CHUNK_BYTES)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise FileTooLargeError(max_bytes=max_bytes)
                    target.write(chunk)
            except BaseException:
                target.close()
                path.unlink(missing_ok=True)
                raise
        return written

    # ---------------------------------------------------------------- reading

    def read_leading_bytes(
        self, tenant_id: uuid.UUID, storage_key: str, count: int
    ) -> bytes:
        """At most ``count`` bytes from the start of an object."""
        path = self.path_for(tenant_id, storage_key)
        with path.open("rb") as handle:
            return handle.read(max(0, count))

    def read_object(
        self, tenant_id: uuid.UUID, storage_key: str, *, max_bytes: int
    ) -> bytes:
        """The whole object, bounded by ``max_bytes``.

        Raises:
            StoredObjectMissingError: no object exists under this key. The message
                names neither the path nor the key.
            FileTooLargeError: the object is larger than ``max_bytes``.
        """
        path = self.path_for(tenant_id, storage_key)
        try:
            with path.open("rb") as handle:
                data = handle.read(max_bytes + 1)
        except FileNotFoundError as exc:
            raise StoredObjectMissingError(
                "the stored object for this document was not found"
            ) from exc
        if len(data) > max_bytes:
            raise FileTooLargeError(max_bytes=max_bytes)
        return data

    # --------------------------------------------------------------- deleting

    def delete(self, tenant_id: uuid.UUID, storage_key: str) -> bool:
        """Remove an object. Returns whether anything was there.

        The tenant directory is left in place: it is the tenant's, not one
        document's.
        """
        path = self.path_for(tenant_id, storage_key)
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        return True

    def discard_partial(self, tenant_id: uuid.UUID, storage_key: str) -> None:
        """Best-effort removal during error unwinding.

        Filesystem errors are swallowed, because the caller is already handling
        one and a second would mask it. A malformed key is still refused: that is
        a caller mistake, not a cleanup condition.
        """
        path = self.path_for(tenant_id, storage_key)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
