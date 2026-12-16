import logging
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import and_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, load_only, selectinload

from app.core.constants import DBConstants
from app.core.error_messages import (
    CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
    INVALID_REFERENCE_DETAIL,
    SITE_LOCATION_NOT_FOUND_DETAIL,
    TIME_RECORD_NOT_FOUND_DETAIL,
    UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
    WORK_REPORT_ALREADY_EXISTS_DETAIL,
    WORK_REPORT_NOT_FOUND_DETAIL,
    WORK_REPORT_PURPOSE_NOT_FOUND_DETAIL,
)
from app.models.employees import Employees
from app.models.shift import Shift
from app.models.site_location import SiteLocation
from app.models.time_record import TimeRecord
from app.models.time_record_image import TimeRecordImage
from app.models.work_report import WorkReport
from app.models.work_report_detail import WorkReportDetail
from app.models.work_report_item import WorkReportItem
from app.models.work_report_item_type import WorkReportItemType
from app.models.work_report_personnel import WorkReportPersonnel
from app.models.work_report_personnel_position import WorkReportPersonnelPosition
from app.models.work_report_plan_item import WorkReportPlanItem
from app.models.work_report_purpose import WorkReportPurpose
from app.models.work_report_purpose_selection import WorkReportPurposeSelection
from app.models.work_report_site_access import WorkReportSiteAccess
from app.schemas.work_report import (
    PlannedSectionRowSave,
    WorkReportCreate,
    WorkReportPlannedCreate,
    WorkReportPlannedDraftSave,
    WorkReportPlannedDraftPatch,
    WorkReportPlannedGuardShiftChange,
    WorkReportUpdate,
)
from app.services.image_storage import ImageStorageError, ImageStorageService
from app.services.work_report_document_sequence import (
    WorkReportDocumentSequenceService,
)
from app.services.work_report_planned_lookup import WorkReportPlannedLookupService

BANGKOK_TIMEZONE = ZoneInfo("Asia/Bangkok")
UNPLANNED_REPORT_TYPE = "unplanned"
PLANNED_REPORT_TYPE = "planned"
SUPPLEMENTAL_ITEM_CODE = "supplemental_inspection"


class WorkReportService:
    @staticmethod
    def _is_deleted_or_inactive(record: Any) -> bool:
        if bool(getattr(record, "mark_flag", False)):
            return True

        if getattr(record, "is_active", True) is False:
            return True

        return False

    @staticmethod
    def _raise_not_found(detail: str) -> None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )

    @staticmethod
    def _active_purpose_selections_option():
        return selectinload(
            WorkReport.purpose_selections.and_(
                WorkReportPurposeSelection.mark_flag.is_(False),
                WorkReportPurposeSelection.is_active.is_(True),
            )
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
        employee = WorkReportService._get_employee(
            db=db,
            employee_code=employee_code,
        )

        if employee is None or WorkReportService._is_deleted_or_inactive(
            employee
        ):
            WorkReportService._raise_not_found(detail)

        return employee

    @staticmethod
    def _ensure_guard_personnel_code(
        db: Session,
        personnel_code: str | None,
    ) -> str | None:
        """Validate planned-report personnel against ESS guards.

        Keep audit employee codes in employees, but store inspected guard IDs
        in work_report_personnel.personnel_code without a guards foreign key.
        """
        code = (personnel_code or "").strip()
        if not code:
            return None
        if len(code) > 10:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Personnel personnel_code exceeds 10 characters",
            )

        # The guards table has no unique key on guards_id: reject ambiguity.
        matching_codes = db.execute(
            text(
                "SELECT guards_id FROM guards "
                "WHERE guards_id = :personnel_code LIMIT 2"
            ),
            {"personnel_code": code},
        ).scalars().all()
        if not matching_codes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Personnel personnel_code does not exist in guards",
            )
        if len(matching_codes) > 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate guards_id in guards",
            )
        return str(matching_codes[0])

    @staticmethod
    def _get_time_record(
        db: Session,
        time_record_id: int,
    ) -> TimeRecord | None:
        stmt = select(TimeRecord).where(
            TimeRecord.time_record_id == time_record_id,
        )
        return db.scalar(stmt)

    @staticmethod
    def _ensure_time_record_exists(
        db: Session,
        time_record_id: int,
    ) -> TimeRecord:
        time_record = WorkReportService._get_time_record(
            db=db,
            time_record_id=time_record_id,
        )

        if time_record is None:
            WorkReportService._raise_not_found(
                TIME_RECORD_NOT_FOUND_DETAIL
            )

        return time_record

    @staticmethod
    def _get_contract_code_for_time_record(
        db: Session,
        time_record: TimeRecord,
    ) -> str:
        location_id = (
            time_record.checkin_location_id
            or time_record.checkout_location_id
        )

        if location_id is None:
            WorkReportService._raise_not_found(
                SITE_LOCATION_NOT_FOUND_DETAIL
            )

        stmt = select(SiteLocation.contract_code).where(
            SiteLocation.location_id == location_id,
        )

        contract_code = db.scalar(stmt)

        if contract_code is None or not contract_code.strip():
            WorkReportService._raise_not_found(
                SITE_LOCATION_NOT_FOUND_DETAIL
            )

        return contract_code.strip()

    @staticmethod
    def _get_work_report_purpose(
        db: Session,
        purpose_id: int,
    ) -> WorkReportPurpose | None:
        stmt = select(WorkReportPurpose).where(
            WorkReportPurpose.purpose_id == purpose_id,
        )
        return db.scalar(stmt)

    @staticmethod
    def _ensure_work_report_purpose_exists(
        db: Session,
        purpose_id: int,
    ) -> WorkReportPurpose:
        work_report_purpose = WorkReportService._get_work_report_purpose(
            db=db,
            purpose_id=purpose_id,
        )

        if (
            work_report_purpose is None
            or WorkReportService._is_deleted_or_inactive(
                work_report_purpose
            )
        ):
            WorkReportService._raise_not_found(
                WORK_REPORT_PURPOSE_NOT_FOUND_DETAIL
            )

        return work_report_purpose

    @staticmethod
    def _ensure_purposes_exist(
        db: Session,
        purpose_selections: list[dict[str, Any]],
    ) -> None:
        for selection in purpose_selections:
            WorkReportService._ensure_work_report_purpose_exists(
                db=db,
                purpose_id=selection["purpose_id"],
            )

    @staticmethod
    def _get_existing_work_report(
        db: Session,
        work_report_id: int,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> WorkReport:
        stmt = (
            select(WorkReport)
            .options(
                WorkReportService._active_purpose_selections_option()
            )
            .where(
                WorkReport.work_report_id == work_report_id,
                WorkReport.report_type == UNPLANNED_REPORT_TYPE,
            )
            .execution_options(populate_existing=True)
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReport.mark_flag.is_(False),
            )

        if for_update:
            stmt = stmt.with_for_update()

        work_report = db.scalar(stmt)

        if work_report is None:
            WorkReportService._raise_not_found(
                WORK_REPORT_NOT_FOUND_DETAIL
            )

        return work_report

    @staticmethod
    def _ensure_time_record_unique(
        db: Session,
        time_record_id: int,
    ) -> None:
        # ตรวจทุกแถว รวมรายการที่ soft delete แล้ว เพราะฐานข้อมูลกำหนด
        # UniqueConstraint ที่ time_record_id โดยตรง
        stmt = select(WorkReport.work_report_id).where(
            WorkReport.time_record_id == time_record_id,
        )

        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=WORK_REPORT_ALREADY_EXISTS_DETAIL,
            )

    @staticmethod
    def _rollback_integrity_error(
        db: Session,
        exc: IntegrityError,
    ) -> None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_REFERENCE_DETAIL,
        ) from exc

    @staticmethod
    def _generate_document_no(
        db: Session,
        contract_code: str,
        document_date: date,
    ) -> str:
        """
        สร้าง document_no โดยจองเลข running แบบ atomic จาก
        work_report_document_sequence

        รูปแบบ:
        {contract_code}_{DDMMBBBB}_{running}

        ตัวอย่าง:
        ทดสอบ03_24092569_01

        WorkReportDocumentSequenceService จะใช้ MySQL
        INSERT ... ON DUPLICATE KEY UPDATE เพื่อป้องกัน
        เลขซ้ำเมื่อมีหลาย request ทำงานพร้อมกัน

        method นี้ไม่ commit transaction เอง
        เพื่อให้การจองเลขและการสร้าง work_report
        commit / rollback ไปพร้อมกัน
        """
        return WorkReportDocumentSequenceService.generate_document_no(
            db=db,
            contract_code=contract_code,
            document_date=document_date,
        )

    @staticmethod
    def _sync_purpose_selections(
        db: Session,
        work_report: WorkReport,
        purpose_selections: list[dict[str, Any]],
        updated_by: str,
    ) -> None:
        WorkReportService._ensure_purposes_exist(
            db=db,
            purpose_selections=purpose_selections,
        )

        stmt = (
            select(WorkReportPurposeSelection)
            .where(
                WorkReportPurposeSelection.work_report_id
                == work_report.work_report_id,
                WorkReportPurposeSelection.mark_flag.is_(False),
            )
            .with_for_update()
        )

        existing_selections = list(db.scalars(stmt).all())
        existing_by_purpose_id = {
            selection.purpose_id: selection
            for selection in existing_selections
        }

        requested_purpose_ids = {
            selection["purpose_id"]
            for selection in purpose_selections
        }

        for existing in existing_selections:
            if existing.purpose_id not in requested_purpose_ids:
                existing.mark_flag = True
                existing.is_active = False
                existing.updated_by = updated_by

        for selection_data in purpose_selections:
            purpose_id = selection_data["purpose_id"]
            purpose_detail = selection_data.get("purpose_detail")

            existing = existing_by_purpose_id.get(purpose_id)

            if existing is not None:
                existing.purpose_detail = purpose_detail
                existing.is_active = True
                existing.updated_by = updated_by
                continue

            db.add(
                WorkReportPurposeSelection(
                    work_report_id=work_report.work_report_id,
                    purpose_id=purpose_id,
                    purpose_detail=purpose_detail,
                    is_active=True,
                    mark_flag=False,
                    created_by=work_report.created_by,
                    updated_by=updated_by,
                )
            )

    @staticmethod
    def ensure_work_report_for_time_record(
        db: Session,
        time_record_id: int,
    ) -> WorkReport:
        existing_stmt = (
            select(WorkReport)
            .options(
                WorkReportService._active_purpose_selections_option()
            )
            .where(
                WorkReport.time_record_id == time_record_id,
            )
            .execution_options(populate_existing=True)
        )

        existing_work_report = db.scalar(existing_stmt)

        if existing_work_report is not None:
            if existing_work_report.report_type != UNPLANNED_REPORT_TYPE:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "This time record belongs to a planned report; "
                        "cannot ensure an unplanned report"
                    ),
                )
            return existing_work_report

        time_record = WorkReportService._ensure_time_record_exists(
            db=db,
            time_record_id=time_record_id,
        )

        created_by = time_record.employee_code

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=created_by,
            detail=CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        contract_code = WorkReportService._get_contract_code_for_time_record(
            db=db,
            time_record=time_record,
        )
        document_date = time_record.work_date

        document_no = WorkReportService._generate_document_no(
            db=db,
            contract_code=contract_code,
            document_date=document_date,
        )

        work_report = WorkReport(
            time_record_id=time_record_id,
            report_type=UNPLANNED_REPORT_TYPE,
            document_no=document_no,
            additional_note=None,
            client_name_prefix=None,
            client_first_name=None,
            client_last_name=None,
            client_position=None,
            signature_path=None,
            signature_datetime=None,
            is_active=True,
            report_status="active",
            mark_flag=False,
            created_by=created_by,
            updated_by=None,
        )

        try:
            db.add(work_report)
            db.commit()
        except IntegrityError as exc:
            db.rollback()

            # ป้องกันกรณี request เดียวกันเข้ามาพร้อมกัน
            # สำหรับ time_record_id เดียวกัน:
            # request ที่สร้างสำเร็จแล้วให้คืน work_report เดิม
            existing_after_rollback = db.scalar(
                select(WorkReport)
                .options(
                    WorkReportService._active_purpose_selections_option()
                )
                .where(
                    WorkReport.time_record_id == time_record_id,
                )
                .execution_options(populate_existing=True)
            )

            if existing_after_rollback is not None:
                if existing_after_rollback.report_type != UNPLANNED_REPORT_TYPE:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            "This time record belongs to a planned report; "
                            "cannot ensure an unplanned report"
                        ),
                    )
                return existing_after_rollback

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report.work_report_id,
            include_deleted=False,
        )

    @staticmethod
    def create_work_report(
        db: Session,
        payload: WorkReportCreate,
    ) -> WorkReport:
        create_data = payload.model_dump()
        purpose_selections = create_data.pop("purpose_selections")

        time_record = WorkReportService._ensure_time_record_exists(
            db=db,
            time_record_id=create_data["time_record_id"],
        )

        created_by = time_record.employee_code

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=created_by,
            detail=CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        WorkReportService._ensure_purposes_exist(
            db=db,
            purpose_selections=purpose_selections,
        )

        WorkReportService._ensure_time_record_unique(
            db=db,
            time_record_id=create_data["time_record_id"],
        )

        # ใช้รหัสสัญญาจากหน่วยงานของ time_record
        # และใช้ work_date เป็นวันที่ในเลขเอกสาร
        # ตัวอย่าง: U1N2608202XFJ03_21092569_01
        contract_code = WorkReportService._get_contract_code_for_time_record(
            db=db,
            time_record=time_record,
        )
        document_date = time_record.work_date

        document_no = WorkReportService._generate_document_no(
            db=db,
            contract_code=contract_code,
            document_date=document_date,
        )

        work_report = WorkReport(
            **create_data,
            report_type=UNPLANNED_REPORT_TYPE,
            document_no=document_no,
            report_status="active",
            created_by=created_by,
            mark_flag=False,
        )

        try:
            db.add(work_report)
            db.flush()

            for selection_data in purpose_selections:
                db.add(
                    WorkReportPurposeSelection(
                        work_report_id=work_report.work_report_id,
                        purpose_id=selection_data["purpose_id"],
                        purpose_detail=selection_data.get(
                            "purpose_detail"
                        ),
                        is_active=True,
                        mark_flag=False,
                        created_by=created_by,
                        updated_by=None,
                    )
                )

            db.commit()

            return WorkReportService._get_existing_work_report(
                db=db,
                work_report_id=work_report.work_report_id,
                include_deleted=False,
            )
        except IntegrityError as exc:
            db.rollback()

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

    @staticmethod
    def ensure_planned_report_for_time_record(
        db: Session,
        time_record_id: int,
    ) -> WorkReport:
        """Create/return the planned header before choosing a guard shift.

        Repeated requests preserve work_report_id, document_no and any
        already assigned guard_shift_id. No unplanned records are written.
        """
        def validate_existing(report: WorkReport) -> WorkReport:
            if report.report_type != PLANNED_REPORT_TYPE:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "This time record belongs to a different report type; "
                        "cannot ensure a planned report"
                    ),
                )
            if (
                WorkReportService._is_deleted_or_inactive(report)
                or report.report_status != "active"
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Current planned report is cancelled or inactive",
                )
            if not report.document_no or not report.document_no.strip():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Current planned report has no document number",
                )
            return report

        existing_stmt = (
            select(WorkReport)
            .options(WorkReportService._active_purpose_selections_option())
            .where(WorkReport.time_record_id == time_record_id)
            .execution_options(populate_existing=True)
        )

        try:
            # Serialize with create_planned_report on the same time record.
            # Exclude legacy check-in/check-out image columns from this query.
            time_record = db.scalar(
                select(TimeRecord)
                .options(load_only(
                    TimeRecord.time_record_id,
                    TimeRecord.employee_code,
                    TimeRecord.work_date,
                    TimeRecord.checkin,
                    TimeRecord.checkin_location_id,
                    TimeRecord.checkout_location_id,
                ))
                .where(TimeRecord.time_record_id == time_record_id)
                .with_for_update()
            )
            if time_record is None:
                WorkReportService._raise_not_found(TIME_RECORD_NOT_FOUND_DETAIL)
            if not time_record.checkin:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Checkpoint has not been checked in",
                )

            existing = db.scalar(existing_stmt)
            if existing is not None:
                return validate_existing(existing)

            WorkReportService._ensure_employee_exists(
                db=db,
                employee_code=time_record.employee_code,
                detail=CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
            )
            contract_code = WorkReportService._get_contract_code_for_time_record(
                db=db,
                time_record=time_record,
            )
            document_no = WorkReportDocumentSequenceService.generate_document_no(
                db=db,
                contract_code=contract_code,
                document_date=time_record.work_date,
                report_type=PLANNED_REPORT_TYPE,
            )
            report = WorkReport(
                time_record_id=time_record_id,
                report_type=PLANNED_REPORT_TYPE,
                document_no=document_no,
                guard_shift_id=None,
                additional_note=None,
                report_status="active",
                is_active=True,
                mark_flag=False,
                created_by=time_record.employee_code,
                updated_by=None,
            )
            db.add(report)
            # Reserve the document number and insert the header atomically.
            db.commit()
            return WorkReportService.get_planned_report_by_time_record_id(
                db=db,
                time_record_id=time_record_id,
            )
        except IntegrityError as exc:
            db.rollback()
            # A concurrent request using another creation path may win the
            # unique time_record_id constraint. Return only its valid header.
            existing = db.scalar(existing_stmt)
            if existing is not None:
                return validate_existing(existing)
            logging.getLogger("uvicorn.error").exception(
                "[PlannedEnsure] Cannot create planned header time_record_id=%s",
                time_record_id,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Cannot create planned report header; "
                    "check reference data and database constraints"
                ),
            ) from exc
        except Exception:
            db.rollback()
            raise

    # ============================================================
    # Create - Planned Work Report
    #
    # work_report is the shared report header table.
    # WorkReportPlanItem records are created afterwards using the
    # generated work_report_id and existing Plan Item Service.
    #
    # Does not create/modify unplanned purpose selections or items.
    # ============================================================

    @staticmethod
    def create_planned_report(
        db: Session,
        payload: WorkReportPlannedCreate,
    ) -> WorkReport:
        try:
            # Lock the time record so concurrent planned creations
            # for the same ID serialize before checking uniqueness.
            time_record = db.scalar(
                select(TimeRecord)
                .where(
                    TimeRecord.time_record_id == payload.time_record_id,
                )
                .with_for_update()
            )

            if time_record is None:
                WorkReportService._raise_not_found(
                    TIME_RECORD_NOT_FOUND_DETAIL
                )

            # work_report.time_record_id is UNIQUE regardless of
            # report_type and mark_flag. Never overwrite a report.
            existing = db.scalar(
                select(WorkReport).where(
                    WorkReport.time_record_id == payload.time_record_id,
                )
            )
            if existing is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"A {existing.report_type} work report already "
                        "exists for this time record"
                    ),
                )

            WorkReportService._ensure_employee_exists(
                db=db,
                employee_code=time_record.employee_code,
                detail=CREATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
            )

            shift = db.scalar(
                select(Shift).where(
                    Shift.shift_id == payload.guard_shift_id,
                )
            )
            if shift is None or WorkReportService._is_deleted_or_inactive(
                shift
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Guard shift not found or inactive",
                )

            contract_code = (
                WorkReportService._get_contract_code_for_time_record(
                    db=db,
                    time_record=time_record,
                )
            )

            # Preserve the existing document number format:
            # {contract_code}_{DDMMBBBB}_{running}
            # Planned/unplanned consume one shared running sequence.
            document_no = (
                WorkReportDocumentSequenceService.generate_document_no(
                    db=db,
                    contract_code=contract_code,
                    document_date=time_record.work_date,
                    report_type=PLANNED_REPORT_TYPE,
                )
            )

            report = WorkReport(
                **payload.model_dump(),
                report_type=PLANNED_REPORT_TYPE,
                document_no=document_no,
                report_status="active",
                is_active=True,
                mark_flag=False,
                created_by=time_record.employee_code,
                updated_by=None,
            )
            db.add(report)

            # The document number reservation and report header
            # are committed in one database transaction.
            db.commit()

            return WorkReportService.get_planned_report_by_time_record_id(
                db=db,
                time_record_id=time_record.time_record_id,
            )

        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Report already exists or has an invalid reference"
                ),
            ) from exc
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def get_planned_report_by_time_record_id(
        db: Session,
        time_record_id: int,
        include_deleted: bool = False,
    ) -> WorkReport:
        stmt = (
            select(WorkReport)
            .options(
                WorkReportService._active_purpose_selections_option()
            )
            .where(
                WorkReport.time_record_id == time_record_id,
                WorkReport.report_type == PLANNED_REPORT_TYPE,
            )
            .execution_options(populate_existing=True)
        )

        if not include_deleted:
            stmt = stmt.where(WorkReport.mark_flag.is_(False))

        report = db.scalar(stmt)
        if report is None:
            WorkReportService._raise_not_found(
                WORK_REPORT_NOT_FOUND_DETAIL
            )
        return report

    @staticmethod
    def get_work_report_by_id(
        db: Session,
        work_report_id: int,
        include_deleted: bool = False,
    ) -> WorkReport:
        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=include_deleted,
        )

    @staticmethod
    def get_work_report_by_time_record_id(
        db: Session,
        time_record_id: int,
        include_deleted: bool = False,
    ) -> WorkReport:
        stmt = (
            select(WorkReport)
            .options(
                WorkReportService._active_purpose_selections_option()
            )
            .where(
                WorkReport.time_record_id == time_record_id,
                WorkReport.report_type == UNPLANNED_REPORT_TYPE,
            )
            .execution_options(populate_existing=True)
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReport.mark_flag.is_(False),
            )

        work_report = db.scalar(stmt)

        if work_report is None:
            WorkReportService._raise_not_found(
                WORK_REPORT_NOT_FOUND_DETAIL
            )

        return work_report

    @staticmethod
    def get_work_reports(
        db: Session,
        skip: int = DBConstants.DEFAULT_PAGE_SKIP,
        limit: int = DBConstants.DEFAULT_PAGE_LIMIT,
        time_record_id: int | None = None,
        purpose_id: int | None = None,
        is_active: bool | None = None,
        include_deleted: bool = False,
    ) -> list[WorkReport]:
        stmt = select(WorkReport).options(
            WorkReportService._active_purpose_selections_option()
        ).where(
            WorkReport.report_type == UNPLANNED_REPORT_TYPE,
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReport.mark_flag.is_(False),
            )

        if time_record_id is not None:
            stmt = stmt.where(
                WorkReport.time_record_id == time_record_id,
            )

        if purpose_id is not None:
            stmt = stmt.where(
                WorkReport.purpose_selections.any(
                    and_(
                        WorkReportPurposeSelection.purpose_id
                        == purpose_id,
                        WorkReportPurposeSelection.mark_flag.is_(False),
                        WorkReportPurposeSelection.is_active.is_(True),
                    )
                )
            )

        if is_active is not None:
            stmt = stmt.where(
                WorkReport.is_active.is_(is_active),
            )

        stmt = (
            stmt.order_by(
                WorkReport.created_at.desc(),
                WorkReport.work_report_id.desc(),
            )
            .offset(skip)
            .limit(limit)
            .execution_options(populate_existing=True)
        )

        return list(db.scalars(stmt).unique().all())

    @staticmethod
    def save_work_report_signature(
        db: Session,
        work_report_id: int,
        signature_base64: str,
        updated_by: str,
    ) -> WorkReport:
        work_report = WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
            for_update=True,
        )

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        time_record = WorkReportService._ensure_time_record_exists(
            db=db,
            time_record_id=work_report.time_record_id,
        )

        previous_signature_path = work_report.signature_path

        try:
            signature_path = ImageStorageService.save_time_record_image(
                image_base64=signature_base64,
                work_date=time_record.work_date,
                employee_code=time_record.employee_code,
                time_record_id=time_record.time_record_id,
                image_type="signature",
                sequence_no=1,
            )
        except ImageStorageError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        work_report.signature_path = signature_path
        work_report.signature_datetime = datetime.now(
            BANGKOK_TIMEZONE
        ).replace(tzinfo=None)
        work_report.updated_by = updated_by

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()

            if signature_path != previous_signature_path:
                try:
                    ImageStorageService.delete_image(signature_path)
                except ImageStorageError:
                    pass

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

        if (
            previous_signature_path
            and previous_signature_path != signature_path
        ):
            try:
                ImageStorageService.delete_image(
                    previous_signature_path
                )
            except ImageStorageError:
                pass

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
        )

    # ============================================================
    # Supplemental inspection: reuse the existing unplanned header.
    # The activity row is the saved marker and supplies supplemental audit data.
    # Store headcount notes in work_report.additional_note, as for planned reports.
    # ============================================================

    @staticmethod
    def _authorize_supplemental_record(
        db: Session,
        time_record_id: int,
        caller_employee_code: str,
    ) -> TimeRecord:
        # caller_employee_code MUST come from authenticated server-side
        # identity, never from a request body or an unverified header.
        record = db.scalar(
            select(TimeRecord)
            .options(load_only(
                TimeRecord.time_record_id,
                TimeRecord.employee_code,
                TimeRecord.checkin,
            ))
            .where(TimeRecord.time_record_id == time_record_id)
        )
        if record is None:
            WorkReportService._raise_not_found(TIME_RECORD_NOT_FOUND_DETAIL)
        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=caller_employee_code,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )
        if record.employee_code != caller_employee_code:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This employee cannot access the requested time record",
            )
        if not record.checkin:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Time record has not been checked in",
            )
        return record

    @staticmethod
    def _validate_supplemental_header(report: WorkReport) -> None:
        if (
            report.report_type != UNPLANNED_REPORT_TYPE
            or WorkReportService._is_deleted_or_inactive(report)
            or report.report_status != "active"
            or not report.document_no
            or not report.document_no.strip()
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Supplemental inspection requires an active unplanned report with a document number",
            )

    @staticmethod
    def get_supplemental_report_by_time_record_id(
        db: Session,
        time_record_id: int,
        *,
        caller_employee_code: str,
    ) -> WorkReport:
        WorkReportService._authorize_supplemental_record(
            db, time_record_id, caller_employee_code,
        )
        report = WorkReportService.get_work_report_by_time_record_id(
            db=db, time_record_id=time_record_id,
        )
        WorkReportService._validate_supplemental_header(report)
        return report

    @staticmethod
    def ensure_supplemental_report_for_time_record(
        db: Session,
        time_record_id: int,
        *,
        caller_employee_code: str,
    ) -> WorkReport:
        # WorkRecordReport already ensures its unplanned header. Do not
        # create another header, reserve a number or mark an inspection
        # as saved merely because the form was opened.
        return WorkReportService.get_supplemental_report_by_time_record_id(
            db=db, time_record_id=time_record_id,
            caller_employee_code=caller_employee_code,
        )

    @staticmethod
    def _supplemental_marker_for_write(
        db: Session,
        report: WorkReport,
        updated_by: str,
        *,
        allow_first_save: bool,
    ) -> WorkReportItem:
        # Caller holds the report row lock. Resolve by code, not a numeric ID.
        item_type = db.scalar(select(WorkReportItemType).where(
            WorkReportItemType.work_item_code == SUPPLEMENTAL_ITEM_CODE,
            WorkReportItemType.is_active.is_(True),
            WorkReportItemType.mark_flag.is_(False),
        ))
        if item_type is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Supplemental inspection activity type is missing or inactive",
            )
        markers = list(db.scalars(
            select(WorkReportItem).where(
                WorkReportItem.work_report_id == report.work_report_id,
                WorkReportItem.work_item_type_id == item_type.work_item_type_id,
                WorkReportItem.mark_flag.is_(False),
            ).with_for_update()
        ).all())
        if len(markers) > 1 or any(not row.is_active for row in markers):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ambiguous or inactive supplemental activity; resolve existing records first",
            )
        if report.guard_shift_id is not None:
            if not markers:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Saved supplemental inspection is missing its activity marker",
                )
            return markers[0]

        if not allow_first_save:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Save the complete supplemental report before editing it",
            )
        existing_plan_item = db.scalar(
            select(WorkReportPlanItem.work_report_plan_item_id).where(
                WorkReportPlanItem.work_report_id == report.work_report_id,
                WorkReportPlanItem.mark_flag.is_(False),
            ).limit(1)
        )
        if existing_plan_item is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Unassigned supplemental report already contains section data",
            )
        # Do not overwrite an old unplanned note whose meaning is unknown.
        # Once the supplemental shift and marker are assigned by a successful
        # save, additional_note is the headcount note for that inspection.
        if report.additional_note and report.additional_note.strip():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Existing unplanned additional note must be reviewed before the first supplemental save",
            )
        if markers:
            # Keep any legacy activity text and images unchanged. The marker
            # no longer owns the headcount note.
            return markers[0]

        last_sequence = db.scalar(
            select(WorkReportItem.sequence_no)
            .where(
                WorkReportItem.work_report_id == report.work_report_id,
                WorkReportItem.mark_flag.is_(False),
            )
            .order_by(WorkReportItem.sequence_no.desc())
            .limit(1)
            .with_for_update()
        ) or 0
        if last_sequence >= DBConstants.UNSIGNED_SMALLINT_MAX:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Too many report activities",
            )
        marker = WorkReportItem(
            work_report_id=report.work_report_id,
            work_item_type_id=item_type.work_item_type_id,
            sequence_no=last_sequence + 1,
            work_item_other=None,
            work_item_detail=None,
            is_active=True,
            mark_flag=False,
            created_by=updated_by,
            updated_by=updated_by,
        )
        db.add(marker)
        return marker

    # ============================================================
    # Save - Planned Work Report draft (sections 1-7)
    # ============================================================

    @staticmethod
    def _reject_unsupported(payload: WorkReportPlannedDraftSave) -> None:
        # Only section-2 sites and their personnel have an image owner.
        if any(
            row.imageDataUrl
            for section_no, rows in payload.sections.items()
            if section_no != "2"
            for row in rows
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Photos outside section 2 have no image owner",
            )
        if any(details.appearance for details in payload.siteDetails.values()):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Standalone appearance rows have no database table yet; "
                    "the report was not saved"
                ),
            )

    @staticmethod
    def _active_row(
        row_id: str,
        section_no: int,
        existing: dict[int, WorkReportPlanItem],
    ) -> WorkReportPlanItem | None:
        if not row_id.isdecimal():
            return None
        row = existing.get(int(row_id))
        if row is None or row.section_no != section_no:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The planned report changed; reload before saving",
            )
        return row

    @staticmethod
    def _set_item(
        db: Session,
        report: WorkReport,
        existing: WorkReportPlanItem | None,
        *,
        section_no: int,
        sequence_no: int,
        section_item: str,
        item_note: str | None,
        updated_by: str,
        total_personnel: int | None = None,
        absent_personnel: int | None = None,
        unit: str | None = None,
    ) -> WorkReportPlanItem:
        item = existing or WorkReportPlanItem(
            work_report_id=report.work_report_id,
            created_by=updated_by,
        )
        item.section_no = section_no
        item.sequence_no = sequence_no
        item.section_item = section_item
        item.item_note = item_note
        item.total_personnel = total_personnel
        item.absent_personnel = absent_personnel
        item.unit = unit
        item.is_active = True
        item.mark_flag = False
        if existing is not None:
            item.updated_by = updated_by
        else:
            db.add(item)
        return item

    @staticmethod
    def _resolve_headcount_position(
        db: Session,
        existing_row: WorkReportPlanItem | None,
        personnel_position_id: int | None,
        position_name: str,
    ) -> tuple[int | None, str]:
        # Keep the saved FK and name for existing linked rows, even if the
        # master has since been renamed or deactivated. Older clients may
        # omit the FK or send null; do not silently unlink a saved position.
        if existing_row is not None and existing_row.personnel_position_id is not None:
            saved_position_id = existing_row.personnel_position_id
            if personnel_position_id is None or personnel_position_id == saved_position_id:
                if position_name.strip() != existing_row.section_item.strip():
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Saved personnel position name changed; reload before saving",
                    )
                return saved_position_id, existing_row.section_item

        # Legacy manual rows remain supported without a master reference.
        if personnel_position_id is None:
            return None, position_name

        position = db.scalar(
            select(WorkReportPersonnelPosition)
            .where(
                WorkReportPersonnelPosition.personnel_position_id == personnel_position_id,
                WorkReportPersonnelPosition.is_active.is_(True),
                WorkReportPersonnelPosition.mark_flag.is_(False),
            )
            .with_for_update()
        )
        if position is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Personnel position not found or inactive",
            )

        # The frontend checks the saved name against the submitted name.
        # Reject a stale selection before committing instead of silently
        # renaming it and causing a post-save reconciliation error.
        if position_name.strip() != position.position_name.strip():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Personnel position name changed; reload before saving",
            )
        return position.personnel_position_id, position.position_name

    @staticmethod
    def _save_headcounts(
        db: Session,
        report: WorkReport,
        payload: WorkReportPlannedDraftSave | WorkReportPlannedDraftPatch,
        existing: dict[int, WorkReportPlanItem],
    ) -> None:
        headcounts = payload.headcounts
        if headcounts is None:
            raise ValueError("headcounts must be supplied when saving section 1")

        # Both PUT and PATCH replace section 1 as a complete snapshot. Check
        # the submitted rows together, not the old rows temporarily marked
        # deleted by the caller to free their active sequence numbers.
        seen_position_ids: set[int] = set()
        seen_names: dict[str, list[tuple[int | None, bool]]] = {}
        resolved_rows = []
        for row in headcounts:
            existing_row = WorkReportService._active_row(row.id, 1, existing)
            position_id, position_name = WorkReportService._resolve_headcount_position(
                db, existing_row, row.personnel_position_id, row.position
            )
            if position_id is not None and position_id in seen_position_ids:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Personnel position already exists in this report section",
                )

            # Preserve unchanged historical rows, including legacy manual
            # duplicates, but prevent new master/legacy name collisions.
            unchanged = (
                existing_row is not None
                and position_id == existing_row.personnel_position_id
                and position_name == existing_row.section_item
            )
            name_key = position_name.strip().casefold()
            previous_names = seen_names.setdefault(name_key, [])
            if any(
                (position_id is not None or previous_id is not None)
                and not (unchanged and previous_unchanged)
                for previous_id, previous_unchanged in previous_names
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Personnel position already exists in this report section",
                )
            previous_names.append((position_id, unchanged))
            if position_id is not None:
                seen_position_ids.add(position_id)
            resolved_rows.append((row, existing_row, position_id, position_name))

        # Existing numeric IDs are retained; temporary IDs create new rows.
        for sequence_no, resolved in enumerate(resolved_rows, start=1):
            row, existing_row, position_id, position_name = resolved
            item = WorkReportService._set_item(
                db, report, existing_row,
                section_no=1,
                sequence_no=sequence_no,
                section_item=position_name,
                item_note=None,
                updated_by=payload.updated_by,
                total_personnel=row.total,
                absent_personnel=row.absent,
                unit=row.unit,
            )
            item.personnel_position_id = position_id

    @staticmethod
    def _save_sections(
        db: Session,
        report: WorkReport,
        payload: WorkReportPlannedDraftSave,
        existing: dict[int, WorkReportPlanItem],
    ) -> dict[str, WorkReportPlanItem]:
        site_items: dict[str, WorkReportPlanItem] = {}
        for section_no in range(2, 8):
            rows: list[PlannedSectionRowSave] = payload.sections[str(section_no)]  # type: ignore[index]
            for sequence_no, row in enumerate(rows, start=1):
                item = WorkReportService._set_item(
                    db, report,
                    WorkReportService._active_row(
                        row.id, section_no, existing
                    ),
                    section_no=section_no,
                    sequence_no=sequence_no,
                    section_item=row.text,
                    item_note=row.detail or None,
                    updated_by=payload.updated_by,
                )
                if section_no == 2:
                    site_items[row.id] = item
        db.flush()
        return site_items

    @staticmethod
    def _save_site_children(
        db: Session,
        payload: WorkReportPlannedDraftSave,
        site_items: dict[str, WorkReportPlanItem],
        old_personnel: dict[int, WorkReportPersonnel],
        old_access: dict[int, WorkReportSiteAccess],
    ) -> dict[tuple[str, str], WorkReportPersonnel]:
        personnel_by_client_id: dict[tuple[str, str], WorkReportPersonnel] = {}
        for client_id, site in site_items.items():
            details = payload.siteDetails.get(client_id)
            if details is not None:
                for sequence_no, row in enumerate(details.staffing, start=1):
                    person = None
                    if row.id.isdecimal():
                        person = old_personnel.get(int(row.id))
                        if (
                            person is None
                            or person.work_report_plan_item_id
                            != site.work_report_plan_item_id
                        ):
                            raise HTTPException(
                                status_code=status.HTTP_409_CONFLICT,
                                detail="Personnel changed; reload before saving",
                            )
                    # Draft schema may still expose the legacy employeeCode
                    # input; it represents guards.guards_id, not employees.
                    submitted_code = getattr(row, "personnelCode", None)
                    if submitted_code is None:
                        submitted_code = getattr(row, "employeeCode", None)
                    personnel_code = WorkReportService._ensure_guard_personnel_code(
                        db, submitted_code
                    )
                    person = person or WorkReportPersonnel(
                        work_report_plan_item_id=site.work_report_plan_item_id,
                        created_by=payload.updated_by,
                    )
                    person.sequence_no = sequence_no
                    person.full_name = row.staffName
                    person.personnel_code = personnel_code
                    person.name_prefix = row.namePrefix or None
                    person.position_name = row.position or None
                    person.appearance_issue = row.appearanceIssue or None
                    person.item_note = row.detail or None
                    person.is_active = True
                    person.mark_flag = False
                    person.updated_by = payload.updated_by
                    db.add(person)
                    personnel_by_client_id[(client_id, row.id)] = person

            permission = payload.siteAccessPermissions.get(client_id)
            if permission is not None:
                access = old_access.get(site.work_report_plan_item_id)
                access = access or WorkReportSiteAccess(
                    work_report_plan_item_id=site.work_report_plan_item_id,
                    created_by=payload.updated_by,
                )
                access.access_permission = permission
                access.is_active = True
                access.mark_flag = False
                access.updated_by = payload.updated_by
                db.add(access)
        db.flush()
        return personnel_by_client_id

    @staticmethod
    def _write_planned_image(
        image_base64: str,
        record: TimeRecord,
        kind: str,
        scope_id: int,
    ) -> str:
        content, extension = ImageStorageService._decode_base64_image(
            image_base64
        )
        if not re.fullmatch(r"[A-Za-z0-9_-]+", record.employee_code):
            raise ImageStorageError("Invalid employee code for image path")
        relative = (
            Path("time_record")
            / f"{record.work_date.year:04d}"
            / f"{record.work_date.month:02d}"
            / record.employee_code
            / str(record.time_record_id)
            / "work_report_plan"
            / kind
            / str(scope_id)
            / f"001_{uuid4().hex}{extension}"
        )
        target = ImageStorageService.UPLOAD_ROOT / relative
        temporary = target.with_name(f"{target.name}.{uuid4().hex}.tmp")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_bytes(content)
            temporary.replace(target)
        except OSError as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise ImageStorageError("Unable to save planned report image") from exc
        return f"{ImageStorageService.PUBLIC_UPLOAD_PREFIX}/{relative.as_posix()}"

    @staticmethod
    def _delete_draft_image_files(paths: set[str]) -> None:
        if not paths:
            return
        try:
            ImageStorageService.delete_images(list(paths))
        except ImageStorageError:
            logging.getLogger(__name__).warning(
                "Could not remove planned report image files", exc_info=True
            )

    @staticmethod
    def _replace_draft_image(
        db: Session,
        record: TimeRecord,
        *,
        image_base64: str,
        image_type: str,
        kind: str,
        scope_id: int,
        personnel_id: int | None,
        updated_by: str,
        new_paths: set[str],
        old_paths: set[str],
    ) -> None:
        stmt = select(TimeRecordImage).where(
            TimeRecordImage.time_record_id == record.time_record_id,
            TimeRecordImage.image_type == image_type,
            TimeRecordImage.image_scope_id == scope_id,
            TimeRecordImage.sequence_no == 1,
        )
        stmt = stmt.where(
            TimeRecordImage.work_report_personnel_id == personnel_id
            if personnel_id is not None
            else TimeRecordImage.work_report_personnel_id.is_(None)
        )
        previous = list(db.scalars(stmt.with_for_update()).all())
        image_path = WorkReportService._write_planned_image(
            image_base64, record, kind, scope_id
        )
        new_paths.add(image_path)
        for image in previous:
            old_paths.add(image.image_path)
            db.delete(image)
        db.flush()
        db.add(TimeRecordImage(
            time_record_id=record.time_record_id,
            work_report_item_id=None,
            work_report_personnel_id=personnel_id,
            assignment_call_id=None,
            image_type=image_type,
            image_scope_id=scope_id,
            sequence_no=1,
            image_path=image_path,
            created_by=updated_by,
        ))

    @staticmethod
    def _save_draft_images(
        db: Session,
        record: TimeRecord,
        payload: WorkReportPlannedDraftSave,
        sites: dict[str, WorkReportPlanItem],
        people: dict[tuple[str, str], WorkReportPersonnel],
        new_paths: set[str],
        old_paths: set[str],
    ) -> None:
        for row in payload.sections["2"]:
            if row.imageDataUrl:
                WorkReportService._replace_draft_image(
                    db, record,
                    image_base64=row.imageDataUrl,
                    image_type="work_report_site",
                    kind="site",
                    scope_id=sites[row.id].work_report_plan_item_id,
                    personnel_id=None,
                    updated_by=payload.updated_by,
                    new_paths=new_paths,
                    old_paths=old_paths,
                )
            details = payload.siteDetails.get(row.id)
            if details is None:
                continue
            for person_row in details.staffing:
                if person_row.imageDataUrl:
                    person = people[(row.id, person_row.id)]
                    WorkReportService._replace_draft_image(
                        db, record,
                        image_base64=person_row.imageDataUrl,
                        image_type="work_report_plan",
                        kind="personnel",
                        scope_id=person.work_report_personnel_id,
                        personnel_id=person.work_report_personnel_id,
                        updated_by=payload.updated_by,
                        new_paths=new_paths,
                        old_paths=old_paths,
                    )

    @staticmethod
    def save_planned_report_draft(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedDraftSave,
    ) -> WorkReport:
        return WorkReportService._save_inspection_report_draft(
            db, time_record_id, payload, report_type=PLANNED_REPORT_TYPE,
        )

    @staticmethod
    def save_supplemental_report_draft(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedDraftSave,
        *,
        caller_employee_code: str,
    ) -> WorkReport:
        WorkReportService._authorize_supplemental_record(
            db, time_record_id, caller_employee_code,
        )
        if payload.updated_by != caller_employee_code:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Report editor does not match the authenticated employee",
            )
        return WorkReportService._save_inspection_report_draft(
            db, time_record_id, payload, report_type=UNPLANNED_REPORT_TYPE,
        )

    @staticmethod
    def _save_inspection_report_draft(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedDraftSave,
        *,
        report_type: str,
    ) -> WorkReport:
        WorkReportService._reject_unsupported(payload)
        if any(
            len(rows) > DBConstants.UNSIGNED_SMALLINT_MAX
            for rows in payload.sections.values()
        ) or len(payload.headcounts) > DBConstants.UNSIGNED_SMALLINT_MAX:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A planned report section has too many rows",
            )
        new_paths: set[str] = set()
        old_paths: set[str] = set()
        committed = False
        try:
            report = db.scalar(
                select(WorkReport).where(
                    WorkReport.time_record_id == time_record_id,
                    WorkReport.report_type == report_type,
                ).with_for_update()
            )
            if report is None or report.mark_flag:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        "Supplemental work report not found"
                        if report_type == UNPLANNED_REPORT_TYPE
                        else "Planned work report not found"
                    ),
                )
            if not report.is_active or report.report_status != "active":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Supplemental work report is inactive or cancelled"
                        if report_type == UNPLANNED_REPORT_TYPE
                        else "Planned work report is inactive or cancelled"
                    ),
                )
            record = db.scalar(select(TimeRecord).where(
                TimeRecord.time_record_id == time_record_id,
            ))
            editor = db.scalar(select(Employees).where(
                Employees.employee_code == payload.updated_by,
            ))
            if (
                record is None
                or editor is None
                or bool(getattr(editor, "mark_flag", False))
                or getattr(editor, "is_active", True) is False
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Time record or editor not found",
                )
            if record.employee_code != payload.updated_by:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="This employee cannot edit the requested time record",
                )
            supplemental = report_type == UNPLANNED_REPORT_TYPE
            marker = None
            if supplemental:
                WorkReportService._validate_supplemental_header(report)
                if not record.checkin:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Time record has not been checked in",
                    )
                marker = WorkReportService._supplemental_marker_for_write(
                    db, report, payload.updated_by,
                    allow_first_save=True,
                )

            guard_shift_id = WorkReportPlannedLookupService._get_guard_shift_id(
                db, payload.guardDutyShift
            )
            if report.guard_shift_id not in (None, guard_shift_id):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The report belongs to a different guard duty shift",
                )

            existing_rows = list(db.scalars(
                select(WorkReportPlanItem)
                .where(
                    WorkReportPlanItem.work_report_id == report.work_report_id,
                    WorkReportPlanItem.mark_flag.is_(False),
                )
                .with_for_update()
            ).all())
            existing = {
                row.work_report_plan_item_id: row for row in existing_rows
            }
            site_ids = [
                row.work_report_plan_item_id
                for row in existing_rows if row.section_no == 2
            ]
            old_personnel_rows = list(db.scalars(
                select(WorkReportPersonnel)
                .where(
                    WorkReportPersonnel.work_report_plan_item_id.in_(site_ids),
                    WorkReportPersonnel.mark_flag.is_(False),
                )
                .with_for_update()
            ).all()) if site_ids else []
            old_access_rows = list(db.scalars(
                select(WorkReportSiteAccess)
                .where(WorkReportSiteAccess.work_report_plan_item_id.in_(site_ids))
                .with_for_update()
            ).all()) if site_ids else []

            for row in existing_rows:
                row.mark_flag = True
                row.is_active = False
                row.updated_by = payload.updated_by
            for row in old_personnel_rows:
                row.mark_flag = True
                row.is_active = False
                row.updated_by = payload.updated_by
            for row in old_access_rows:
                row.mark_flag = True
                row.is_active = False
                row.updated_by = payload.updated_by
            # Free generated active_sequence_no slots before reordering rows.
            db.flush()

            report.guard_shift_id = guard_shift_id
            report.additional_note = payload.headcountNote or None
            if marker is not None:
                marker.updated_by = payload.updated_by
                marker.updated_at = datetime.now(BANGKOK_TIMEZONE).replace(tzinfo=None)
            report.updated_by = payload.updated_by
            WorkReportService._save_headcounts(
                db, report, payload, existing
            )
            sites = WorkReportService._save_sections(
                db, report, payload, existing
            )
            people = WorkReportService._save_site_children(
                db, payload, sites,
                {row.work_report_personnel_id: row for row in old_personnel_rows},
                {row.work_report_plan_item_id: row for row in old_access_rows},
            )
            WorkReportService._save_draft_images(
                db, record, payload, sites, people, new_paths, old_paths
            )
            db.commit()
            committed = True
            WorkReportService._delete_draft_image_files(old_paths)
            db.refresh(report)
            return report
        except ImageStorageError as exc:
            db.rollback()
            if not committed:
                WorkReportService._delete_draft_image_files(new_paths)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except IntegrityError as exc:
            db.rollback()
            if not committed:
                WorkReportService._delete_draft_image_files(new_paths)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Planned report changed or contains an invalid reference",
            ) from exc
        except Exception:
            db.rollback()
            if not committed:
                WorkReportService._delete_draft_image_files(new_paths)
            raise

    @staticmethod
    def patch_planned_report_draft(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedDraftPatch,
    ) -> WorkReport:
        return WorkReportService._patch_inspection_report_draft(
            db, time_record_id, payload, report_type=PLANNED_REPORT_TYPE,
        )

    @staticmethod
    def patch_supplemental_report_draft(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedDraftPatch,
        *,
        caller_employee_code: str,
    ) -> WorkReport:
        WorkReportService._authorize_supplemental_record(
            db, time_record_id, caller_employee_code,
        )
        if payload.updated_by != caller_employee_code:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Report editor does not match the authenticated employee",
            )
        return WorkReportService._patch_inspection_report_draft(
            db, time_record_id, payload, report_type=UNPLANNED_REPORT_TYPE,
        )

    @staticmethod
    def _patch_inspection_report_draft(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedDraftPatch,
        *,
        report_type: str,
    ) -> WorkReport:
        """Replace only supplied section/site snapshots in one transaction.

        Untouched sections, other sites and their personnel retain their IDs.
        A section snapshot may be empty to remove its rows. A siteDetails
        snapshot may have empty staffing to remove its personnel.
        """
        if any(
            len(rows) > DBConstants.UNSIGNED_SMALLINT_MAX
            for rows in payload.sections.values()
        ) or (
            payload.headcounts is not None
            and len(payload.headcounts) > DBConstants.UNSIGNED_SMALLINT_MAX
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A planned report section has too many rows",
            )
        if any(
            row.imageDataUrl
            for section_no, rows in payload.sections.items()
            if section_no != "2"
            for row in rows
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Photos outside section 2 have no image owner",
            )
        if any(details.appearance for details in payload.siteDetails.values()):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Standalone appearance rows have no database table yet",
            )

        new_paths: set[str] = set()
        old_paths: set[str] = set()
        committed = False
        try:
            report = db.scalar(
                select(WorkReport).where(
                    WorkReport.time_record_id == time_record_id,
                    WorkReport.report_type == report_type,
                ).with_for_update()
            )
            if report is None or report.mark_flag:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        "Supplemental work report not found"
                        if report_type == UNPLANNED_REPORT_TYPE
                        else "Planned work report not found"
                    ),
                )
            if not report.is_active or report.report_status != "active":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Supplemental work report is inactive or cancelled"
                        if report_type == UNPLANNED_REPORT_TYPE
                        else "Planned work report is inactive or cancelled"
                    ),
                )
            record = db.scalar(select(TimeRecord).where(
                TimeRecord.time_record_id == time_record_id,
            ))
            editor = db.scalar(select(Employees).where(
                Employees.employee_code == payload.updated_by,
            ))
            if (
                record is None or editor is None
                or bool(getattr(editor, "mark_flag", False))
                or getattr(editor, "is_active", True) is False
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Time record or editor not found",
                )
            if record.employee_code != payload.updated_by:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="This employee cannot edit the requested time record",
                )
            supplemental = report_type == UNPLANNED_REPORT_TYPE
            marker = None
            if supplemental:
                WorkReportService._validate_supplemental_header(report)
                if not record.checkin:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Time record has not been checked in",
                    )
                marker = WorkReportService._supplemental_marker_for_write(
                    db, report, payload.updated_by,
                    allow_first_save=False,
                )

            guard_shift_id = WorkReportPlannedLookupService._get_guard_shift_id(
                db, payload.guardDutyShift
            )
            if report.guard_shift_id not in (None, guard_shift_id):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The report belongs to a different guard duty shift",
                )

            existing_rows = list(db.scalars(
                select(WorkReportPlanItem).where(
                    WorkReportPlanItem.work_report_id == report.work_report_id,
                    WorkReportPlanItem.mark_flag.is_(False),
                ).with_for_update()
            ).all())
            existing = {row.work_report_plan_item_id: row for row in existing_rows}
            touched_sections = {int(number) for number in payload.sections}
            if payload.headcounts is not None:
                touched_sections.add(1)

            # Find the site IDs that a section-2 snapshot removes. These
            # children are removed only for those sites, never for other sites.
            kept_site_ids = {
                int(row.id) for row in payload.sections.get("2", [])
                if row.id.isdecimal()
            } if "2" in payload.sections else set()
            removed_site_ids = {
                row.work_report_plan_item_id
                for row in existing_rows
                if row.section_no == 2 and "2" in payload.sections
                and row.work_report_plan_item_id not in kept_site_ids
            }

            for row in existing_rows:
                if row.section_no in touched_sections:
                    row.mark_flag = True
                    row.is_active = False
                    row.updated_by = payload.updated_by
            # Generated active_sequence_no is unique per section: free the
            # old slots before reordering or inserting rows.
            db.flush()

            report.guard_shift_id = guard_shift_id
            report.updated_by = payload.updated_by
            if payload.headcountNote is not None:
                report.additional_note = payload.headcountNote or None
            if marker is not None:
                marker.updated_by = payload.updated_by
                # Explicitly touch the marker even for section-only changes;
                # the shared report's timestamp also changes on other activities.
                marker.updated_at = datetime.now(BANGKOK_TIMEZONE).replace(tzinfo=None)
            if payload.headcounts is not None:
                WorkReportService._save_headcounts(db, report, payload, existing)

            sites: dict[str, WorkReportPlanItem] = {
                str(row.work_report_plan_item_id): row for row in existing_rows
                if row.section_no == 2 and row.work_report_plan_item_id not in removed_site_ids
            }
            for number, rows in payload.sections.items():
                section_no = int(number)
                for sequence_no, row in enumerate(rows, start=1):
                    item = WorkReportService._set_item(
                        db, report,
                        WorkReportService._active_row(row.id, section_no, existing),
                        section_no=section_no,
                        sequence_no=sequence_no,
                        section_item=row.text,
                        item_note=row.detail or None,
                        updated_by=payload.updated_by,
                    )
                    if section_no == 2:
                        sites[row.id] = item
            db.flush()

            changed_site_ids = set(payload.siteDetails) | set(payload.siteAccessPermissions)
            if changed_site_ids - sites.keys():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Site changed; reload the report before saving",
                )
            site_id_values = {
                sites[key].work_report_plan_item_id for key in changed_site_ids
            } | removed_site_ids
            old_people = list(db.scalars(
                select(WorkReportPersonnel).where(
                    WorkReportPersonnel.work_report_plan_item_id.in_(site_id_values),
                    WorkReportPersonnel.mark_flag.is_(False),
                ).with_for_update()
            ).all()) if site_id_values else []
            old_access = list(db.scalars(
                select(WorkReportSiteAccess).where(
                    WorkReportSiteAccess.work_report_plan_item_id.in_(site_id_values),
                ).with_for_update()
            ).all()) if site_id_values else []
            people_by_id = {row.work_report_personnel_id: row for row in old_people}
            access_by_site = {row.work_report_plan_item_id: row for row in old_access}

            replaced_site_ids = {
                sites[key].work_report_plan_item_id for key in payload.siteDetails
            }
            for person in old_people:
                if person.work_report_plan_item_id in replaced_site_ids | removed_site_ids:
                    person.mark_flag = True
                    person.is_active = False
                    person.updated_by = payload.updated_by
            for access in old_access:
                if access.work_report_plan_item_id in removed_site_ids:
                    access.mark_flag = True
                    access.is_active = False
                    access.updated_by = payload.updated_by
            db.flush()

            kept_people_ids: set[int] = set()
            new_people_images: list[tuple[WorkReportPersonnel, str]] = []
            for client_site_id, details in payload.siteDetails.items():
                site = sites[client_site_id]
                for sequence_no, row in enumerate(details.staffing, start=1):
                    person = None
                    if row.id.isdecimal():
                        person = people_by_id.get(int(row.id))
                        if person is None or person.work_report_plan_item_id != site.work_report_plan_item_id:
                            raise HTTPException(
                                status_code=status.HTTP_409_CONFLICT,
                                detail="Personnel changed; reload before saving",
                            )
                        kept_people_ids.add(person.work_report_personnel_id)
                    # Accept existing Draft schema key until the separate
                    # work_report schema/frontend switch to personnelCode.
                    submitted_code = getattr(row, "personnelCode", None)
                    if submitted_code is None:
                        submitted_code = getattr(row, "employeeCode", None)
                    personnel_code = WorkReportService._ensure_guard_personnel_code(
                        db, submitted_code
                    )
                    person = person or WorkReportPersonnel(
                        work_report_plan_item_id=site.work_report_plan_item_id,
                        created_by=payload.updated_by,
                    )
                    person.sequence_no = sequence_no
                    person.full_name = row.staffName
                    person.personnel_code = personnel_code
                    person.name_prefix = row.namePrefix or None
                    person.position_name = row.position or None
                    person.appearance_issue = row.appearanceIssue or None
                    person.item_note = row.detail or None
                    person.is_active = True
                    person.mark_flag = False
                    person.updated_by = payload.updated_by
                    db.add(person)
                    if row.imageDataUrl:
                        new_people_images.append((person, row.imageDataUrl))

            for client_site_id, permission in payload.siteAccessPermissions.items():
                site_id = sites[client_site_id].work_report_plan_item_id
                access = access_by_site.get(site_id)
                if access is None and permission is None:
                    continue
                access = access or WorkReportSiteAccess(
                    work_report_plan_item_id=site_id,
                    created_by=payload.updated_by,
                )
                access.access_permission = permission
                access.is_active = True
                access.mark_flag = False
                access.updated_by = payload.updated_by
                db.add(access)
            db.flush()

            # Remove images only for deleted sites/personnel. An omitted
            # imageDataUrl preserves the image currently stored for that row.
            removed_people_ids = {
                person.work_report_personnel_id for person in old_people
                if person.work_report_personnel_id not in kept_people_ids
                and person.work_report_plan_item_id in replaced_site_ids | removed_site_ids
            }
            removed_image_owners = removed_site_ids | removed_people_ids
            if removed_image_owners:
                old_images = list(db.scalars(
                    select(TimeRecordImage).where(
                        TimeRecordImage.time_record_id == time_record_id,
                        TimeRecordImage.image_scope_id.in_(removed_image_owners),
                        TimeRecordImage.image_type.in_(
                            ("work_report_site", "work_report_plan")
                        ),
                    ).with_for_update()
                ).all())
                for image in old_images:
                    if (
                        (image.image_type == "work_report_site"
                         and image.image_scope_id in removed_site_ids)
                        or (image.image_type == "work_report_plan"
                            and image.image_scope_id in removed_people_ids)
                    ):
                        old_paths.add(image.image_path)
                        db.delete(image)
            for row in payload.sections.get("2", []):
                if row.imageDataUrl:
                    site = sites[row.id]
                    WorkReportService._replace_draft_image(
                        db, record,
                        image_base64=row.imageDataUrl,
                        image_type="work_report_site", kind="site",
                        scope_id=site.work_report_plan_item_id,
                        personnel_id=None, updated_by=payload.updated_by,
                        new_paths=new_paths, old_paths=old_paths,
                    )
            for person, image_data in new_people_images:
                WorkReportService._replace_draft_image(
                    db, record,
                    image_base64=image_data,
                    image_type="work_report_plan", kind="personnel",
                    scope_id=person.work_report_personnel_id,
                    personnel_id=person.work_report_personnel_id,
                    updated_by=payload.updated_by,
                    new_paths=new_paths, old_paths=old_paths,
                )

            db.commit()
            committed = True
            WorkReportService._delete_draft_image_files(old_paths)
            db.refresh(report)
            return report
        except ImageStorageError as exc:
            db.rollback()
            if not committed:
                WorkReportService._delete_draft_image_files(new_paths)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except IntegrityError as exc:
            db.rollback()
            if not committed:
                WorkReportService._delete_draft_image_files(new_paths)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Planned report changed or contains an invalid reference",
            ) from exc
        except Exception:
            db.rollback()
            if not committed:
                WorkReportService._delete_draft_image_files(new_paths)
            raise

    @staticmethod
    def change_planned_report_guard_shift(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedGuardShiftChange,
    ) -> WorkReport:
        return WorkReportService._change_inspection_report_guard_shift(
            db, time_record_id, payload, report_type=PLANNED_REPORT_TYPE,
        )

    @staticmethod
    def change_supplemental_report_guard_shift(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedGuardShiftChange,
        *,
        caller_employee_code: str,
    ) -> WorkReport:
        WorkReportService._authorize_supplemental_record(
            db, time_record_id, caller_employee_code,
        )
        if payload.updated_by != caller_employee_code:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Report editor does not match the authenticated employee",
            )
        return WorkReportService._change_inspection_report_guard_shift(
            db, time_record_id, payload, report_type=UNPLANNED_REPORT_TYPE,
        )

    @staticmethod
    def _change_inspection_report_guard_shift(
        db: Session,
        time_record_id: int,
        payload: WorkReportPlannedGuardShiftChange,
        *,
        report_type: str,
    ) -> WorkReport:
        """Correct the shift of one planned report; preserve its data and ID."""
        try:
            report = db.scalar(
                select(WorkReport).where(
                    WorkReport.time_record_id == time_record_id,
                    WorkReport.report_type == report_type,
                ).with_for_update()
            )
            if report is None or report.mark_flag:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        "Supplemental work report not found"
                        if report_type == UNPLANNED_REPORT_TYPE
                        else "Planned work report not found"
                    ),
                )
            if not report.is_active or report.report_status != "active":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Supplemental work report is inactive or cancelled"
                        if report_type == UNPLANNED_REPORT_TYPE
                        else "Planned work report is inactive or cancelled"
                    ),
                )
            record = db.scalar(select(TimeRecord).where(
                TimeRecord.time_record_id == time_record_id,
            ))
            editor = db.scalar(select(Employees).where(
                Employees.employee_code == payload.updated_by,
            ))
            if (
                record is None or editor is None
                or bool(getattr(editor, "mark_flag", False))
                or getattr(editor, "is_active", True) is False
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Time record or editor not found",
                )
            if record.employee_code != payload.updated_by:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="This employee cannot edit the requested time record",
                )

            supplemental = report_type == UNPLANNED_REPORT_TYPE
            marker = None
            if supplemental:
                WorkReportService._validate_supplemental_header(report)
                if not record.checkin:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Time record has not been checked in",
                    )
                marker = WorkReportService._supplemental_marker_for_write(
                    db, report, payload.updated_by,
                    allow_first_save=False,
                )

            expected_id = WorkReportPlannedLookupService._get_guard_shift_id(
                db, payload.expected_guard_duty_shift
            )
            new_id = WorkReportPlannedLookupService._get_guard_shift_id(
                db, payload.guard_duty_shift
            )
            get_report = (
                WorkReportService.get_work_report_by_time_record_id
                if supplemental
                else WorkReportService.get_planned_report_by_time_record_id
            )
            if report.guard_shift_id == new_id:
                # Repeating a successful correction must not create another
                # report or update its child rows.
                return get_report(
                    db=db, time_record_id=time_record_id
                )
            if report.guard_shift_id != expected_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Guard duty shift changed; reload the report before correcting it",
                )

            report.guard_shift_id = new_id
            report.updated_by = payload.updated_by
            if marker is not None:
                marker.updated_by = payload.updated_by
                marker.updated_at = datetime.now(BANGKOK_TIMEZONE).replace(tzinfo=None)
            db.commit()
            return get_report(
                db=db, time_record_id=time_record_id
            )
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Guard duty shift could not be changed",
            ) from exc
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def update_work_report(
        db: Session,
        work_report_id: int,
        payload: WorkReportUpdate,
    ) -> WorkReport:
        work_report = WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
            for_update=True,
        )

        update_data = payload.model_dump(exclude_unset=True)
        # Once a supplemental inspection has been saved, only its draft
        # endpoints may change the headcount note. Ordinary unplanned updates
        # that omit the field (or resubmit the same value) remain supported.
        if work_report.guard_shift_id is not None and "additional_note" in update_data:
            if update_data["additional_note"] != work_report.additional_note:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Edit the headcount note through the supplemental inspection form",
                )
            update_data.pop("additional_note")
        purpose_selections = update_data.pop(
            "purpose_selections",
            None,
        )
        updated_by = update_data["updated_by"]

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        if purpose_selections is not None:
            WorkReportService._sync_purpose_selections(
                db=db,
                work_report=work_report,
                purpose_selections=purpose_selections,
                updated_by=updated_by,
            )

        for field, value in update_data.items():
            setattr(work_report, field, value)

        # บันทึกแก้ไขรายงานที่ยกเลิกโดยใช้ ID และเลขเอกสารเดิม
        if work_report.report_status == "cancelled":
            work_report.report_status = "active"
            work_report.is_active = True

        try:
            db.commit()
        except IntegrityError as exc:
            WorkReportService._rollback_integrity_error(
                db=db,
                exc=exc,
            )

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
        )

    @staticmethod
    def cancel_work_report(
        db: Session,
        work_report_id: int,
        updated_by: str,
    ) -> WorkReport:
        """

        ยกเลิกบันทึกรายงานโดยเก็บข้อมูลเดิมทั้งหมดไว้
        - work_report.is_active = False

        - work_report.mark_flag = False

        - work_report.report_status = "cancelled"

        - ไม่แก้ไข work_report_item

        - ไม่แก้ไข work_report_detail

        - ไม่แก้ไข work_report_purpose_selection

        - ไม่ล้างข้อมูลรายละเอียดหรือข้อมูลลายเซ็น

        """
        work_report = WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
            for_update=True,
        )

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        work_report.is_active = False
        work_report.mark_flag = False
        work_report.report_status = "cancelled"
        work_report.updated_by = updated_by

        try:
            db.commit()
        except IntegrityError as exc:
            WorkReportService._rollback_integrity_error(
                db=db,
                exc=exc,
            )

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
        )

    @staticmethod
    def deactivate_work_report(
        db: Session,
        work_report_id: int,
        updated_by: str,
    ) -> WorkReport:
        work_report = WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
            for_update=True,
        )

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        work_report.is_active = False
        work_report.mark_flag = False
        work_report.report_status = "cancelled"
        work_report.updated_by = updated_by

        try:
            db.commit()
        except IntegrityError as exc:
            WorkReportService._rollback_integrity_error(
                db=db,
                exc=exc,
            )

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
        )

    @staticmethod
    def activate_work_report(
        db: Session,
        work_report_id: int,
        updated_by: str,
    ) -> WorkReport:
        work_report = WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
            for_update=True,
        )

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        work_report.is_active = True
        work_report.mark_flag = False
        work_report.report_status = "active"
        work_report.updated_by = updated_by

        try:
            db.commit()
        except IntegrityError as exc:
            WorkReportService._rollback_integrity_error(
                db=db,
                exc=exc,
            )

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
        )

    @staticmethod
    def delete_work_report(
        db: Session,
        work_report_id: int,
        updated_by: str,
    ) -> WorkReport:
        """
        ล้างข้อมูลบันทึกรายงานของรายการนี้ โดยไม่ลบ time_record

        - time_record เป็นหลักฐาน Check-in / Check-out จึงต้องเก็บไว้
        - work_report.time_record_id เป็น UNIQUE จึงคง WorkReport แถวเดิม
        - ล้าง additional_note
        - ล้างข้อมูลผู้ว่าจ้าง/ตัวแทนและ path ลายเซ็น
        - soft delete work_report_item ที่ยังใช้งานอยู่
        - soft delete work_report_detail ที่ยังใช้งานอยู่
        - soft delete work_report_purpose_selection ที่ยังใช้งานอยู่
        """
        work_report = WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
            for_update=True,
        )

        WorkReportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
            detail=UPDATED_BY_EMPLOYEE_NOT_FOUND_DETAIL,
        )

        item_stmt = (
            select(WorkReportItem)
            .where(
                WorkReportItem.work_report_id == work_report_id,
                WorkReportItem.mark_flag.is_(False),
            )
            .with_for_update()
        )
        work_report_items = list(db.scalars(item_stmt).all())

        detail_stmt = (
            select(WorkReportDetail)
            .where(
                WorkReportDetail.work_report_id == work_report_id,
                WorkReportDetail.mark_flag.is_(False),
            )
            .with_for_update()
        )
        work_report_details = list(db.scalars(detail_stmt).all())

        purpose_stmt = (
            select(WorkReportPurposeSelection)
            .where(
                WorkReportPurposeSelection.work_report_id
                == work_report_id,
                WorkReportPurposeSelection.mark_flag.is_(False),
            )
            .with_for_update()
        )
        purpose_selections = list(db.scalars(purpose_stmt).all())

        # A structured supplemental report shares this unplanned header.
        # Clear only its own section rows and children on whole-report reset.
        # Preserve soft-deleted rows and their image evidence for audit.
        if work_report.guard_shift_id is not None:
            plan_items = list(db.scalars(
                select(WorkReportPlanItem).where(
                    WorkReportPlanItem.work_report_id == work_report_id,
                    WorkReportPlanItem.mark_flag.is_(False),
                ).with_for_update()
            ).all())
            site_ids = [
                item.work_report_plan_item_id
                for item in plan_items if item.section_no == 2
            ]
            for model in (WorkReportPersonnel, WorkReportSiteAccess):
                if not site_ids:
                    continue
                children = db.scalars(select(model).where(
                    model.work_report_plan_item_id.in_(site_ids),
                    model.mark_flag.is_(False),
                ).with_for_update()).all()
                for child in children:
                    child.mark_flag = True
                    child.is_active = False
                    child.updated_by = updated_by
            for item in plan_items:
                item.mark_flag = True
                item.is_active = False
                item.updated_by = updated_by
            work_report.guard_shift_id = None

        for item in work_report_items:
            item.mark_flag = True
            item.is_active = False
            item.updated_by = updated_by

        for detail in work_report_details:
            detail.mark_flag = True
            detail.is_active = False
            detail.updated_by = updated_by

        for selection in purpose_selections:
            selection.mark_flag = True
            selection.is_active = False
            selection.updated_by = updated_by

        work_report.additional_note = None
        work_report.client_name_prefix = None
        work_report.client_first_name = None
        work_report.client_last_name = None
        work_report.client_position = None
        work_report.signature_path = None
        work_report.signature_datetime = None
        work_report.mark_flag = False
        work_report.is_active = True
        work_report.report_status = "active"
        work_report.updated_by = updated_by

        try:
            db.commit()
        except IntegrityError as exc:
            WorkReportService._rollback_integrity_error(
                db=db,
                exc=exc,
            )

        return WorkReportService._get_existing_work_report(
            db=db,
            work_report_id=work_report_id,
            include_deleted=False,
        )
