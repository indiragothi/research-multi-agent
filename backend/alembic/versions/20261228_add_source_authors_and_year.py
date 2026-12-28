"""add authors and year to sources"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "9b1c6a0f3d27"
down_revision = "4f52eda22428"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Row Level Security of the table also covers new columns.
    op.add_column(
        "sources",
        sa.Column("authors", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column("sources", sa.Column("year", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("sources", "year")
    op.drop_column("sources", "authors")
