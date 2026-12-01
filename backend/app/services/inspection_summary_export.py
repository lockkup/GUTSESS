# backend/app/services/inspection_summary_export.py
# แยก Export Job ของแต่ละ Environment ด้วย queue_key
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import HTTPException, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from sqlalchemy import exists, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.error_messages import (
    DATABASE_ERROR_DETAIL,
    EMPLOYEE_NOT_FOUND_DETAIL,
    REPORT_EXPORT_JOB_FILE_EXPIRED_DETAIL,
    REPORT_EXPORT_JOB_FILE_NOT_FOUND_DETAIL,
    REPORT_EXPORT_JOB_NOT_CANCELLABLE_DETAIL,
    REPORT_EXPORT_JOB_NOT_DELETABLE_DETAIL,
    REPORT_EXPORT_JOB_NOT_FOUND_DETAIL,
    REPORT_EXPORT_JOB_NOT_READY_DETAIL,
    REPORT_EXPORT_JOB_NOT_RETRYABLE_DETAIL,
)
from app.models.employees import Employees
from app.models.report_export_job import ReportExportJob
from app.schemas.inspection_summary_export import (
    InspectionSummaryExportCreate,
    InspectionSummaryExportResponse,
    ReportExportJobStatus,
)


class InspectionSummaryExportService:
    """
    จัดการ Job ของการ Export รายงาน MO-AO-F008

    Service นี้ทำเฉพาะ:
    - สร้าง Job queued
    - อ่านสถานะ / history
    - cancel / retry / soft delete
    - ตรวจไฟล์และคืน FileResponse สำหรับ download

    ใช้รูปแบบ Legacy Export API ตาม PatrolReport
    requested_by / updated_by เป็นข้อมูลผู้ทำรายการ ไม่ใช่หลักฐานยืนยันตัวตน
    ต้องมีการควบคุมสิทธิ์ที่ชั้นภายนอกก่อนเปิดใช้งานจริง

    Service นี้ไม่สร้าง PDF เอง
    PDF Worker แยกต่างหากจะดึง Job ที่ job_status='queued'
    แล้วเรียก InspectionSummaryPdfService ในภายหลัง
    """

    REPORT_TYPE_INSPECTION_SUMMARY = "inspection_summary"

    STATUS_QUEUED = "queued"
    STATUS_PROCESSING = "processing"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"

    CANCELLABLE_STATUSES = {
        STATUS_QUEUED,
        STATUS_PROCESSING,
    }

    RETRYABLE_STATUSES = {
        STATUS_FAILED,
        STATUS_EXPIRED,
    }

    DELETABLE_STATUSES = {
        STATUS_COMPLETED,
        STATUS_FAILED,
        STATUS_CANCELLED,
        STATUS_EXPIRED,
    }

    # ใช้ REPORT_EXPORT_ROOT และ REPORT_EXPORT_QUEUE_KEY เดิมของ Worker

    @staticmethod
    def queue_inspection_summary_export(
        *,
        db: Session,
        payload: InspectionSummaryExportCreate,
    ) -> InspectionSummaryExportResponse:
        InspectionSummaryExportService._ensure_employee_exists(
            db=db,
            employee_code=payload.requested_by,
        )

        export_job = ReportExportJob(
            report_type=InspectionSummaryExportService.REPORT_TYPE_INSPECTION_SUMMARY,
            queue_key=(
                InspectionSummaryExportService.get_report_export_queue_key()
            ),
            filters_json=payload.filters.model_dump(mode="json"),
            include_images=False,
            job_status=InspectionSummaryExportService.STATUS_QUEUED,
            progress_current=0,
            progress_total=0,
            requested_by=payload.requested_by,
            mark_flag=False,
        )

        try:
            db.add(export_job)
            db.commit()
            db.refresh(export_job)
        except SQLAlchemyError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=DATABASE_ERROR_DETAIL,
            ) from exc

        return InspectionSummaryExportResponse.model_validate(export_job)

    @staticmethod
    def get_inspection_summary_exports(
        *,
        db: Session,
        skip: int,
        limit: int,
        requested_by: str | None,
        job_status: ReportExportJobStatus | None,
        include_deleted: bool,
    ) -> list[InspectionSummaryExportResponse]:
        statement = select(ReportExportJob).where(
            ReportExportJob.queue_key
            == InspectionSummaryExportService.get_report_export_queue_key(),
            ReportExportJob.report_type == InspectionSummaryExportService.REPORT_TYPE_INSPECTION_SUMMARY,
        )

        if not include_deleted:
            statement = statement.where(
                ReportExportJob.mark_flag.is_(False),
            )

        if requested_by is not None:
            statement = statement.where(
                ReportExportJob.requested_by == requested_by,
            )

        if job_status:
            statement = statement.where(
                ReportExportJob.job_status == job_status,
            )

        statement = (
            statement.order_by(
                ReportExportJob.created_at.desc(),
                ReportExportJob.report_export_job_id.desc(),
            )
            .offset(skip)
            .limit(limit)
        )

        export_jobs = list(db.scalars(statement))

        return [
            InspectionSummaryExportResponse.model_validate(export_job)
            for export_job in export_jobs
        ]

    @staticmethod
    def get_inspection_summary_export(
        *,
        db: Session,
        export_job_id: int,
        include_deleted: bool,
    ) -> InspectionSummaryExportResponse:
        export_job = InspectionSummaryExportService._get_export_job_or_404(
            db=db,
            export_job_id=export_job_id,
            include_deleted=include_deleted,
        )

        return InspectionSummaryExportResponse.model_validate(export_job)

    @staticmethod
    def download_inspection_summary_export(
        *,
        db: Session,
        export_job_id: int,
    ) -> FileResponse:
        export_job = InspectionSummaryExportService._get_export_job_or_404(
            db=db,
            export_job_id=export_job_id,
            include_deleted=False,
        )

        if export_job.job_status != InspectionSummaryExportService.STATUS_COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=REPORT_EXPORT_JOB_NOT_READY_DETAIL,
            )

        if (
            export_job.expires_at is not None
            and export_job.expires_at <= datetime.now()
        ):
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail=REPORT_EXPORT_JOB_FILE_EXPIRED_DETAIL,
            )

        if not export_job.file_relative_path or not export_job.download_filename:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=REPORT_EXPORT_JOB_FILE_NOT_FOUND_DETAIL,
            )

        file_path = InspectionSummaryExportService._resolve_export_file_path(
            export_job.file_relative_path,
        )

        if file_path.suffix.lower() != ".pdf" or not file_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=REPORT_EXPORT_JOB_FILE_NOT_FOUND_DETAIL,
            )

        return FileResponse(
            path=file_path,
            media_type="application/pdf",
            filename=export_job.download_filename,
            background=BackgroundTask(
                InspectionSummaryExportService._delete_export_file,
                file_path,
            ),
        )

    @staticmethod
    def cancel_inspection_summary_export(
        *,
        db: Session,
        export_job_id: int,
        updated_by: str,
    ) -> InspectionSummaryExportResponse:
        InspectionSummaryExportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
        )

        export_job = InspectionSummaryExportService._get_export_job_or_404(
            db=db,
            export_job_id=export_job_id,
            include_deleted=False,
            for_update=True,
        )

        if export_job.job_status not in InspectionSummaryExportService.CANCELLABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=REPORT_EXPORT_JOB_NOT_CANCELLABLE_DETAIL,
            )

        export_job.job_status = InspectionSummaryExportService.STATUS_CANCELLED
        export_job.updated_by = updated_by
        export_job.completed_at = datetime.now()
        export_job.error_message = None

        InspectionSummaryExportService._commit_and_refresh(
            db=db,
            export_job=export_job,
        )

        return InspectionSummaryExportResponse.model_validate(export_job)

    @staticmethod
    def retry_inspection_summary_export(
        *,
        db: Session,
        export_job_id: int,
        updated_by: str,
    ) -> InspectionSummaryExportResponse:
        InspectionSummaryExportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
        )

        export_job = InspectionSummaryExportService._get_export_job_or_404(
            db=db,
            export_job_id=export_job_id,
            include_deleted=False,
            for_update=True,
        )

        if export_job.job_status not in InspectionSummaryExportService.RETRYABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=REPORT_EXPORT_JOB_NOT_RETRYABLE_DETAIL,
            )

        export_job.job_status = InspectionSummaryExportService.STATUS_QUEUED
        export_job.progress_current = 0
        export_job.progress_total = 0
        export_job.file_relative_path = None
        export_job.download_filename = None
        export_job.file_size_bytes = None
        export_job.error_message = None
        export_job.started_at = None
        export_job.completed_at = None
        export_job.expires_at = None
        export_job.updated_by = updated_by

        InspectionSummaryExportService._commit_and_refresh(
            db=db,
            export_job=export_job,
        )

        return InspectionSummaryExportResponse.model_validate(export_job)

    @staticmethod
    def delete_inspection_summary_export(
        *,
        db: Session,
        export_job_id: int,
        updated_by: str,
    ) -> None:
        InspectionSummaryExportService._ensure_employee_exists(
            db=db,
            employee_code=updated_by,
        )

        export_job = InspectionSummaryExportService._get_export_job_or_404(
            db=db,
            export_job_id=export_job_id,
            include_deleted=False,
            for_update=True,
        )

        if export_job.job_status not in InspectionSummaryExportService.DELETABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=REPORT_EXPORT_JOB_NOT_DELETABLE_DETAIL,
            )

        export_job.mark_flag = True
        export_job.updated_by = updated_by

        InspectionSummaryExportService._commit_and_refresh(
            db=db,
            export_job=export_job,
        )

    @staticmethod
    def _get_export_job_or_404(
        *,
        db: Session,
        export_job_id: int,
        include_deleted: bool,
        for_update: bool = False,
    ) -> ReportExportJob:
        statement = select(ReportExportJob).where(
            ReportExportJob.report_export_job_id == export_job_id,
            ReportExportJob.queue_key
            == InspectionSummaryExportService.get_report_export_queue_key(),
            ReportExportJob.report_type == InspectionSummaryExportService.REPORT_TYPE_INSPECTION_SUMMARY,
        )

        if not include_deleted:
            statement = statement.where(
                ReportExportJob.mark_flag.is_(False),
            )

        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)

        export_job = db.scalar(statement)

        if export_job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=REPORT_EXPORT_JOB_NOT_FOUND_DETAIL,
            )

        return export_job

    @staticmethod
    def _ensure_employee_exists(
        *,
        db: Session,
        employee_code: str,
    ) -> None:
        employee_exists = db.scalar(
            select(
                exists().where(
                    Employees.employee_code == employee_code,
                    Employees.is_active.is_(True),
                ),
            ),
        )

        if not employee_exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=EMPLOYEE_NOT_FOUND_DETAIL,
            )

    @staticmethod
    def _commit_and_refresh(
        *,
        db: Session,
        export_job: ReportExportJob,
    ) -> None:
        try:
            db.commit()
            db.refresh(export_job)
        except SQLAlchemyError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=DATABASE_ERROR_DETAIL,
            ) from exc

    @staticmethod
    def _delete_export_file(file_path: Path) -> None:
        """
        ลบไฟล์ PDF หลัง FileResponse ส่ง response เสร็จแล้ว

        PDF ของ Inspection Summary เป็น temporary export file
        ไม่เก็บถาวรบนเครื่อง Server
        """
        file_path.unlink(missing_ok=True)

    @staticmethod
    def _resolve_export_file_path(
        file_relative_path: str,
    ) -> Path:
        export_root = InspectionSummaryExportService._get_export_root().resolve()
        summary_root = export_root / "inspection_summaries"
        candidate_path = (
            export_root / file_relative_path.lstrip("/\\")
        ).resolve()

        try:
            candidate_path.relative_to(summary_root)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=REPORT_EXPORT_JOB_FILE_NOT_FOUND_DETAIL,
            ) from exc

        return candidate_path

    @staticmethod
    def _get_export_root() -> Path:
        configured_path = settings.REPORT_EXPORT_ROOT.strip()

        if configured_path:
            return Path(configured_path).expanduser().resolve()

        # backend/app/services/inspection_summary_export.py
        # parents[2] = backend
        return Path(__file__).resolve().parents[2] / "exports"

    @staticmethod
    def get_report_export_queue_key() -> str:
        configured_queue_key = settings.REPORT_EXPORT_QUEUE_KEY.strip()

        if not configured_queue_key:
            raise RuntimeError(
                "REPORT_EXPORT_QUEUE_KEY is not configured"
            )

        return configured_queue_key