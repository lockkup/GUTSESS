from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import SMALLINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import DBConstants
from app.core.orm import Base

if TYPE_CHECKING:
    from app.models.work_report_plan_item import WorkReportPlanItem


class WorkReportPersonnelPosition(Base):
    __tablename__ = "work_report_personnel_position"

    __table_args__ = (
        UniqueConstraint(
            "position_name",
            name="uq_personnel_position_name",
        ),
        Index(
            "idx_personnel_position_created_by",
            "created_by",
        ),
        Index(
            "idx_personnel_position_updated_by",
            "updated_by",
        ),
        CheckConstraint(
            "sequence_no > 0",
            name="ck_personnel_position_sequence",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "Master personnel positions",
        },
    )

    personnel_position_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    position_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    sequence_no: Mapped[int] = mapped_column(
        SMALLINT(unsigned=True),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )

    mark_flag: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
    )

    created_by: Mapped[str] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_personnel_position_created_by",
        ),
        nullable=False,
    )

    updated_by: Mapped[str | None] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_personnel_position_updated_by",
        ),
        nullable=True,
    )

    # ============================================================
    # Planned work report items
    # ============================================================

    work_report_plan_items: Mapped[list["WorkReportPlanItem"]] = relationship(
        "WorkReportPlanItem",
        back_populates="personnel_position",
    )
