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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import DBConstants
from app.core.orm import Base

if TYPE_CHECKING:
    from app.models.work_report_plan_item import WorkReportPlanItem


class WorkReportSiteAccess(Base):
    __tablename__ = "work_report_site_access"

    __table_args__ = (
        UniqueConstraint(
            "work_report_plan_item_id",
            name="uq_work_report_site_access_item",
        ),
        Index(
            "idx_work_report_site_access_created_by",
            "created_by",
        ),
        Index(
            "idx_work_report_site_access_updated_by",
            "updated_by",
        ),
        CheckConstraint(
            """
            access_permission IS NULL
            OR access_permission IN (
                'allow-entry-photo',
                'allow-entry-no-photo',
                'deny-entry-photo'
            )
            """,
            name="ck_work_report_site_access_permission",
        ),
        {
            "comment": (
                "Site access and photo permissions "
                "for planned work reports"
            ),
        },
    )

    work_report_site_access_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    work_report_plan_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "work_report_plan_item.work_report_plan_item_id",
            name="fk_work_report_site_access_item",
        ),
        nullable=False,
    )

    access_permission: Mapped[str | None] = mapped_column(
        String(DBConstants.WORK_REPORT_SITE_ACCESS_PERMISSION_LENGTH),
        nullable=True,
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
        server_default=text(
            "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
        ),
    )

    created_by: Mapped[str] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_work_report_site_access_created_by",
        ),
        nullable=False,
    )

    updated_by: Mapped[str | None] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_work_report_site_access_updated_by",
        ),
        nullable=True,
    )

    work_report_plan_item: Mapped["WorkReportPlanItem"] = relationship(
        "WorkReportPlanItem",
    )