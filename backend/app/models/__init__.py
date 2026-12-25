"""TenantMind's ORM models and the closed set of tables they declare.

Importing this package is what registers every model on
:data:`app.db.base.Base.metadata`. Alembic's ``env.py`` and the test suite both
check that registry against :data:`MODEL_TABLES`, so a table added without
updating it fails loudly instead of being silently missed by autogenerate.

Nothing here opens a connection: importing models builds metadata only.
"""

from __future__ import annotations

from app.models.audit_log import AuditLog
from app.models.document import (
    DOCUMENT_STATUS_VALUES,
    INITIAL_DOCUMENT_STATUS,
    Document,
    DocumentChunk,
    DocumentStatus,
)
from app.models.query_log import QueryLog
from app.models.refresh_token import RefreshToken
from app.models.tenant import Tenant, TenantScopedMixin
from app.models.user import User, UserRole

#: Every table the models declare, and nothing else.
MODEL_TABLES: frozenset[str] = frozenset(
    {
        Tenant.__tablename__,
        User.__tablename__,
        RefreshToken.__tablename__,
        Document.__tablename__,
        DocumentChunk.__tablename__,
        QueryLog.__tablename__,
        AuditLog.__tablename__,
    }
)

__all__ = [
    "DOCUMENT_STATUS_VALUES",
    "INITIAL_DOCUMENT_STATUS",
    "MODEL_TABLES",
    "AuditLog",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "QueryLog",
    "RefreshToken",
    "Tenant",
    "TenantScopedMixin",
    "User",
    "UserRole",
]
