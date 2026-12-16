# backend/app/schemas/inspection_summary_export.py

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.core.constants import DBConstants
from app.schemas.patrol_report_export import ReportExportJobStatus


InspectionSummaryExportType = Literal[
    "inspection_summary",
]


class InspectionSummaryExportFilter(BaseModel):
    """
    Filter ณ เวลาที่ผู้ใช้กดสร้าง PDF รายงาน MO-AO-F008

    Worker ใช้ filters_json เรียก InspectionSummaryService.get_monthly_report()
    และดึงข้อมูลให้ครบทุกหน้าตามตัวกรองเดิม
    ไม่รับ rows, events หรือ pagination จาก Frontend
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    month: int = Field(..., ge=1, le=12)

    # ใช้ปี ค.ศ. เช่น 2026 (Frontend แปลงจาก พ.ศ. ก่อนส่ง)
    year: int = Field(..., ge=2020, le=2100)

    # ประเภทรายงานตาม Checkbox ณ เวลาสร้าง PDF
    # รองรับ Export Job เดิมที่ยังไม่มีทั้งสอง Field ใน filters_json
    include_planned: bool = True
    include_other: bool = False

    # ต้องเลือกภาคและเขตก่อนสร้างรายงาน เช่นเดียวกับหน้าเว็บไซต์
    department_id: int = Field(..., gt=0)
    division_id: int = Field(..., gt=0)

    # None = ทุกเส้นทาง / ทุกหน่วยงานภายใต้ตัวกรองที่เลือก
    route_id: int | None = Field(default=None, gt=0)
    contract_code: str | None = Field(
        default=None,
        min_length=1,
        max_length=DBConstants.CONTRACT_CODE_LENGTH,
    )


class InspectionSummaryExportCreate(BaseModel):
    """
    Request สำหรับ POST /inspection-summary/exports

    Backend กำหนด report_type เป็น inspection_summary เอง
    รายงานนี้เป็นตารางสถิติ ไม่รวมรูปภาพการเข้าตรวจ
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    filters: InspectionSummaryExportFilter

    include_images: Literal[False] = Field(default=False)

    # Backend ต้องตรวจสอบให้ตรงกับผู้ใช้งานที่ยืนยันตัวตนแล้ว
    requested_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class InspectionSummaryExportAction(BaseModel):
    """
    Request สำหรับ cancel / retry / delete
    Backend ต้องตรวจสอบตัวตนและสิทธิ์ในการจัดการ Job
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class InspectionSummaryExportResponse(BaseModel):
    """
    Response สำหรับสร้าง Job, Poll สถานะ, History, Cancel และ Retry
    ใช้ข้อมูลจาก Model report_export_job เดิม
    """

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    report_export_job_id: int
    report_type: InspectionSummaryExportType

    filters_json: dict[str, Any]

    include_images: bool
    job_status: ReportExportJobStatus

    progress_current: int = Field(ge=0)
    progress_total: int = Field(ge=0)

    file_relative_path: str | None = None
    download_filename: str | None = None
    file_size_bytes: int | None = Field(default=None, ge=0)

    error_message: str | None = None

    started_at: datetime | None = None
    completed_at: datetime | None = None
    expires_at: datetime | None = None

    requested_by: str
    updated_by: str | None = None

    mark_flag: bool

    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def progress_percent(self) -> int:
        if self.job_status == "completed":
            return 100

        if self.progress_total <= 0:
            return 0

        return min(
            100,
            max(
                0,
                int((self.progress_current / self.progress_total) * 100),
            ),
        )

    @computed_field
    @property
    def download_ready(self) -> bool:
        # บอกความพร้อมจากข้อมูล Job เท่านั้น
        # Download Service ต้องตรวจสอบสิทธิ์ อายุไฟล์ และไฟล์จริงอีกครั้ง
        return (
            self.job_status == "completed"
            and bool(self.file_relative_path)
            and bool(self.download_filename)
        )
