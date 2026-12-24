"""Users and their roles.

Email uniqueness is per tenant — ``UNIQUE(tenant_id, email)`` — never global,
because two organisations may each employ someone at the same address. A
standalone index on ``email`` also exists, because a composite index led by
``tenant_id`` cannot serve a lookup by email alone.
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

if TYPE_CHECKING:
    from app.models.refresh_token import RefreshToken
    from app.models.tenant import Tenant

#: RFC 5321's practical maximum for an address.
USER_EMAIL_MAX_LENGTH = 320
#: Comfortably above an encoded Argon2id hash.
USER_PASSWORD_HASH_MAX_LENGTH = 255
#: Width of the stored role value.
USER_ROLE_MAX_LENGTH = 16
#: The columns of the per-tenant email uniqueness constraint, in order.
USER_EMAIL_UNIQUE_COLUMNS = ("tenant_id", "email")


class UserRole(enum.StrEnum):
    """The three PMP roles, stored as their lowercase values."""

    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


def _enum_values(enum_class: type[enum.Enum]) -> list[str]:
    """Store ``"admin"``, not ``"ADMIN"``."""
    return [str(member.value) for member in enum_class]


class User(TenantScopedMixin, Base):
    """A person who signs in to one tenant."""

    __tablename__ = "users"
    __table_args__ = (sa.UniqueConstraint(*USER_EMAIL_UNIQUE_COLUMNS),)

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(
        sa.String(USER_EMAIL_MAX_LENGTH), nullable=False, index=True
    )
    password_hash: Mapped[str] = mapped_column(
        sa.String(USER_PASSWORD_HASH_MAX_LENGTH), nullable=False
    )
    role: Mapped[UserRole] = mapped_column(
        sa.Enum(
            UserRole,
            name="user_role",
            native_enum=False,
            create_constraint=True,
            length=USER_ROLE_MAX_LENGTH,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=UserRole.VIEWER,
        server_default=UserRole.VIEWER.value,
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, default=True, server_default=sa.true()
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

    tenant: Mapped[Tenant] = relationship(back_populates="users")

    #: Deleting a user removes their refresh tokens. ``passive_deletes`` lets the
    #: database's ``ON DELETE CASCADE`` do it without loading every row first.
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        # Never the password hash.
        return f"User(id={self.id!s}, tenant_id={self.tenant_id!s}, role={self.role!s})"
