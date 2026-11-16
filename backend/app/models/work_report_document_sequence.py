
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    Date,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import Base


class WorkReportDocumentSequence(Base):
    __tablename__ = "work_report_document_sequence"

    __table_args__ = (
        UniqueConstraint(
            "contract_code",
            "document_date",
            "report_type",
            name="uq_work_report_document_sequence_type",
        ),
    )

    # ============================================================
    # Primary key
    # ============================================================

    sequence_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )

    # ============================================================
    # Contract code
    # ============================================================

    contract_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    # ============================================================
    # Document date
    # ============================================================

    document_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    # ============================================================
    # Report type
    #
    # planned   = รายงานตามแผน
    # unplanned = รายงานนอกแผน
    # ============================================================

    report_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="unplanned",
        server_default=text("'unplanned'"),
    )

    # ============================================================
    # Running document sequence
    # ============================================================

    last_sequence: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        nullable=False,
        default=0,
        server_default=text("0"),
    )
