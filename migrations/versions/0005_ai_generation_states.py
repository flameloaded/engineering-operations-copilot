"""Create shared AI generation rate-limit states."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_generation_states",
        sa.Column(
            "user_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "attempts",
            postgresql.ARRAY(
                sa.DateTime(timezone=True),
            ),
            server_default=sa.text("'{}'::timestamptz[]"),
            nullable=False,
        ),
        sa.Column(
            "lease_id",
            sa.Uuid(),
            nullable=True,
        ),
        sa.Column(
            "lease_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint(
            "user_id",
            name=op.f("pk_ai_generation_states"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ai_generation_states_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "cardinality(attempts) <= 5",
            name=op.f("ck_ai_generation_states_attempts_valid"),
        ),
        sa.CheckConstraint(
            "array_position(attempts, NULL) IS NULL",
            name=op.f("ck_ai_generation_states_attempts_not_null"),
        ),
        sa.CheckConstraint(
            "(lease_id IS NULL AND lease_expires_at IS NULL) "
            "OR "
            "(lease_id IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name=op.f("ck_ai_generation_states_lease_pair_valid"),
        ),
    )


def downgrade() -> None:
    op.drop_table("ai_generation_states")
