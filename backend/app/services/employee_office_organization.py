from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import Integer, column, exists, or_, select, table
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import DBConstants
from app.core.error_messages import (
    DIVISION_NOT_FOUND_DETAIL,
    EMPLOYEE_NOT_FOUND_DETAIL,
    INVALID_EFFECTIVE_DATE_DETAIL,
    INVALID_REFERENCE_DETAIL,
    ROUTE_NOT_FOUND_DETAIL,
)
from app.models.departments import Department
from app.models.divisions import Divisions
from app.models.employee_office_organization import EmployeeOfficeOrganization
from app.models.employees import Employees
from app.models.positions import Position
from app.models.route import Route
from app.schemas.employee_office_organization import (
    EmployeeOfficeOrganizationAction,
    EmployeeOfficeOrganizationCreate,
    EmployeeOfficeOrganizationUpdate,
)


EMPLOYEE_OFFICE_ORGANIZATION_NOT_FOUND_DETAIL = (
    "ไม่พบข้อมูลประวัติหน่วยงานพนักงาน"
)
OVERLAPPING_EMPLOYEE_OFFICE_ORGANIZATION_DETAIL = (
    "ช่วงวันที่มีผลของประวัติหน่วยงานพนักงานซ้อนกัน"
)
DELETED_EMPLOYEE_OFFICE_ORGANIZATION_CONFLICT_DETAIL = (
    "มีประวัติหน่วยงานพนักงานที่ถูกลบในวันที่เริ่มต้นเดียวกัน "
    "กรุณากู้คืนรายการเดิมก่อนแก้ไข"
)
EMPLOYEE_OFFICE_ORGANIZATION_NOT_DELETED_DETAIL = (
    "ประวัติหน่วยงานพนักงานรายการนี้ยังไม่ถูกลบ"
)

# อ้างอิงตาราง fields ตาม Schema จริง โดยไม่คาดเดาชื่อ ORM Model
_fields = table("fields", column("field_id", Integer))


class EmployeeOfficeOrganizationService:
    @staticmethod
    def _ensure_exists(
        db: Session,
        column: Any,
        value: Any,
        error_detail: str,
    ) -> None:
        stmt = select(exists().where(column == value))

        if not db.scalar(stmt):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=error_detail,
            )

    @staticmethod
    def _validate_employee_exists(
        db: Session,
        employee_code: str,
    ) -> None:
        EmployeeOfficeOrganizationService._ensure_exists(
            db=db,
            column=Employees.employee_code,
            value=employee_code,
            error_detail=EMPLOYEE_NOT_FOUND_DETAIL,
        )

    @staticmethod
    def _lock_employee(
        db: Session,
        employee_code: str,
    ) -> None:
        # ล็อกพนักงานเจ้าของประวัติก่อนตรวจช่วงวันที่ เพื่อจัดลำดับ
        # การสร้างและแก้ไขประวัติของพนักงานคนเดียวกันใน Service นี้
        stmt = (
            select(Employees.employee_code)
            .where(Employees.employee_code == employee_code)
            .with_for_update()
        )

        if db.scalar(stmt) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=EMPLOYEE_NOT_FOUND_DETAIL,
            )

    @staticmethod
    def _validate_organization_references(
        db: Session,
        field_id: int | None,
        department_id: int | None,
        division_id: int | None,
        position_id: int | None,
        routes_id: int | None,
    ) -> None:
        references = (
            (_fields.c.field_id, field_id, INVALID_REFERENCE_DETAIL),
            (
                Department.department_id,
                department_id,
                INVALID_REFERENCE_DETAIL,
            ),
            (Divisions.division_id, division_id, DIVISION_NOT_FOUND_DETAIL),
            (Position.position_id, position_id, INVALID_REFERENCE_DETAIL),
            (Route.route_id, routes_id, ROUTE_NOT_FOUND_DETAIL),
        )

        for reference_column, value, error_detail in references:
            # NULL คือไม่มีการกำหนดหน่วยงานหรือเส้นทางในระดับนั้น
            if value is not None:
                EmployeeOfficeOrganizationService._ensure_exists(
                    db=db,
                    column=reference_column,
                    value=value,
                    error_detail=error_detail,
                )

    @staticmethod
    def _validate_effective_dates(
        effective_from: date | None,
        effective_to: date | None,
    ) -> None:
        if effective_from is None or (
            effective_to is not None and effective_to < effective_from
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_EFFECTIVE_DATE_DETAIL,
            )

    @staticmethod
    def _validate_no_overlapping_organization(
        db: Session,
        employee_code: str,
        effective_from: date,
        effective_to: date | None,
        exclude_id: int | None = None,
    ) -> None:
        conditions = [
            EmployeeOfficeOrganization.employee_code == employee_code,
            EmployeeOfficeOrganization.mark_flag.is_(False),
            or_(
                EmployeeOfficeOrganization.effective_to.is_(None),
                EmployeeOfficeOrganization.effective_to >= effective_from,
            ),
        ]

        if effective_to is not None:
            conditions.append(
                EmployeeOfficeOrganization.effective_from <= effective_to
            )

        if exclude_id is not None:
            conditions.append(
                EmployeeOfficeOrganization.employee_office_organization_id
                != exclude_id
            )

        # ใช้ locking read เพื่ออ่านข้อมูลล่าสุดหลังได้ employee lock
        stmt = (
            select(
                EmployeeOfficeOrganization.employee_office_organization_id
            )
            .where(*conditions)
            .limit(1)
            .with_for_update()
        )

        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=OVERLAPPING_EMPLOYEE_OFFICE_ORGANIZATION_DETAIL,
            )

    @staticmethod
    def _validate_no_deleted_duplicate(
        db: Session,
        employee_code: str,
        effective_from: date,
    ) -> None:
        # UNIQUE (employee_code, effective_from) ยังครอบคลุมรายการที่ถูกลบ
        # ไม่กู้คืนหรือเขียนทับข้อมูลเดิมโดยอัตโนมัติ
        stmt = (
            select(
                EmployeeOfficeOrganization.employee_office_organization_id
            )
            .where(
                EmployeeOfficeOrganization.employee_code == employee_code,
                EmployeeOfficeOrganization.effective_from == effective_from,
                EmployeeOfficeOrganization.mark_flag.is_(True),
            )
            .limit(1)
            .with_for_update()
        )

        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=DELETED_EMPLOYEE_OFFICE_ORGANIZATION_CONFLICT_DETAIL,
            )

    @staticmethod
    def _apply_effective_date_filter(
        stmt: Any,
        work_date: date,
    ) -> Any:
        return stmt.where(
            EmployeeOfficeOrganization.effective_from <= work_date,
            or_(
                EmployeeOfficeOrganization.effective_to.is_(None),
                EmployeeOfficeOrganization.effective_to >= work_date,
            ),
        )

    @staticmethod
    def _commit(
        db: Session,
        employee_office_organization: EmployeeOfficeOrganization | None = None,
    ) -> None:
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()

            # MySQL error 1062: UNIQUE constraint ถูกละเมิด
            error_code = getattr(exc.orig, "errno", None)
            if error_code is None and getattr(exc.orig, "args", ()):
                error_code = exc.orig.args[0]

            if error_code == 1062:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=OVERLAPPING_EMPLOYEE_OFFICE_ORGANIZATION_DETAIL,
                ) from exc

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

        if employee_office_organization is not None:
            db.refresh(employee_office_organization)

    @staticmethod
    def get_employee_office_organization(
        db: Session,
        employee_office_organization_id: int,
        *,
        for_update: bool = False,
        include_deleted: bool = False,
    ) -> EmployeeOfficeOrganization:
        stmt = select(EmployeeOfficeOrganization).where(
            EmployeeOfficeOrganization.employee_office_organization_id
            == employee_office_organization_id
        )

        if not include_deleted:
            stmt = stmt.where(
                EmployeeOfficeOrganization.mark_flag.is_(False)
            )

        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)

        employee_office_organization = db.scalar(stmt)

        if employee_office_organization is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=EMPLOYEE_OFFICE_ORGANIZATION_NOT_FOUND_DETAIL,
            )

        return employee_office_organization

    @staticmethod
    def get_employee_office_organizations(
        db: Session,
        skip: int = DBConstants.DEFAULT_PAGE_SKIP,
        limit: int = DBConstants.DEFAULT_PAGE_LIMIT,
        employee_code: str | None = None,
        field_id: int | None = None,
        department_id: int | None = None,
        division_id: int | None = None,
        position_id: int | None = None,
        routes_id: int | None = None,
        only_effective: bool = False,
        work_date: date | None = None,
        include_deleted: bool = False,
    ) -> list[EmployeeOfficeOrganization]:
        stmt = select(EmployeeOfficeOrganization)

        if not include_deleted:
            stmt = stmt.where(
                EmployeeOfficeOrganization.mark_flag.is_(False)
            )

        filters = (
            (EmployeeOfficeOrganization.employee_code, employee_code),
            (EmployeeOfficeOrganization.field_id, field_id),
            (EmployeeOfficeOrganization.department_id, department_id),
            (EmployeeOfficeOrganization.division_id, division_id),
            (EmployeeOfficeOrganization.position_id, position_id),
            (EmployeeOfficeOrganization.routes_id, routes_id),
        )

        for filter_column, value in filters:
            if value is not None:
                stmt = stmt.where(filter_column == value)

        if only_effective or work_date is not None:
            stmt = EmployeeOfficeOrganizationService._apply_effective_date_filter(
                stmt=stmt,
                work_date=work_date or date.today(),
            )

        stmt = (
            stmt.order_by(
                EmployeeOfficeOrganization.employee_code.asc(),
                EmployeeOfficeOrganization.effective_from.desc(),
                EmployeeOfficeOrganization.employee_office_organization_id.desc(),
            )
            .offset(skip)
            .limit(limit)
        )

        return list(db.scalars(stmt).all())

    @staticmethod
    def create_employee_office_organization(
        db: Session,
        payload: EmployeeOfficeOrganizationCreate,
    ) -> EmployeeOfficeOrganization:
        try:
            EmployeeOfficeOrganizationService._lock_employee(
                db=db,
                employee_code=payload.employee_code,
            )

            EmployeeOfficeOrganizationService._validate_employee_exists(
                db=db,
                employee_code=payload.created_by,
            )

            EmployeeOfficeOrganizationService._validate_organization_references(
                db=db,
                field_id=payload.field_id,
                department_id=payload.department_id,
                division_id=payload.division_id,
                position_id=payload.position_id,
                routes_id=payload.routes_id,
            )

            EmployeeOfficeOrganizationService._validate_effective_dates(
                effective_from=payload.effective_from,
                effective_to=payload.effective_to,
            )
            EmployeeOfficeOrganizationService._validate_no_deleted_duplicate(
                db=db,
                employee_code=payload.employee_code,
                effective_from=payload.effective_from,
            )

            EmployeeOfficeOrganizationService._validate_no_overlapping_organization(
                db=db,
                employee_code=payload.employee_code,
                effective_from=payload.effective_from,
                effective_to=payload.effective_to,
            )

            employee_office_organization = EmployeeOfficeOrganization(
                **payload.model_dump(),
                mark_flag=False,
            )

            db.add(employee_office_organization)

            EmployeeOfficeOrganizationService._commit(
                db=db,
                employee_office_organization=employee_office_organization,
            )

            return employee_office_organization
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def update_employee_office_organization(
        db: Session,
        employee_office_organization_id: int,
        payload: EmployeeOfficeOrganizationUpdate,
    ) -> EmployeeOfficeOrganization:
        try:
            # อ่านเฉพาะ employee_code เพื่อล็อกพนักงานก่อนล็อกประวัติ
            # ใช้ลำดับการล็อกเดียวกับ Create
            stmt = select(EmployeeOfficeOrganization.employee_code).where(
                EmployeeOfficeOrganization.employee_office_organization_id
                == employee_office_organization_id,
                EmployeeOfficeOrganization.mark_flag.is_(False),
            )
            employee_code = db.scalar(stmt)

            if employee_code is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=EMPLOYEE_OFFICE_ORGANIZATION_NOT_FOUND_DETAIL,
                )

            EmployeeOfficeOrganizationService._lock_employee(
                db=db,
                employee_code=employee_code,
            )

            employee_office_organization = (
                EmployeeOfficeOrganizationService.get_employee_office_organization(
                    db=db,
                    employee_office_organization_id=employee_office_organization_id,
                    for_update=True,
                )
            )

            EmployeeOfficeOrganizationService._validate_employee_exists(
                db=db,
                employee_code=payload.updated_by,
            )

            # ไม่ส่งค่า = คงข้อมูลเดิม; ส่ง null = ล้างค่าในคอลัมน์ที่อนุญาต
            update_data = payload.model_dump(
                exclude_unset=True,
                exclude={"updated_by"},
            )

            new_field_id = update_data.get(
                "field_id", employee_office_organization.field_id
            )
            new_department_id = update_data.get(
                "department_id", employee_office_organization.department_id
            )
            new_division_id = update_data.get(
                "division_id", employee_office_organization.division_id
            )
            new_position_id = update_data.get(
                "position_id", employee_office_organization.position_id
            )
            new_routes_id = update_data.get(
                "routes_id", employee_office_organization.routes_id
            )
            new_effective_from = update_data.get(
                "effective_from", employee_office_organization.effective_from
            )
            new_effective_to = update_data.get(
                "effective_to", employee_office_organization.effective_to
            )

            EmployeeOfficeOrganizationService._validate_organization_references(
                db=db,
                field_id=new_field_id,
                department_id=new_department_id,
                division_id=new_division_id,
                position_id=new_position_id,
                routes_id=new_routes_id,
            )

            EmployeeOfficeOrganizationService._validate_effective_dates(
                effective_from=new_effective_from,
                effective_to=new_effective_to,
            )

            EmployeeOfficeOrganizationService._validate_no_deleted_duplicate(
                db=db,
                employee_code=employee_code,
                effective_from=new_effective_from,
            )

            EmployeeOfficeOrganizationService._validate_no_overlapping_organization(
                db=db,
                employee_code=employee_code,
                effective_from=new_effective_from,
                effective_to=new_effective_to,
                exclude_id=employee_office_organization_id,
            )

            for field, value in update_data.items():
                setattr(employee_office_organization, field, value)

            employee_office_organization.updated_by = payload.updated_by

            EmployeeOfficeOrganizationService._commit(
                db=db,
                employee_office_organization=employee_office_organization,
            )

            return employee_office_organization
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def _get_locked_organization_for_action(
        db: Session,
        employee_office_organization_id: int,
    ) -> EmployeeOfficeOrganization:
        # ล็อก employee ก่อนประวัติ เพื่อใช้ลำดับเดียวกับ Create / Update
        stmt = select(EmployeeOfficeOrganization.employee_code).where(
            EmployeeOfficeOrganization.employee_office_organization_id
            == employee_office_organization_id
        )
        employee_code = db.scalar(stmt)

        if employee_code is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=EMPLOYEE_OFFICE_ORGANIZATION_NOT_FOUND_DETAIL,
            )

        EmployeeOfficeOrganizationService._lock_employee(
            db=db,
            employee_code=employee_code,
        )

        return EmployeeOfficeOrganizationService.get_employee_office_organization(
            db=db,
            employee_office_organization_id=employee_office_organization_id,
            for_update=True,
            include_deleted=True,
        )

    @staticmethod
    def soft_delete_employee_office_organization(
        db: Session,
        employee_office_organization_id: int,
        payload: EmployeeOfficeOrganizationAction,
    ) -> EmployeeOfficeOrganization:
        try:
            employee_office_organization = (
                EmployeeOfficeOrganizationService._get_locked_organization_for_action(
                    db=db,
                    employee_office_organization_id=employee_office_organization_id,
                )
            )

            if employee_office_organization.mark_flag:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=EMPLOYEE_OFFICE_ORGANIZATION_NOT_FOUND_DETAIL,
                )

            EmployeeOfficeOrganizationService._validate_employee_exists(
                db=db,
                employee_code=payload.updated_by,
            )

            # ใช้สำหรับยกเลิกรายการที่บันทึกผิด ไม่ใช่สิ้นสุดการโยกย้าย
            # คง effective_from / effective_to และข้อมูลเดิมทั้งหมด
            employee_office_organization.mark_flag = True
            employee_office_organization.updated_by = payload.updated_by

            EmployeeOfficeOrganizationService._commit(
                db=db,
                employee_office_organization=employee_office_organization,
            )

            return employee_office_organization
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def restore_employee_office_organization(
        db: Session,
        employee_office_organization_id: int,
        payload: EmployeeOfficeOrganizationAction,
    ) -> EmployeeOfficeOrganization:
        try:
            employee_office_organization = (
                EmployeeOfficeOrganizationService._get_locked_organization_for_action(
                    db=db,
                    employee_office_organization_id=employee_office_organization_id,
                )
            )

            if not employee_office_organization.mark_flag:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=EMPLOYEE_OFFICE_ORGANIZATION_NOT_DELETED_DETAIL,
                )

            EmployeeOfficeOrganizationService._validate_employee_exists(
                db=db,
                employee_code=payload.updated_by,
            )

            EmployeeOfficeOrganizationService._validate_organization_references(
                db=db,
                field_id=employee_office_organization.field_id,
                department_id=employee_office_organization.department_id,
                division_id=employee_office_organization.division_id,
                position_id=employee_office_organization.position_id,
                routes_id=employee_office_organization.routes_id,
            )

            EmployeeOfficeOrganizationService._validate_effective_dates(
                effective_from=employee_office_organization.effective_from,
                effective_to=employee_office_organization.effective_to,
            )

            # ตรวจช่วงวันที่กับรายการที่ไม่ถูกลบก่อนกู้คืน
            EmployeeOfficeOrganizationService._validate_no_overlapping_organization(
                db=db,
                employee_code=employee_office_organization.employee_code,
                effective_from=employee_office_organization.effective_from,
                effective_to=employee_office_organization.effective_to,
                exclude_id=employee_office_organization_id,
            )

            employee_office_organization.mark_flag = False
            employee_office_organization.updated_by = payload.updated_by

            EmployeeOfficeOrganizationService._commit(
                db=db,
                employee_office_organization=employee_office_organization,
            )

            return employee_office_organization
        except Exception:
            db.rollback()
            raise
