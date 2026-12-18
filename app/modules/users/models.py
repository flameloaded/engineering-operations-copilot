from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    String,
    Text,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.users.enums import UserStatus
from app.shared.constants import (
    USER_DISPLAY_NAME_MAX_LENGTH,
    USER_EMAIL_MAX_LENGTH,
)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Represent an engineering platform user account."""

    __tablename__ = "users"

    __table_args__ = (
        CheckConstraint(
            "email = lower(btrim(email)) AND length(email) > 0",
            name="email_canonical",
        ),
        CheckConstraint(
            f"status <> '{UserStatus.ACTIVE.value}' OR "
            "(password_hash IS NOT NULL "
            "AND length(btrim(password_hash)) > 0)",
            name="active_requires_password",
        ),
    )

    email: Mapped[str] = mapped_column(
        String(USER_EMAIL_MAX_LENGTH),
        unique=True,
        nullable=False,
    )

    display_name: Mapped[str | None] = mapped_column(
        String(USER_DISPLAY_NAME_MAX_LENGTH),
        nullable=True,
    )

    password_hash: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[UserStatus] = mapped_column(
        Enum(
            UserStatus,
            name="account_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=UserStatus.PENDING,
        server_default=UserStatus.PENDING.value,
    )

    is_system_only: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
