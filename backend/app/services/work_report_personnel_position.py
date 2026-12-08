from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import DBConstants
from app.core.error_messages import (
    CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
    INVALID_REFERENCE_DETAIL,
    UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
    WORK_REPORT_PERSONNEL_POSITION_NAME_ALREADY_EXISTS_DETAIL,
    WORK_REPORT_PERSONNEL_POSITION_NOT_FOUND_DETAIL,
)
from app.models.employees import Employees
from app.models.work_report_personnel_position import WorkReportPersonnelPosition
from app.schemas.work_report_personnel_position import (
    WorkReportPersonnelPositionCreate,
    WorkReportPersonnelPositionUpdate,
)


class WorkReportPersonnelPositionService:
    @staticmethod
    def _is_deleted_or_inactive(record: Any) -> bool:
        if bool(getattr(record, "mark_flag", False)):
            return True

        if not bool(getattr(record, "is_active", True)):
            return True

        return False

    @staticmethod
    def _raise_not_found(detail: str) -> None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )

    @staticmethod
    def _get_employee(
        db: Session,
        employee_code: str,
    ) -> Employees | None:
        stmt = select(Employees).where(
            Employees.employee_code == employee_code,
        )
        return db.scalar(stmt)

    @staticmethod
    def _ensure_employee_exists(
        db: Session,
        employee_code: str,
        detail: str,
    ) -> Employees:
        employee = WorkReportPersonnelPositionService._get_employee(
            db=db,
            employee_code=employee_code,
        )

        if employee is None or WorkReportPersonnelPositionService._is_deleted_or_inactive(
            employee
        ):
            WorkReportPersonnelPositionService._raise_not_found(detail)

        return employee

    @staticmethod
    def _get_existing_work_report_personnel_position(
        db: Session,
        personnel_position_id: int,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> WorkReportPersonnelPosition:
        stmt = select(WorkReportPersonnelPosition).where(
            WorkReportPersonnelPosition.personnel_position_id == personnel_position_id,
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportPersonnelPosition.mark_flag.is_(False),
            )

        if for_update:
            stmt = stmt.with_for_update()

        work_report_personnel_position = db.scalar(stmt)

        if work_report_personnel_position is None:
            WorkReportPersonnelPositionService._raise_not_found(
                WORK_REPORT_PERSONNEL_POSITION_NOT_FOUND_DETAIL
            )

        return work_report_personnel_position

    @staticmethod
    def _ensure_position_name_unique(
        db: Session,
        position_name: str,
        exclude_personnel_position_id: int | None = None,
    ) -> None:
        # ตรวจทุกแถว รวมรายการที่ soft delete แล้ว เพราะฐานข้อมูลกำหนด
        # UniqueConstraint ที่ position_name โดยตรง
        stmt = select(WorkReportPersonnelPosition.personnel_position_id).where(
            WorkReportPersonnelPosition.position_name == position_name,
        )

        if exclude_personnel_position_id is not None:
            stmt = stmt.where(
                WorkReportPersonnelPosition.personnel_position_id
                != exclude_personnel_position_id,
            )

        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=WORK_REPORT_PERSONNEL_POSITION_NAME_ALREADY_EXISTS_DETAIL,
            )

    @staticmethod
    def _commit_and_refresh(
        db: Session,
        instance: WorkReportPersonnelPosition,
    ) -> None:
        try:
            db.commit()
            db.refresh(instance)
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

    @staticmethod
    def create_work_report_personnel_position(
        db: Session,
        payload: WorkReportPersonnelPositionCreate,
    ) -> WorkReportPersonnelPosition:
        create_data = payload.model_dump()

        WorkReportPersonnelPositionService._ensure_employee_exists(
            db=db,
            employee_code=create_data["created_by"],
            detail=CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        WorkReportPersonnelPositionService._ensure_position_name_unique(
            db=db,
            position_name=create_data["position_name"],
        )

        work_report_personnel_position = WorkReportPersonnelPosition(
            **create_data,
            mark_flag=False,
        )

        db.add(work_report_personnel_position)

        WorkReportPersonnelPositionService._commit_and_refresh(
            db=db,
            instance=work_report_personnel_position,
        )

        return work_report_personnel_position

    @staticmethod
    def get_work_report_personnel_position_by_id(
        db: Session,
        personnel_position_id: int,
        include_deleted: bool = False,
    ) -> WorkReportPersonnelPosition:
        return WorkReportPersonnelPositionService._get_existing_work_report_personnel_position(
            db=db,
            personnel_position_id=personnel_position_id,
            include_deleted=include_deleted,
        )

    @staticmethod
    def get_work_report_personnel_positions(
        db: Session,
        skip: int = DBConstants.DEFAULT_PAGE_SKIP,
        limit: int = DBConstants.DEFAULT_PAGE_LIMIT,
        position_name: str | None = None,
        is_active: bool | None = True,
        include_deleted: bool = False,
    ) -> list[WorkReportPersonnelPosition]:
        stmt = select(WorkReportPersonnelPosition)

        if not include_deleted:
            stmt = stmt.where(
                WorkReportPersonnelPosition.mark_flag.is_(False),
            )

        if position_name:
            stmt = stmt.where(
                WorkReportPersonnelPosition.position_name.contains(
                    position_name.strip(),
                    autoescape=True,
                ),
            )

        if is_active is not None:
            stmt = stmt.where(
                WorkReportPersonnelPosition.is_active.is_(is_active),
            )

        stmt = (
            stmt.order_by(
                WorkReportPersonnelPosition.sequence_no.asc(),
                WorkReportPersonnelPosition.personnel_position_id.asc(),
            )
            .offset(skip)
            .limit(limit)
        )

        return list(db.scalars(stmt).all())

    @staticmethod
    def update_work_report_personnel_position(
        db: Session,
        personnel_position_id: int,
        payload: WorkReportPersonnelPositionUpdate,
    ) -> WorkReportPersonnelPosition:
        work_report_personnel_position = (
            WorkReportPersonnelPositionService._get_existing_work_report_personnel_position(
                db=db,
                personnel_position_id=personnel_position_id,
                include_deleted=False,
                for_update=True,
            )
        )

        update_data = payload.model_dump(exclude_unset=True)

        WorkReportPersonnelPositionService._ensure_employee_exists(
            db=db,
            employee_code=update_data["updated_by"],
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        new_position_name = update_data.get(
            "position_name",
            work_report_personnel_position.position_name,
        )

        if new_position_name != work_report_personnel_position.position_name:
            WorkReportPersonnelPositionService._ensure_position_name_unique(
                db=db,
                position_name=new_position_name,
                exclude_personnel_position_id=personnel_position_id,
            )

        for field, value in update_data.items():
            setattr(work_report_personnel_position, field, value)

        WorkReportPersonnelPositionService._commit_and_refresh(
            db=db,
            instance=work_report_personnel_position,
        )

        return work_report_personnel_position

    @staticmethod
    def deactivate_work_report_personnel_position(
        db: Session,
        personnel_position_id: int,
        updated_by: str,
    ) -> WorkReportPersonnelPosition:
        work_report_personnel_position = (
            WorkReportPersonnelPositionService._get_existing_work_report_personnel_position(
                db=db,
                personnel_position_id=personnel_position_id,
                include_deleted=False,
                for_update=True,
            )
        )

        WorkReportPersonnelPositionService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        work_report_personnel_position.is_active = False
        work_report_personnel_position.updated_by = updated_by

        WorkReportPersonnelPositionService._commit_and_refresh(
            db=db,
            instance=work_report_personnel_position,
        )

        return work_report_personnel_position

    @staticmethod
    def activate_work_report_personnel_position(
        db: Session,
        personnel_position_id: int,
        updated_by: str,
    ) -> WorkReportPersonnelPosition:
        work_report_personnel_position = (
            WorkReportPersonnelPositionService._get_existing_work_report_personnel_position(
                db=db,
                personnel_position_id=personnel_position_id,
                include_deleted=False,
                for_update=True,
            )
        )

        WorkReportPersonnelPositionService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        work_report_personnel_position.is_active = True
        work_report_personnel_position.updated_by = updated_by

        WorkReportPersonnelPositionService._commit_and_refresh(
            db=db,
            instance=work_report_personnel_position,
        )

        return work_report_personnel_position

    @staticmethod
    def delete_work_report_personnel_position(
        db: Session,
        personnel_position_id: int,
        updated_by: str,
    ) -> WorkReportPersonnelPosition:
        work_report_personnel_position = (
            WorkReportPersonnelPositionService._get_existing_work_report_personnel_position(
                db=db,
                personnel_position_id=personnel_position_id,
                include_deleted=False,
                for_update=True,
            )
        )

        WorkReportPersonnelPositionService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        work_report_personnel_position.mark_flag = True
        work_report_personnel_position.is_active = False
        work_report_personnel_position.updated_by = updated_by

        WorkReportPersonnelPositionService._commit_and_refresh(
            db=db,
            instance=work_report_personnel_position,
        )

        return work_report_personnel_position
