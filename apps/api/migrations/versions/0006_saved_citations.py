"""Persist source-matched citation identity independently of PDF analyses.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_citations",
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("doi", sa.String(255), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("publication_year", sa.Integer(), nullable=True),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id", "doi"),
        sa.CheckConstraint(
            "publication_year BETWEEN 1 AND 9999", name="ck_saved_citations_year"
        ),
    )
    op.create_index(
        "ix_saved_citations_project_verified",
        "saved_citations",
        ["project_id", "verified_at", "doi"],
    )


def downgrade() -> None:
    op.drop_index("ix_saved_citations_project_verified", table_name="saved_citations")
    op.drop_table("saved_citations")
