"""Establish the initial database migration baseline."""

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Establish the initial schema baseline."""


def downgrade() -> None:
    """Reverse the initial schema baseline."""
