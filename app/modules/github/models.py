from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.shared.constants import TITLE_MAX_LENGTH


class GitHubRepository(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "github_repositories"
    project_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="RESTRICT"), unique=True
    )
    owner: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("owner", "name"),)


class GitHubItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "github_items"
    repository_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("github_repositories.id", ondelete="RESTRICT")
    )
    number: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(TITLE_MAX_LENGTH))
    state: Mapped[str] = mapped_column(String(20))
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("repository_id", "number", "kind"),)
