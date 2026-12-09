from datetime import date as calendar_date
from datetime import datetime
from uuid import UUID

from sqlalchemy import Date, DateTime, ForeignKey, Index, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class HabitCheckModel(Base):
    """SQLAlchemy model for the habit_checks table."""

    __tablename__ = "habit_checks"
    __table_args__ = (
        UniqueConstraint("habit_id", "date", name="uq_habit_checks_habit_id_date"),
        Index("ix_habit_checks_user_id_server_updated_at", "user_id", "server_updated_at"),
        Index("ix_habit_checks_habit_id", "habit_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    habit_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("habits.id", ondelete="CASCADE")
    )
    date: Mapped[calendar_date] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    server_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
