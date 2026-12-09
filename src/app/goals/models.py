from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Date, DateTime, Double, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class GoalModel(Base):
    """SQLAlchemy model for the goals table."""

    __tablename__ = "goals"
    __table_args__ = (
        Index("ix_goals_user_id_server_updated_at", "user_id", "server_updated_at"),
        Index("ix_goals_area_id", "area_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    area_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("areas.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(200))
    why: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    metric_current: Mapped[float | None] = mapped_column(Double, nullable=True)
    metric_target: Mapped[float | None] = mapped_column(Double, nullable=True)
    metric_unit: Mapped[str | None] = mapped_column(String(60), nullable=True)
    weekly_hours_target: Mapped[float] = mapped_column(Double)
    status: Mapped[str] = mapped_column(String(20))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    server_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
