# backend/app/schemas/inspection_summary.py

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import DBConstants


# ============================================================
# Inspection Summary (MO-AO-F008) - Filter Options
# ============================================================


class InspectionSummaryFilterOption(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    id: int = Field(..., gt=0)
    name: str = Field(..., min_length=1)
    department_id: int | None = Field(default=None, gt=0)
    division_id: int | None = Field(default=None, gt=0)


class InspectionSummaryUnitOption(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    id: int = Field(..., gt=0)  # site_location.location_id
    contract_code: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.CONTRACT_CODE_LENGTH,
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.LOCATION_NAME_LENGTH,
    )
    department_id: int = Field(..., gt=0)
    division_id: int = Field(..., gt=0)
    route_id: int = Field(..., gt=0)


class InspectionSummaryFilterOptionsResponse(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    departments: list[InspectionSummaryFilterOption] = Field(default_factory=list)
    divisions: list[InspectionSummaryFilterOption] = Field(default_factory=list)
    routes: list[InspectionSummaryFilterOption] = Field(default_factory=list)
    units: list[InspectionSummaryUnitOption] = Field(default_factory=list)


# ============================================================
# ประวัติ Rule Set ที่มีผลภายในเดือน (อาจเปลี่ยนกลางเดือน)
# ============================================================


class InspectionSummaryRulePeriod(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rule_set_id: int = Field(..., gt=0)
    inspection_mode: str = Field(..., min_length=1, max_length=32)
    effective_from: date
    effective_to: date | None = None
    version_no: int = Field(default=0, ge=0)


# ============================================================
# Inspection Summary - รายการตรวจและสถิติรายวัน
# ============================================================


class InspectionSummaryEvent(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    assignment_id: int = Field(..., gt=0)
    planned_date: date
    actual_date: date | None = None

    # กะตามแผน และกะที่ใช้ตรวจจริง (อาจแตกต่างกัน)
    shift_id: int = Field(..., gt=0)
    actual_shift_id: int | None = Field(default=None, gt=0)

    # ระบุ Rule ที่ Assignment นี้ถูกสร้างขึ้นจริง (ไม่ใช่ Rule ล่าสุด)
    schedule_rule_set_id: int | None = Field(default=None, gt=0)
    schedule_rule_run_id: int | None = Field(default=None, gt=0)
    inspection_mode: str | None = Field(default=None, max_length=32)
    rule_run_start_date: date | None = None
    rule_run_end_date: date | None = None

    status: str = Field(
        ...,
        max_length=DBConstants.CHECKPOINT_ASSIGNMENT_STATUS_LENGTH,
    )
    started_at: datetime | None = None
    completed_at: datetime | None = None

    # หลักฐาน Check-in / Check-out และรายงานตามแผน
    time_record_id: int | None = Field(default=None, gt=0)
    work_report_id: int | None = Field(default=None, gt=0)
    document_no: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_DOCUMENT_NO_LENGTH,
    )
    has_checkin_checkout: bool = False
    has_planned_report: bool = False
    counted_as_completed: bool = False

    # ผลการโทรล่าสุด และสถานะตรวจสำเร็จผ่านการโทร
    call_status: int | None = None
    call_datetime: datetime | None = None
    completed_by_call: bool = False


class InspectionSummaryDay(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    day: int = Field(..., ge=1, le=31)
    planned_day: int = Field(default=0, ge=0)
    planned_night: int = Field(default=0, ge=0)
    completed_day: int = Field(default=0, ge=0)
    completed_night: int = Field(default=0, ge=0)

    # งานอื่น ๆ (ติดตาม / มอบหมาย) จาก vw_checkin_unplanned
    # นับ employee_code ไม่ซ้ำต่อหน่วยงาน / workday / ผลัด
    # completed = มีรายการที่ Check-in และ Check-out ครบอย่างน้อยหนึ่งรายการ
    # checkin = มี Check-in แต่ยังไม่มีรายการที่ตรวจครบในกลุ่มเดียวกัน
    # พนักงานคนเดียวต้องอยู่เพียงกลุ่มเดียว โดย completed มีลำดับก่อน
    # จำนวนผู้ตรวจ = completed + checkin; R = max(จำนวนผู้ตรวจ - 1, 0)
    # แยกจากยอดตามแผนเดิมทั้งหมด
    other_day_completed: int = Field(default=0, ge=0)
    other_night_completed: int = Field(default=0, ge=0)
    other_day_checkin: int = Field(default=0, ge=0)
    other_night_checkin: int = Field(default=0, ge=0)


# ============================================================
# Inspection Summary - ข้อมูลหน่วยงานในรายงาน
# ============================================================


class InspectionSummaryRow(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    route_site_location_id: int = Field(..., gt=0)
    location_id: int = Field(..., gt=0)
    contract_code: str | None = Field(
        default=None,
        max_length=DBConstants.CONTRACT_CODE_LENGTH,
    )
    location_name: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.LOCATION_NAME_LENGTH,
    )

    department_id: int = Field(..., gt=0)
    division_id: int = Field(..., gt=0)
    route_id: int = Field(..., gt=0)

    supervisor: str | None = Field(
        default=None,
        max_length=DBConstants.SITE_LOCATION_SUPERVISOR_LENGTH,
    )
    telephone: str | None = Field(
        default=None,
        max_length=DBConstants.SITE_LOCATION_TELEPHONE_LENGTH,
    )
    liability_amount: str | None = Field(
        default=None,
        max_length=DBConstants.SITE_LOCATION_LIABILITY_AMOUNT_LENGTH,
    )
    location_detail: str | None = Field(
        default=None,
        max_length=DBConstants.LOCATION_DETAIL_LENGTH,
    )

    effective_from: date
    inspection_mode: str | None = Field(default=None, max_length=32)
    frequency: str
    frequency_source: str
    rule_periods: list[InspectionSummaryRulePeriod] = Field(default_factory=list)

    # กำหนดให้ตรวจด้วยการโทรตาม Rule Set ที่มีผลในเดือนรายงาน
    requires_call: bool = False

    # มีบันทึกการโทรจริงในเดือนรายงาน
    has_call_record: bool = False

    # จำนวนรายการตามแผน และจำนวนครั้งที่ตรวจสำเร็จ แยกตามกะ
    planned_day_total: int = Field(default=0, ge=0)
    planned_night_total: int = Field(default=0, ge=0)
    completed_day_total: int = Field(default=0, ge=0)
    completed_night_total: int = Field(default=0, ge=0)
    completed_total: int = Field(default=0, ge=0)

    days: list[InspectionSummaryDay] = Field(default_factory=list)
    events: list[InspectionSummaryEvent] = Field(default_factory=list)


# ============================================================
# Inspection Summary - Monthly Report Response
# ============================================================


class InspectionSummaryResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    month: int = Field(..., ge=1, le=12)
    year: int = Field(..., ge=2020, le=2100)
    days_in_month: int = Field(..., ge=28, le=31)

    total: int = Field(..., ge=0)
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1, le=100)
    total_pages: int = Field(..., ge=0)

    rows: list[InspectionSummaryRow] = Field(default_factory=list)
