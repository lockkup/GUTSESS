from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import DBConstants
from app.core.orm import Base


class EmployeeOfficeOrganization(Base):
    __tablename__ = "employee_office_organizations"

    __table_args__ = (
        UniqueConstraint(
            "employee_code",
            "effective_from",
            name="uq_eoo_employee_effective_from",
        ),
        Index("ix_eoo_field_id", "field_id"),
        Index("ix_eoo_department_id", "department_id"),
        Index("ix_eoo_division_id", "division_id"),
        Index("ix_eoo_position_id", "position_id"),
        Index("ix_eoo_routes_id", "routes_id"),
        Index("ix_eoo_created_by", "created_by"),
        Index("ix_eoo_updated_by", "updated_by"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="chk_eoo_effective_period",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
        },
    )

    employee_office_organization_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    employee_code: Mapped[str] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_eoo_employee",
        ),
        nullable=False,
    )

    field_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "fields.field_id",
            name="fk_eoo_field",
        ),
        nullable=True,
    )

    department_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "departments.department_id",
            name="fk_eoo_department",
        ),
        nullable=True,
    )

    division_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "divisions.division_id",
            name="fk_eoo_division",
        ),
        nullable=True,
    )

    position_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "positions.position_id",
            name="fk_eoo_position",
        ),
        nullable=True,
    )

    routes_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "routes.route_id",
            name="fk_eoo_route",
        ),
        nullable=True,
    )

    effective_from: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    effective_to: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    mark_flag: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
        comment="0 = Normal, 1 = Soft Deleted",
    )

    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP(6)"),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6),
        nullable=False,
        server_default=text(
            "CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"
        ),
    )

    created_by: Mapped[str] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_eoo_created_by",
        ),
        nullable=False,
    )

    updated_by: Mapped[str | None] = mapped_column(
        String(DBConstants.EMPLOYEE_CODE_LENGTH),
        ForeignKey(
            "employees.employee_code",
            name="fk_eoo_updated_by",
        ),
        nullable=True,
    )
