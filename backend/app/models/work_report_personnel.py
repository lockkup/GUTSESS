
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import SMALLINT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import DBConstants
from app.core.orm import Base

if TYPE_CHECKING:
    from app.models.work_report_plan_item import WorkReportPlanItem


class WorkReportPersonnel(Base):
    __tablename__ = "work_report_personnel"

    __table_args__ = (
        UniqueConstraint(
            "work_report_plan_item_id",
            "active_sequence_no",
            name="uq_work_report_personnel_sequence",
        ),
        Index(
            "idx_work_report_personnel_code",
            "personnel_code",
        ),
        Index(
            "idx_work_report_personnel_created_by",
            "created_by",
        ),
        Index(
            "idx_work_report_personnel_updated_by",
            "updated_by",
        ),
        CheckConstraint(
            "sequence_no > 0",
            name="ck_work_report_personnel_sequence",
        ),
        {
            "comment": "Personnel inspection records for planned work report sites",
        },
    )

    # ============================================================
    # Primary key and parent planned report item
    # ============================================================

    work_report_personnel_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    work_report_plan_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "work_report_plan_item.work_report_plan_item_id",
            name="fk_work_report_personnel_item",
        ),
        nullable=False,
    )

    sequence_no: Mapped[int] = mapped_column(
        SMALLINT(unsigned=True),
        nullable=False,
    )

    # ============================================================
    # Inspected personnel details
    # ============================================================

    # Internal personnel code.
    # Current source: guards.guards_id
    # Future source: IGENCO via backend mapping.
    # No foreign key to guards.
    personnel_code: Mapped[str | None] = mapped_column(
        VARCHAR(
            10,
            charset="utf8mb3",
            collation="utf8mb3_general_ci",
        ),
        nullable=True,
    )

    name_prefix: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_PERSONNEL_NAME_PREFIX_LENGTH),
        nullable=True,
    )

    full_name: Mapped[str] = mapped_column(
        String(DBConstants.WORK_REPORT_PERSONNEL_FULL_NAME_LENGTH),
        nullable=False,
    )

    position_name: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_PERSONNEL_POSITION_NAME_LENGTH),
        nullable=True,
    )

    appearance_issue: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_PERSONNEL_APPEARANCE_ISSUE_LENGTH),
        nullable=True,
    )

    item_note: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_PERSONNEL_ITEM_NOTE_LENGTH),
        nullable=True,
    )

    # ============================================================
    # Soft delete and generated active sequence
    # ============================================================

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

    active_sequence_no: Mapped[int | None] = mapped_column(
        SMALLINT(unsigned=True),
        Computed(
            "CASE WHEN mark_flag = 0 THEN sequence_no ELSE NULL END",
            persisted=True,
        ),
        nullable=True,
    )

    # ============================================================
    # Audit
    # ============================================================

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text(
            "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
        ),
    )

    created_by: Mapped[str] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_work_report_personnel_created_by",
        ),
        nullable=False,
    )

    updated_by: Mapped[str | None] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_work_report_personnel_updated_by",
        ),
        nullable=True,
    )

    # ============================================================
    # Planned report site relationship
    # ============================================================

    work_report_plan_item: Mapped["WorkReportPlanItem"] = relationship(
        "WorkReportPlanItem",
    )
