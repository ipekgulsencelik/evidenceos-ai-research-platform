"""Add nullable source-reported bibliographic fields without rewriting old snapshots.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("saved_citations", sa.Column("publication_type", sa.String(80), nullable=True))
    op.add_column("saved_citations", sa.Column("journal", sa.String(500), nullable=True))
    op.add_column("saved_citations", sa.Column("volume", sa.String(80), nullable=True))
    op.add_column("saved_citations", sa.Column("issue", sa.String(80), nullable=True))
    op.add_column("saved_citations", sa.Column("pages", sa.String(160), nullable=True))
    op.add_column("saved_citations", sa.Column("article_number", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("saved_citations", "article_number")
    op.drop_column("saved_citations", "pages")
    op.drop_column("saved_citations", "issue")
    op.drop_column("saved_citations", "volume")
    op.drop_column("saved_citations", "journal")
    op.drop_column("saved_citations", "publication_type")
