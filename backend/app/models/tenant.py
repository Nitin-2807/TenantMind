"""The tenant: the root of every isolation boundary, and the mixin its members share.

A :class:`Tenant` is an organisation. Everything else that belongs to an
organisation carries a ``tenant_id`` through :class:`TenantScopedMixin`, and the
tenant itself deliberately does not inherit the mixin: a tenant is the root of
the tree, not a member of one.

``tenant_id`` foreign keys are ``ON DELETE RESTRICT``. The column is ``NOT NULL``,
so a cascade would have nowhere to put an orphan except into the void, and a
database-level cascade would silently delete an organisation's users and
documents because one row was removed by hand. The ORM collections on
:class:`Tenant` are the one explicit path that may remove children, and they do
so by loading and deleting them first, which is why ``passive_deletes`` is left
off on them.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.document import Document
    from app.models.refresh_token import RefreshToken
    from app.models.user import User

#: Bounded widths, shared with the request schemas in :mod:`app.schemas.fields`.
TENANT_NAME_MAX_LENGTH = 255
TENANT_SLUG_MAX_LENGTH = 100


class Tenant(Base):
    """One organisation served by this deployment."""

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(sa.String(TENANT_NAME_MAX_LENGTH), nullable=False)
    slug: Mapped[str] = mapped_column(
        sa.String(TENANT_SLUG_MAX_LENGTH), nullable=False, unique=True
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

    #: The tenant's users. ``delete-orphan`` so removing a user from the
    #: collection deletes it; ``passive_deletes`` off so an ORM delete of the
    #: tenant removes the users first instead of hitting the ``RESTRICT`` key.
    users: Mapped[list[User]] = relationship(
        back_populates="tenant",
        cascade="all, delete-orphan",
        order_by="User.created_at",
    )

    #: The tenant's documents, under the same rule as :attr:`users`.
    documents: Mapped[list[Document]] = relationship(
        back_populates="tenant",
        cascade="all, delete-orphan",
    )

    #: Refresh tokens issued to the tenant's users. Deliberately **no** delete
    #: cascade: deleting a tenant while credentials are outstanding must be
    #: refused (the ORM would have to null a ``NOT NULL`` key), not quietly
    #: destroy them. Revoke and remove the tokens first.
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        back_populates="tenant",
    )

    def __repr__(self) -> str:
        return f"Tenant(id={self.id!s}, slug={self.slug!r})"


class TenantScopedMixin:
    """Supplies the ``tenant_id`` every tenant-owned row must carry.

    No Python default and no server default, on purpose: a row that forgot its
    tenant must fail at insert rather than land in a tenant chosen for it.
    """

    @declared_attr
    def tenant_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
