from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import INTEGER, SMALLINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import DBConstants
from app.core.orm import Base

if TYPE_CHECKING:
    from app.models.work_report import WorkReport
    from app.models.work_report_personnel_position import WorkReportPersonnelPosition


class WorkReportPlanItem(Base):
    __tablename__ = "work_report_plan_item"

    __table_args__ = (
        UniqueConstraint(
            "work_report_id",
            "section_no",
            "active_sequence_no",
            name="uq_work_report_plan_item_sequence",
        ),
        Index(
            "idx_work_report_plan_item_created_by",
            "created_by",
        ),
        Index(
            "idx_work_report_plan_item_updated_by",
            "updated_by",
        ),
        Index(
            "idx_work_report_plan_item_position",
            "personnel_position_id",
        ),
        CheckConstraint(
            "absent_personnel <= total_personnel",
            name="ck_work_report_plan_item_personnel",
        ),
        CheckConstraint(
            f"section_no BETWEEN {DBConstants.WORK_REPORT_PLAN_SECTION_NO_MIN} "
            f"AND {DBConstants.WORK_REPORT_PLAN_SECTION_NO_MAX}",
            name="ck_work_report_plan_item_section",
        ),
        CheckConstraint(
            "sequence_no > 0",
            name="ck_work_report_plan_item_sequence",
        ),
        {"comment": "Planned work report items for sections 1 to 7"},
    )

    # ============================================================
    # Primary key and parent report
    # ============================================================

    work_report_plan_item_id: Mapped[int] = mapped_column(
        INTEGER,
        primary_key=True,
        autoincrement=True,
    )

    work_report_id: Mapped[int] = mapped_column(
        INTEGER,
        ForeignKey(
            "work_report.work_report_id",
            name="fk_work_report_plan_item_report",
        ),
        nullable=False,
    )

    # ============================================================
    # Planned report sections (1-7)
    # ============================================================

    section_no: Mapped[int] = mapped_column(
        TINYINT(unsigned=True),
        nullable=False,
    )

    sequence_no: Mapped[int] = mapped_column(
        SMALLINT(unsigned=True),
        nullable=False,
    )

    section_item: Mapped[str] = mapped_column(
        String(DBConstants.WORK_REPORT_PLAN_SECTION_ITEM_LENGTH),
        nullable=False,
    )

    personnel_position_id: Mapped[int | None] = mapped_column(
        INTEGER,
        ForeignKey(
            "work_report_personnel_position.personnel_position_id",
            name="fk_work_report_plan_item_position",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        nullable=True,
    )

    total_personnel: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True),
        nullable=True,
    )

    absent_personnel: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True),
        nullable=True,
    )

    unit: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_PLAN_UNIT_LENGTH),
        nullable=True,
    )

    item_note: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_PLAN_ITEM_NOTE_LENGTH),
        nullable=True,
    )

    # ============================================================
    # Soft-delete status and active sequence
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
            name="fk_work_report_plan_item_created_by",
        ),
        nullable=False,
    )

    updated_by: Mapped[str | None] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_work_report_plan_item_updated_by",
        ),
        nullable=True,
    )

    # ============================================================
    # Relationships
    # ============================================================

    work_report: Mapped["WorkReport"] = relationship(
        "WorkReport",
    )

    personnel_position: Mapped["WorkReportPersonnelPosition | None"] = relationship(
        "WorkReportPersonnelPosition",
        back_populates="work_report_plan_items",
    )
