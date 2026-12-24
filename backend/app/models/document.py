"""Documents and their per-chunk full-text rows.

A :class:`Document` is the record of one uploaded file. The bytes live in
:class:`app.storage.local.LocalFileStore` under :attr:`Document.storage_key`, an
opaque random key that is never the document id and never leaves the API; the
vectors live in the tenant's Qdrant collection; and :class:`DocumentChunk` holds
the chunk text PostgreSQL's BM25 search ranks over.

``allowed_roles`` is the document-level authorization rule, and it has three
states, not two: ``NULL`` means every role may view; a list names exactly the
roles that may; and an empty list means no role may. :meth:`Document.role_may_view`
is the one function that reads it, so the API and retrieval agree by construction.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import TenantScopedMixin
from app.models.user import UserRole

if TYPE_CHECKING:
    from app.models.tenant import Tenant

#: Column widths. Each is the exact width of the value it bounds.
DOCUMENT_FILENAME_MAX_LENGTH = 255
#: A storage key is a UUID4's 32-character hex form; see
#: :data:`app.storage.local.STORAGE_KEY_MAX_LENGTH`.
DOCUMENT_STORAGE_KEY_MAX_LENGTH = 32
DOCUMENT_CONTENT_TYPE_MAX_LENGTH = 255
DOCUMENT_ERROR_MAX_LENGTH = 2000
DOCUMENT_STATUS_MAX_LENGTH = 16


class DocumentStatus(enum.StrEnum):
    """Where a document stands in ingestion. PMP names exactly these three."""

    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


#: The stored values, as an immutable tuple other modules may import.
DOCUMENT_STATUS_VALUES: tuple[str, ...] = tuple(status.value for status in DocumentStatus)

#: The honest state of a document the moment its row exists.
INITIAL_DOCUMENT_STATUS = DocumentStatus.PROCESSING


def _enum_values(enum_class: type[enum.Enum]) -> list[str]:
    return [str(member.value) for member in enum_class]


class Document(TenantScopedMixin, Base):
    """One uploaded file of one tenant."""

    __tablename__ = "documents"
    __table_args__ = (
        sa.CheckConstraint("chunk_count >= 0", name="chunk_count_non_negative"),
        sa.CheckConstraint("size_bytes > 0", name="size_bytes_positive"),
        # PostgreSQL-only GIN index created by migration 0004. Declared here so
        # ``alembic check`` sees the schema and the models agree; skipped on
        # other dialects, where ``to_tsvector`` does not exist.
        sa.Index(
            "ix_documents_search_vector",
            sa.text("to_tsvector('english', coalesce(search_vector, ''))"),
            postgresql_using="gin",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    #: Who uploaded it. ``SET NULL`` so a tenant's documents survive the person
    #: who uploaded them leaving.
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    filename: Mapped[str] = mapped_column(
        sa.String(DOCUMENT_FILENAME_MAX_LENGTH), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(
        sa.String(DOCUMENT_STORAGE_KEY_MAX_LENGTH), nullable=False, unique=True
    )
    status: Mapped[DocumentStatus] = mapped_column(
        sa.Enum(
            DocumentStatus,
            name="document_status",
            native_enum=False,
            create_constraint=True,
            length=DOCUMENT_STATUS_MAX_LENGTH,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=INITIAL_DOCUMENT_STATUS,
        server_default=INITIAL_DOCUMENT_STATUS.value,
    )
    allowed_roles: Mapped[list[str] | None] = mapped_column(
        sa.JSON(none_as_null=True), nullable=True
    )
    chunk_count: Mapped[int] = mapped_column(
        sa.Integer(), nullable=False, default=0, server_default="0"
    )
    error: Mapped[str | None] = mapped_column(
        sa.String(DOCUMENT_ERROR_MAX_LENGTH), nullable=True
    )
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger(), nullable=False)
    content_type: Mapped[str] = mapped_column(
        sa.String(DOCUMENT_CONTENT_TYPE_MAX_LENGTH), nullable=False
    )
    #: Document-level BM25 fallback text; ``to_tsvector`` is applied at query time.
    search_vector: Mapped[str | None] = mapped_column(
        sa.Text(),
        nullable=True,
        comment=(
            "Precomputed tsvector for BM25 full-text search; populated at "
            "ingestion time from document chunks."
        ),
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
        nullable=False,
    )

    tenant: Mapped[Tenant] = relationship(back_populates="documents")

    def role_may_view(self, role: UserRole) -> bool:
        """Whether a caller holding ``role`` may see this document.

        ``None`` is unrestricted; otherwise the role's exact lowercase value must
        be listed. An empty list therefore denies everyone.
        """
        if self.allowed_roles is None:
            return True
        return bool(role.value in self.allowed_roles)

    def __repr__(self) -> str:
        return (
            f"Document(id={self.id!s}, tenant_id={self.tenant_id!s}, "
            f"status={self.status!s})"
        )


class DocumentChunk(Base):
    """One chunk's text, stored for PostgreSQL BM25 ranking.

    Removed with its document by ``ON DELETE CASCADE``.
    """

    __tablename__ = "document_chunks"
    __table_args__ = (
        sa.CheckConstraint("chunk_index >= 0", name="chunk_index_non_negative"),
        sa.Index("ix_document_chunks_tenant_document", "tenant_id", "document_id"),
        # PostgreSQL-only GIN index created by migration 0005; see Document.
        sa.Index(
            "ix_document_chunks_search_vector",
            sa.text("to_tsvector('english', search_vector)"),
            postgresql_using="gin",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    page: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    text: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    search_vector: Mapped[str] = mapped_column(
        sa.Text(), nullable=False, comment="Precomputed tsvector for BM25 search"
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
