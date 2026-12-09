from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class HabitModel(Base):
    """SQLAlchemy model for the habits table."""

    __tablename__ = "habits"
    __table_args__ = (
        Index("ix_habits_user_id_server_updated_at", "user_id", "server_updated_at"),
        Index("ix_habits_goal_id", "goal_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    goal_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("goals.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(200))
    frequency_per_week: Mapped[int] = mapped_column(Integer)
    reminder_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    server_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
