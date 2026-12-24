"""The audit trail: metadata about who did what, never content (Phase 7)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

AUDIT_OUTCOME_VALUES = ("success", "denied", "error")


class AuditLog(Base):
    """One audited action. ``details`` holds metadata only."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        sa.CheckConstraint("outcome IN ('success', 'denied', 'error')", name="outcome"),
        sa.Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),
        sa.Index(
            "ix_audit_logs_tenant_user_created", "tenant_id", "user_id", "created_at"
        ),
        sa.Index(
            "ix_audit_logs_tenant_action_created", "tenant_id", "action", "created_at"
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
    action: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), nullable=True
    )
    outcome: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, default="success", server_default="success"
    )
    details: Mapped[dict[str, Any] | None] = mapped_column(
        sa.JSON(none_as_null=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
