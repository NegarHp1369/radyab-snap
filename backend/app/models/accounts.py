from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    username: Mapped[str] = mapped_column(sa.Text, unique=True)
    password_hash: Mapped[str] = mapped_column(sa.Text)
    display_name: Mapped[str] = mapped_column(sa.Text)
    role: Mapped[str] = mapped_column(sa.Enum("passenger", "operator", name="user_role"))
    is_active: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.text("true"))


class RevokedSession(Base):
    __tablename__ = "revoked_sessions"
    jti: Mapped[UUID] = mapped_column(sa.Uuid, primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), index=True)


class Vehicle(Base):
    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    plate: Mapped[str] = mapped_column(sa.Text, unique=True)
    model: Mapped[str] = mapped_column(sa.Text)
    color: Mapped[str] = mapped_column(sa.Text)


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (
        sa.Index(None, "passenger_id", "ended_at"),
        sa.Index(None, "vehicle_id", "ended_at"),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    passenger_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    vehicle_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("vehicles.id", ondelete="RESTRICT")
    )
    origin: Mapped[str] = mapped_column(sa.Text)
    destination: Mapped[str] = mapped_column(sa.Text)
    ended_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
