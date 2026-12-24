"""Document storage: the local file store.

Only the file store is re-exported here. The vector store lives in
:mod:`app.storage.qdrant` and is imported from there explicitly, so importing
this package never pulls in the Qdrant client.
"""

from __future__ import annotations

from app.storage.local import (
    STORAGE_KEY_MAX_LENGTH,
    STORAGE_KEY_PATTERN,
    FileTooLargeError,
    InvalidStorageKeyError,
    LocalFileStore,
    StorageContainmentError,
    StorageKeyError,
)

__all__ = [
    "STORAGE_KEY_MAX_LENGTH",
    "STORAGE_KEY_PATTERN",
    "FileTooLargeError",
    "InvalidStorageKeyError",
    "LocalFileStore",
    "StorageContainmentError",
    "StorageKeyError",
]
