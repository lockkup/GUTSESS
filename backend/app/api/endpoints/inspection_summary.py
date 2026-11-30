# backend/app/api/endpoints/inspection_summary.py

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.schemas.inspection_summary import (
    InspectionSummaryFilterOptionsResponse,
    InspectionSummaryResponse,
)
from app.services.inspection_summary import InspectionSummaryService


router = APIRouter(tags=["Inspection Summary"])


# ============================================================
# Inspection Summary (MO-AO-F008) - Filter Options
# ============================================================

@router.get(
    "/filter-options",
    response_model=InspectionSummaryFilterOptionsResponse,
    status_code=status.HTTP_200_OK,
)
def get_inspection_summary_filter_options(
    db: Session = Depends(get_db),
) -> InspectionSummaryFilterOptionsResponse:
    return InspectionSummaryService.get_filter_options(
        db=db,
    )


# ============================================================
# Inspection Summary (MO-AO-F008) - Monthly Report
#
# Read-only: แสดงรายการตรวจและสถิติประจำเดือน
# year ใช้ ค.ศ. (Frontend แปลงจาก พ.ศ. ก่อนส่ง)
# ============================================================

@router.get(
    "/monthly",
    response_model=InspectionSummaryResponse,
    status_code=status.HTTP_200_OK,
)
def get_inspection_summary_monthly_report(
    month: int = Query(..., ge=1, le=12),
    year: int = Query(..., ge=2020, le=2100),
    department_id: int | None = Query(default=None, gt=0),
    division_id: int | None = Query(default=None, gt=0),
    route_id: int | None = Query(default=None, gt=0),
    contract_code: str | None = Query(
        default=None,
        min_length=1,
        max_length=DBConstants.CONTRACT_CODE_LENGTH,
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> InspectionSummaryResponse:
    return InspectionSummaryService.get_monthly_report(
        db=db,
        month=month,
        year=year,
        department_id=department_id,
        division_id=division_id,
        route_id=route_id,
        contract_code=contract_code,
        page=page,
        page_size=page_size,
    )
