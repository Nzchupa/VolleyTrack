"""SQLAlchemy ORM models.

DE: SQLAlchemy-ORM-Modelle.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_uuid() -> str:
    """Return a new UUID v4 as a string.

    DE: Neue UUID v4 als String zurückgeben.
    """
    return str(uuid.uuid4())


def utcnow() -> datetime:
    """Return the current UTC datetime.

    DE: Aktuelle UTC-Zeit zurückgeben.
    """
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all ORM models.

    DE: Deklarative Basis für alle ORM-Modelle.
    """


class User(Base):
    """A VolleyTrack user.

    v1 has a single row: username ``local``, role ``admin``, no password.
    DE: v1 hat eine einzelne Zeile: Benutzername ``local``, Rolle ``admin``, ohne Passwort.
    """

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    username: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="admin")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
