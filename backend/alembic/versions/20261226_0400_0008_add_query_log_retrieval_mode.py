"""Record how each answer's evidence was found.

``retrieval_mode`` is ``standard`` for the normal vector (and keyword) search, and
``keyword_only`` when the embedding service failed and the answer was found by
keyword search alone. Existing rows are ``standard``.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-26

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "query_logs",
        sa.Column(
            "retrieval_mode",
            sa.String(16),
            nullable=False,
            server_default="standard",
        ),
    )
    # PostgreSQL only, like the search indexes in 0004 and 0005: SQLite (used by the
    # offline and autogenerate tests) cannot add a constraint to an existing table,
    # and autogenerate does not compare check constraints.
    if op.get_context().dialect.name == "postgresql":
        op.create_check_constraint(
            op.f("ck_query_logs_retrieval_mode"),
            "query_logs",
            "retrieval_mode IN ('standard', 'keyword_only')",
        )


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.drop_constraint(
            op.f("ck_query_logs_retrieval_mode"), "query_logs", type_="check"
        )
    op.drop_column("query_logs", "retrieval_mode")
