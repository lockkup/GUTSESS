
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import DBConstants
from app.models.employees import Employees
from app.models.work_report import WorkReport
from app.models.work_report_plan_item import WorkReportPlanItem
from app.models.work_report_personnel_position import WorkReportPersonnelPosition
from app.schemas.work_report_plan_item import (
    WorkReportPlanItemCreate,
    WorkReportPlanItemUpdate,
)


class WorkReportPlanItemService:
    """
    CRUD for planned report sections 1-7.
    Never writes off-plan report items.
    """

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
    ) -> None:
        employee = db.scalar(
            select(Employees).where(
                Employees.employee_code == employee_code,
            )
        )

        if (
            employee is None
            or bool(getattr(employee, "mark_flag", False))
            or getattr(employee, "is_active", True) is False
        ):
            WorkReportPlanItemService._raise_not_found(
                "Employee not found or inactive"
            )

    # ============================================================
    # Parent report validation
    # ============================================================

    @staticmethod
    def _ensure_planned_report(
        db: Session,
        work_report_id: int,
        *,
        for_write: bool = False,
    ) -> WorkReport:
        stmt = select(WorkReport).where(
            WorkReport.work_report_id == work_report_id,
        )

        if for_write:
            stmt = stmt.with_for_update()

        report = db.scalar(stmt)

        if report is None or bool(report.mark_flag):
            WorkReportPlanItemService._raise_not_found(
                "Work report not found"
            )

        if report.report_type != "planned":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Work report must have "
                    "report_type='planned'"
                ),
            )

        if for_write and (
            not bool(report.is_active)
            or report.report_status != "active"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Cannot modify an inactive "
                    "or cancelled work report"
                ),
            )

        return report

    # ============================================================
    # Item lookup
    # ============================================================

    @staticmethod
    def _get_existing_item(
        db: Session,
        work_report_plan_item_id: int,
        *,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> WorkReportPlanItem:
        stmt = select(WorkReportPlanItem).where(
            WorkReportPlanItem.work_report_plan_item_id
            == work_report_plan_item_id,
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportPlanItem.mark_flag.is_(False)
            )

        if for_update:
            stmt = stmt.with_for_update()

        item = db.scalar(stmt)

        if item is None:
            WorkReportPlanItemService._raise_not_found(
                "Planned report item not found"
            )

        return item

    # ============================================================
    # Sequence validation
    # ============================================================

    @staticmethod
    def _ensure_sequence_available(
        db: Session,
        *,
        work_report_id: int,
        section_no: int,
        sequence_no: int,
        exclude_item_id: int | None = None,
    ) -> None:
        # Inactive records still reserve their sequence
        # until soft-deleted.

        stmt = select(
            WorkReportPlanItem.work_report_plan_item_id
        ).where(
            WorkReportPlanItem.work_report_id
            == work_report_id,
            WorkReportPlanItem.section_no
            == section_no,
            WorkReportPlanItem.sequence_no
            == sequence_no,
            WorkReportPlanItem.mark_flag.is_(False),
        )

        if exclude_item_id is not None:
            stmt = stmt.where(
                WorkReportPlanItem.work_report_plan_item_id
                != exclude_item_id
            )

        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Sequence already exists "
                    "in this report section"
                ),
            )

    # ============================================================
    # Personnel validation
    # ============================================================

    @staticmethod
    def _validate_personnel_counts(
        total_personnel: int | None,
        absent_personnel: int | None,
    ) -> None:
        if (
            total_personnel is not None
            and absent_personnel is not None
            and absent_personnel > total_personnel
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "absent_personnel must not exceed "
                    "total_personnel"
                ),
            )

    # ============================================================
    # Personnel position validation (section 1 only)
    # ============================================================

    @staticmethod
    def _validate_personnel_position_section(
        section_no: int,
        personnel_position_id: int | None,
    ) -> None:
        if personnel_position_id is not None and section_no != 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="personnel_position_id is only allowed for section_no = 1",
            )

    @staticmethod
    def _get_active_personnel_position(
        db: Session,
        personnel_position_id: int,
    ) -> WorkReportPersonnelPosition:
        position = db.scalar(
            select(WorkReportPersonnelPosition).where(
                WorkReportPersonnelPosition.personnel_position_id
                == personnel_position_id,
                WorkReportPersonnelPosition.is_active.is_(True),
                WorkReportPersonnelPosition.mark_flag.is_(False),
            )
        )

        if position is None:
            WorkReportPlanItemService._raise_not_found(
                "Personnel position not found or inactive"
            )

        return position

    @staticmethod
    def _ensure_personnel_position_available(
        db: Session,
        *,
        work_report_id: int,
        personnel_position_id: int | None,
        position_name: str,
        exclude_item_id: int | None = None,
    ) -> None:
        # Match legacy rows by name and linked rows by ID.
        # Inactive items still reserve their position until soft-deleted.
        name_match = (
            func.trim(WorkReportPlanItem.section_item)
            == position_name.strip()
        )

        if personnel_position_id is not None:
            position_match = or_(
                WorkReportPlanItem.personnel_position_id
                == personnel_position_id,
                and_(
                    WorkReportPlanItem.personnel_position_id.is_(None),
                    name_match,
                ),
            )
        else:
            position_match = name_match

        stmt = select(
            WorkReportPlanItem.work_report_plan_item_id
        ).where(
            WorkReportPlanItem.work_report_id == work_report_id,
            WorkReportPlanItem.section_no == 1,
            WorkReportPlanItem.mark_flag.is_(False),
            position_match,
        )

        if exclude_item_id is not None:
            stmt = stmt.where(
                WorkReportPlanItem.work_report_plan_item_id
                != exclude_item_id,
            )

        if db.scalar(stmt.limit(1)) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Personnel position already exists in this report section",
            )

    # ============================================================
    # Commit and refresh
    # ============================================================

    @staticmethod
    def _commit_and_refresh(
        db: Session,
        item: WorkReportPlanItem,
    ) -> WorkReportPlanItem:
        try:
            db.commit()

        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Cannot save planned report item: "
                    "duplicate sequence or invalid reference"
                ),
            ) from exc

        db.refresh(item)

        return item

    # ============================================================
    # Create
    # ============================================================

    @staticmethod
    def create_work_report_plan_item(
        db: Session,
        payload: WorkReportPlanItemCreate,
    ) -> WorkReportPlanItem:
        data = payload.model_dump()
        created_by = data.pop("created_by")

        WorkReportPlanItemService._ensure_planned_report(
            db,
            data["work_report_id"],
            for_write=True,
        )

        WorkReportPlanItemService._ensure_employee_exists(
            db,
            created_by,
        )

        WorkReportPlanItemService._validate_personnel_counts(
            data.get("total_personnel"),
            data.get("absent_personnel"),
        )

        WorkReportPlanItemService._ensure_sequence_available(
            db,
            work_report_id=data["work_report_id"],
            section_no=data["section_no"],
            sequence_no=data["sequence_no"],
        )

        personnel_position_id = data.get("personnel_position_id")

        WorkReportPlanItemService._validate_personnel_position_section(
            data["section_no"],
            personnel_position_id,
        )

        if data["section_no"] == 1:
            if personnel_position_id is not None:
                position = WorkReportPlanItemService._get_active_personnel_position(
                    db,
                    personnel_position_id,
                )
                # Store the master name as a snapshot for historical reports.
                data["section_item"] = position.position_name

            WorkReportPlanItemService._ensure_personnel_position_available(
                db,
                work_report_id=data["work_report_id"],
                personnel_position_id=personnel_position_id,
                position_name=data["section_item"],
            )

        item = WorkReportPlanItem(
            **data,
            created_by=created_by,
            mark_flag=False,
        )

        db.add(item)

        return WorkReportPlanItemService._commit_and_refresh(
            db,
            item,
        )

    # ============================================================
    # Get by ID
    # ============================================================

    @staticmethod
    def get_work_report_plan_item_by_id(
        db: Session,
        work_report_plan_item_id: int,
        include_deleted: bool = False,
    ) -> WorkReportPlanItem:
        item = WorkReportPlanItemService._get_existing_item(
            db,
            work_report_plan_item_id,
            include_deleted=include_deleted,
        )

        WorkReportPlanItemService._ensure_planned_report(
            db,
            item.work_report_id,
        )

        return item

    # ============================================================
    # Get list
    # ============================================================

    @staticmethod
    def get_work_report_plan_items(
        db: Session,
        skip: int = DBConstants.DEFAULT_PAGE_SKIP,
        limit: int = DBConstants.DEFAULT_PAGE_LIMIT,
        work_report_id: int | None = None,
        section_no: int | None = None,
        is_active: bool | None = None,
        include_deleted: bool = False,
    ) -> list[WorkReportPlanItem]:
        stmt = (
            select(WorkReportPlanItem)
            .join(
                WorkReport,
                WorkReport.work_report_id
                == WorkReportPlanItem.work_report_id,
            )
            .where(
                WorkReport.report_type == "planned",
                WorkReport.mark_flag.is_(False),
            )
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportPlanItem.mark_flag.is_(False)
            )

        if work_report_id is not None:
            stmt = stmt.where(
                WorkReportPlanItem.work_report_id
                == work_report_id
            )

        if section_no is not None:
            stmt = stmt.where(
                WorkReportPlanItem.section_no == section_no
            )

        if is_active is not None:
            stmt = stmt.where(
                WorkReportPlanItem.is_active.is_(is_active)
            )

        stmt = (
            stmt.order_by(
                WorkReportPlanItem.work_report_id.asc(),
                WorkReportPlanItem.section_no.asc(),
                WorkReportPlanItem.sequence_no.asc(),
                WorkReportPlanItem.work_report_plan_item_id.asc(),
            )
            .offset(skip)
            .limit(limit)
        )

        return list(db.scalars(stmt).all())

    # ============================================================
    # Update
    # ============================================================

    @staticmethod
    def update_work_report_plan_item(
        db: Session,
        work_report_plan_item_id: int,
        payload: WorkReportPlanItemUpdate,
    ) -> WorkReportPlanItem:
        item = WorkReportPlanItemService._get_existing_item(
            db,
            work_report_plan_item_id,
            for_update=True,
        )

        WorkReportPlanItemService._ensure_planned_report(
            db,
            item.work_report_id,
            for_write=True,
        )

        data = payload.model_dump(exclude_unset=True)
        updated_by = data.pop("updated_by")

        WorkReportPlanItemService._ensure_employee_exists(
            db,
            updated_by,
        )

        section_no = data.get(
            "section_no",
            item.section_no,
        )

        if section_no != item.section_no and (
            section_no == DBConstants.WORK_REPORT_PLAN_SECTION_NO_MIN
            or item.section_no == DBConstants.WORK_REPORT_PLAN_SECTION_NO_MIN
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot move a section 1 personnel item",
            )

        sequence_no = data.get(
            "sequence_no",
            item.sequence_no,
        )

        total_personnel = data.get(
            "total_personnel",
            item.total_personnel,
        )

        absent_personnel = data.get(
            "absent_personnel",
            item.absent_personnel,
        )

        WorkReportPlanItemService._validate_personnel_counts(
            total_personnel,
            absent_personnel,
        )

        WorkReportPlanItemService._ensure_sequence_available(
            db,
            work_report_id=item.work_report_id,
            section_no=section_no,
            sequence_no=sequence_no,
            exclude_item_id=item.work_report_plan_item_id,
        )

        personnel_position_id = data.get(
            "personnel_position_id",
            item.personnel_position_id,
        )

        WorkReportPlanItemService._validate_personnel_position_section(
            section_no,
            personnel_position_id,
        )

        if section_no == 1:
            position_changed = personnel_position_id != item.personnel_position_id

            if position_changed and personnel_position_id is not None:
                position = WorkReportPlanItemService._get_active_personnel_position(
                    db,
                    personnel_position_id,
                )
                data["section_item"] = position.position_name
            elif personnel_position_id is not None:
                # Keep the saved name when the reference is unchanged, even if
                # the master position was renamed or deactivated later.
                data.pop("section_item", None)

            section_item = data.get("section_item", item.section_item)

            if position_changed or section_item != item.section_item:
                WorkReportPlanItemService._ensure_personnel_position_available(
                    db,
                    work_report_id=item.work_report_id,
                    personnel_position_id=personnel_position_id,
                    position_name=section_item,
                    exclude_item_id=item.work_report_plan_item_id,
                )

        for field, value in data.items():
            setattr(item, field, value)

        item.updated_by = updated_by

        return WorkReportPlanItemService._commit_and_refresh(
            db,
            item,
        )

    # ============================================================
    # Activate / Deactivate
    # ============================================================

    @staticmethod
    def _set_active(
        db: Session,
        work_report_plan_item_id: int,
        updated_by: str,
        is_active: bool,
    ) -> WorkReportPlanItem:
        item = WorkReportPlanItemService._get_existing_item(
            db,
            work_report_plan_item_id,
            for_update=True,
        )

        WorkReportPlanItemService._ensure_planned_report(
            db,
            item.work_report_id,
            for_write=True,
        )

        WorkReportPlanItemService._ensure_employee_exists(
            db,
            updated_by,
        )

        item.is_active = is_active
        item.updated_by = updated_by

        return WorkReportPlanItemService._commit_and_refresh(
            db,
            item,
        )

    @staticmethod
    def deactivate_work_report_plan_item(
        db: Session,
        work_report_plan_item_id: int,
        updated_by: str,
    ) -> WorkReportPlanItem:
        return WorkReportPlanItemService._set_active(
            db,
            work_report_plan_item_id,
            updated_by,
            False,
        )

    @staticmethod
    def activate_work_report_plan_item(
        db: Session,
        work_report_plan_item_id: int,
        updated_by: str,
    ) -> WorkReportPlanItem:
        return WorkReportPlanItemService._set_active(
            db,
            work_report_plan_item_id,
            updated_by,
            True,
        )

    # ============================================================
    # Soft delete
    # ============================================================

    @staticmethod
    def delete_work_report_plan_item(
        db: Session,
        work_report_plan_item_id: int,
        updated_by: str,
    ) -> WorkReportPlanItem:
        """
        Soft-delete only.
        Linked site access and personnel are not deleted.
        """

        item = WorkReportPlanItemService._get_existing_item(
            db,
            work_report_plan_item_id,
            for_update=True,
        )

        WorkReportPlanItemService._ensure_planned_report(
            db,
            item.work_report_id,
            for_write=True,
        )

        WorkReportPlanItemService._ensure_employee_exists(
            db,
            updated_by,
        )

        item.mark_flag = True
        item.is_active = False
        item.updated_by = updated_by

        return WorkReportPlanItemService._commit_and_refresh(
            db,
            item,
        )
