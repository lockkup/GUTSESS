
from __future__ import annotations

from sqlalchemy import SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import Base


class Guards(Base):
    __tablename__ = "guards"

    no: Mapped[int] = mapped_column(
        SmallInteger,
        primary_key=True,
    )

    guards_id: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    fullname: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    position: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
