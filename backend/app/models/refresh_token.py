"""Refresh tokens, stored only as a SHA-256 digest.

The token itself is an opaque random string handed to the client once; the
database keeps its lowercase hex digest, so a leaked table cannot be replayed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import TenantScopedMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant
    from app.models.user import User

#: Length of a SHA-256 hex digest.
REFRESH_TOKEN_HASH_LENGTH = 64
#: Width of the ``jti`` column.
REFRESH_TOKEN_JTI_MAX_LENGTH = 64


class RefreshToken(TenantScopedMixin, Base):
    """One issued refresh token, rotated on use and revocable."""

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    jti: Mapped[str] = mapped_column(
        sa.String(REFRESH_TOKEN_JTI_MAX_LENGTH), nullable=False, unique=True
    )
    token_hash: Mapped[str] = mapped_column(
        sa.String(REFRESH_TOKEN_HASH_LENGTH), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False
    )
    revoked: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, default=False, server_default=sa.false()
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )

    tenant: Mapped[Tenant] = relationship(back_populates="refresh_tokens")
    user: Mapped[User] = relationship(back_populates="refresh_tokens")

    def is_expired(self, *, now: datetime) -> bool:
        """Whether the token has expired at ``now``; expiry is inclusive.

        A pure function of its arguments, so expiry is testable without
        sleeping. SQLite returns naive datetimes; those are read as UTC, which is
        what was written.
        """
        expires_at = self.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return now >= expires_at

    def __repr__(self) -> str:
        # Never the digest.
        return f"RefreshToken(id={self.id!s}, user_id={self.user_id!s}, revoked={self.revoked})"
