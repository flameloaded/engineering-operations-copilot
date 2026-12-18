from sqlalchemy import CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.permissions.enums import PermissionScope
from app.shared.constants import PERMISSION_CODE_MAX_LENGTH, PERMISSION_CODE_PATTERN


class Permission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Represent a supported application permission."""

    __tablename__ = "permissions"

    __table_args__ = (
        CheckConstraint(
            f"code ~ '{PERMISSION_CODE_PATTERN}'",
            name="code_format",
        ),
    )

    code: Mapped[str] = mapped_column(
        String(PERMISSION_CODE_MAX_LENGTH), unique=True, nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    @property
    def scope(self) -> PermissionScope:
        """Derive the resource scope without storing a duplicate value."""
        return PermissionScope(self.code.rsplit(":", 1)[-1])
