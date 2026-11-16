
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import DBConstants
from app.core.error_messages import (
    CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
    INVALID_REFERENCE_DETAIL,
    UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
)
from app.models.employees import Employees
from app.models.work_report import WorkReport
from app.models.work_report_plan_item import WorkReportPlanItem
from app.models.work_report_site_access import WorkReportSiteAccess
from app.schemas.work_report_site_access import (
    WorkReportSiteAccessCreate,
    WorkReportSiteAccessUpdate,
)


class WorkReportSiteAccessService:
    # ============================================================
    # Common
    # ============================================================

    @staticmethod
    def _raise_not_found(detail: str) -> None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )

    # ============================================================
    # Employee validation
    # ============================================================

    @staticmethod
    def _ensure_employee_exists(
        db: Session,
        employee_code: str,
        detail: str,
    ) -> None:
        stmt = select(Employees).where(
            Employees.employee_code == employee_code,
        )

        employee = db.scalar(stmt)

        if (
            employee is None
            or bool(getattr(employee, "mark_flag", False))
            or getattr(employee, "is_active", True) is False
        ):
            WorkReportSiteAccessService._raise_not_found(
                detail
            )

    # ============================================================
    # Validate planned report and section 2
    # ============================================================

    @staticmethod
    def _ensure_planned_site(
        db: Session,
        work_report_plan_item_id: int,
        *,
        for_write: bool = False,
    ) -> WorkReportPlanItem:
        stmt = select(WorkReportPlanItem).where(
            WorkReportPlanItem.work_report_plan_item_id
            == work_report_plan_item_id,
        )

        if for_write:
            stmt = stmt.with_for_update()

        site = db.scalar(stmt)

        if site is None or site.mark_flag:
            WorkReportSiteAccessService._raise_not_found(
                "Planned report site not found"
            )

        if site.section_no != 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Site access is only allowed "
                    "for section 2"
                ),
            )

        report_stmt = select(WorkReport).where(
            WorkReport.work_report_id
            == site.work_report_id,
        )

        if for_write:
            report_stmt = report_stmt.with_for_update()

        report = db.scalar(report_stmt)

        if report is None or report.mark_flag:
            WorkReportSiteAccessService._raise_not_found(
                "Work report not found"
            )

        if report.report_type != "planned":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Site access requires "
                    "report_type='planned'"
                ),
            )

        if for_write and (
            not site.is_active
            or not report.is_active
            or report.report_status != "active"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Cannot modify an inactive "
                    "or cancelled planned report"
                ),
            )

        return site

    # ============================================================
    # Get existing site access
    # ============================================================

    @staticmethod
    def _get_existing_site_access(
        db: Session,
        work_report_site_access_id: int,
        *,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> WorkReportSiteAccess:
        stmt = select(WorkReportSiteAccess).where(
            WorkReportSiteAccess.work_report_site_access_id
            == work_report_site_access_id,
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportSiteAccess.mark_flag.is_(False),
            )

        if for_update:
            stmt = stmt.with_for_update()

        site_access = db.scalar(stmt)

        if site_access is None:
            WorkReportSiteAccessService._raise_not_found(
                "Work report site access not found"
            )

        WorkReportSiteAccessService._ensure_planned_site(
            db=db,
            work_report_plan_item_id=(
                site_access.work_report_plan_item_id
            ),
            for_write=for_update,
        )

        return site_access

    # ============================================================
    # Commit and refresh
    # ============================================================

    @staticmethod
    def _commit_and_refresh(
        db: Session,
        instance: WorkReportSiteAccess,
    ) -> WorkReportSiteAccess:
        try:
            db.commit()

        except IntegrityError as exc:
            db.rollback()

            error_args = getattr(
                getattr(exc, "orig", None),
                "args",
                (),
            )

            if error_args and error_args[0] == 1062:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Site access already exists "
                        "for this planned item"
                    ),
                ) from exc

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

        db.refresh(instance)

        return instance

    # ============================================================
    # Create
    # ============================================================

    @staticmethod
    def create_work_report_site_access(
        db: Session,
        payload: WorkReportSiteAccessCreate,
    ) -> WorkReportSiteAccess:
        create_data = payload.model_dump()
        work_report_plan_item_id = create_data[
            "work_report_plan_item_id"
        ]
        created_by = create_data["created_by"]

        WorkReportSiteAccessService._ensure_planned_site(
            db=db,
            work_report_plan_item_id=work_report_plan_item_id,
            for_write=True,
        )

        WorkReportSiteAccessService._ensure_employee_exists(
            db=db,
            employee_code=created_by,
            detail=CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        existing = db.scalar(
            select(WorkReportSiteAccess)
            .where(
                WorkReportSiteAccess.work_report_plan_item_id
                == work_report_plan_item_id,
            )
            .with_for_update()
        )

        if existing is not None:
            if not existing.mark_flag:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Site access already exists for this "
                        "planned item"
                    ),
                )

            # Restore the same row; retain its original creator and timestamp.
            existing.mark_flag = False
            existing.is_active = create_data["is_active"]
            existing.access_permission = create_data[
                "access_permission"
            ]
            existing.updated_by = created_by

            return WorkReportSiteAccessService._commit_and_refresh(
                db=db,
                instance=existing,
            )

        site_access = WorkReportSiteAccess(
            **create_data,
            mark_flag=False,
        )

        db.add(site_access)

        return WorkReportSiteAccessService._commit_and_refresh(
            db=db,
            instance=site_access,
        )

    # ============================================================
    # Get by ID
    # ============================================================

    @staticmethod
    def get_work_report_site_access_by_id(
        db: Session,
        work_report_site_access_id: int,
        include_deleted: bool = False,
    ) -> WorkReportSiteAccess:
        return WorkReportSiteAccessService._get_existing_site_access(
            db=db,
            work_report_site_access_id=work_report_site_access_id,
            include_deleted=include_deleted,
        )

    # ============================================================
    # Get list
    # ============================================================

    @staticmethod
    def get_work_report_site_accesses(
        db: Session,
        skip: int = DBConstants.DEFAULT_PAGE_SKIP,
        limit: int = DBConstants.DEFAULT_PAGE_LIMIT,
        work_report_plan_item_id: int | None = None,
        is_active: bool | None = None,
        include_deleted: bool = False,
    ) -> list[WorkReportSiteAccess]:
        stmt = (
            select(WorkReportSiteAccess)
            .join(
                WorkReportPlanItem,
                WorkReportSiteAccess.work_report_plan_item_id
                == WorkReportPlanItem.work_report_plan_item_id,
            )
            .join(
                WorkReport,
                WorkReportPlanItem.work_report_id
                == WorkReport.work_report_id,
            )
            .where(
                WorkReport.report_type == "planned",
                WorkReport.mark_flag.is_(False),
                WorkReportPlanItem.section_no == 2,
                WorkReportPlanItem.mark_flag.is_(False),
            )
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportSiteAccess.mark_flag.is_(False),
            )

        if work_report_plan_item_id is not None:
            stmt = stmt.where(
                WorkReportSiteAccess.work_report_plan_item_id
                == work_report_plan_item_id,
            )

        if is_active is not None:
            stmt = stmt.where(
                WorkReportSiteAccess.is_active.is_(is_active),
            )

        stmt = (
            stmt.order_by(
                WorkReportSiteAccess.work_report_site_access_id.asc(),
            )
            .offset(skip)
            .limit(limit)
        )

        return list(db.scalars(stmt).all())

    # ============================================================
    # Update
    # ============================================================

    @staticmethod
    def update_work_report_site_access(
        db: Session,
        work_report_site_access_id: int,
        payload: WorkReportSiteAccessUpdate,
    ) -> WorkReportSiteAccess:
        site_access = (
            WorkReportSiteAccessService._get_existing_site_access(
                db=db,
                work_report_site_access_id=work_report_site_access_id,
                for_update=True,
            )
        )

        update_data = payload.model_dump(
            exclude_unset=True,
        )

        updated_by = update_data.pop("updated_by")

        WorkReportSiteAccessService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        for field, value in update_data.items():
            setattr(site_access, field, value)

        site_access.updated_by = updated_by

        return WorkReportSiteAccessService._commit_and_refresh(
            db=db,
            instance=site_access,
        )

    # ============================================================
    # Activate / Deactivate
    # ============================================================

    @staticmethod
    def _set_active(
        db: Session,
        work_report_site_access_id: int,
        updated_by: str,
        is_active: bool,
    ) -> WorkReportSiteAccess:
        site_access = (
            WorkReportSiteAccessService._get_existing_site_access(
                db=db,
                work_report_site_access_id=work_report_site_access_id,
                for_update=True,
            )
        )

        WorkReportSiteAccessService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        site_access.is_active = is_active
        site_access.updated_by = updated_by

        return WorkReportSiteAccessService._commit_and_refresh(
            db=db,
            instance=site_access,
        )

    @staticmethod
    def deactivate_work_report_site_access(
        db: Session,
        work_report_site_access_id: int,
        updated_by: str,
    ) -> WorkReportSiteAccess:
        return WorkReportSiteAccessService._set_active(
            db=db,
            work_report_site_access_id=work_report_site_access_id,
            updated_by=updated_by,
            is_active=False,
        )

    @staticmethod
    def activate_work_report_site_access(
        db: Session,
        work_report_site_access_id: int,
        updated_by: str,
    ) -> WorkReportSiteAccess:
        return WorkReportSiteAccessService._set_active(
            db=db,
            work_report_site_access_id=work_report_site_access_id,
            updated_by=updated_by,
            is_active=True,
        )

    # ============================================================
    # Soft delete
    # ============================================================

    @staticmethod
    def delete_work_report_site_access(
        db: Session,
        work_report_site_access_id: int,
        updated_by: str,
    ) -> WorkReportSiteAccess:
        site_access = (
            WorkReportSiteAccessService._get_existing_site_access(
                db=db,
                work_report_site_access_id=work_report_site_access_id,
                for_update=True,
            )
        )

        WorkReportSiteAccessService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        site_access.mark_flag = True
        site_access.is_active = False
        site_access.updated_by = updated_by

        return WorkReportSiteAccessService._commit_and_refresh(
            db=db,
            instance=site_access,
        )
