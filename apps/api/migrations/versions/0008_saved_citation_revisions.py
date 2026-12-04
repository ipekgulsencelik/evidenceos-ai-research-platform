"""Preserve previous citation snapshots on explicit refresh.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "saved_citations", sa.Column("revision", sa.Integer(), nullable=False, server_default="1")
    )
    op.create_check_constraint(
        "ck_saved_citations_revision", "saved_citations", "revision BETWEEN 1 AND 20"
    )
    op.create_table(
        "saved_citation_revisions",
        sa.Column("project_id", sa.Uuid(), primary_key=True),
        sa.Column("doi", sa.String(255), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("publication_year", sa.Integer(), nullable=True),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("publication_type", sa.String(80), nullable=True),
        sa.Column("journal", sa.String(500), nullable=True),
        sa.Column("volume", sa.String(80), nullable=True),
        sa.Column("issue", sa.String(80), nullable=True),
        sa.Column("pages", sa.String(160), nullable=True),
        sa.Column("article_number", sa.String(80), nullable=True),
        sa.ForeignKeyConstraint(
            ["project_id", "doi"],
            ["saved_citations.project_id", "saved_citations.doi"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("revision BETWEEN 1 AND 19", name="ck_saved_citation_revisions_number"),
        sa.CheckConstraint(
            "publication_year BETWEEN 1 AND 9999", name="ck_saved_citation_revisions_year"
        ),
    )


def downgrade() -> None:
    # Downgrade deliberately removes archived revisions, but retains current records.
    op.drop_table("saved_citation_revisions")
    op.drop_constraint("ck_saved_citations_revision", "saved_citations", type_="check")
    op.drop_column("saved_citations", "revision")
