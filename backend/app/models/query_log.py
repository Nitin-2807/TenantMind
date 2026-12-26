"""Query history: one row per question asked, answered or not (Phase 7)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

QUERY_LOG_STATUS_VALUES = ("success", "error")
QUERY_LOG_FEEDBACK_VALUES = ("up", "down")
QUERY_LOG_ERROR_KINDS = ("rejected", "retrieval", "generation", "rate_limited")
QUERY_LOG_RETRIEVAL_MODES = ("standard", "keyword_only")


class QueryLog(Base):
    """A question, its answer and how it went.

    ``user_id`` is ``SET NULL`` so a tenant's history and analytics survive a
    user being removed.
    """

    __tablename__ = "query_logs"
    __table_args__ = (
        sa.CheckConstraint("status IN ('success', 'error')", name="status"),
        sa.CheckConstraint(
            "feedback IS NULL OR feedback IN ('up', 'down')", name="feedback"
        ),
        sa.CheckConstraint(
            "error_kind IS NULL OR error_kind IN "
            "('rejected', 'retrieval', 'generation', 'rate_limited')",
            name="error_kind",
        ),
        sa.CheckConstraint(
            "retrieval_mode IN ('standard', 'keyword_only')", name="retrieval_mode"
        ),
        sa.Index("ix_query_logs_tenant_created", "tenant_id", "created_at"),
        sa.Index(
            "ix_query_logs_tenant_user_created", "tenant_id", "user_id", "created_at"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    question: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    answer: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    grounded: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, default=False, server_default=sa.false()
    )
    context_truncated: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, default=False, server_default=sa.false()
    )
    #: ``keyword_only`` when the embedding service failed and the answer was found
    #: by keyword search alone; ``standard`` otherwise.
    retrieval_mode: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, default="standard", server_default="standard"
    )
    cache_hit: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, default=False, server_default=sa.false()
    )
    status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, default="success", server_default="success"
    )
    error_kind: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    citations: Mapped[list[dict[str, Any]] | None] = mapped_column(
        sa.JSON(none_as_null=True), nullable=True
    )
    latency_ms: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    feedback: Mapped[str | None] = mapped_column(sa.String(8), nullable=True)
    feedback_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
