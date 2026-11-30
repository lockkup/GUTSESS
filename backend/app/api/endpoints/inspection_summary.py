# backend/app/api/endpoints/inspection_summary.py

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.core.config import settings
from app.core.security.request_actor import extract_actor_employee_code
from app.models.employees import Employees
from app.schemas.inspection_summary import (
    InspectionSummaryFilterOptionsResponse,
    InspectionSummaryResponse,
)
from app.schemas.inspection_summary_export import (
    InspectionSummaryExportAction,
    InspectionSummaryExportCreate,
    InspectionSummaryExportResponse,
    ReportExportJobStatus,
)
from app.services.inspection_summary import InspectionSummaryService
from app.services.inspection_summary_export import InspectionSummaryExportService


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


# ============================================================
# PDF Export - Authentication boundary
# ============================================================


def get_authenticated_export_employee_code(
    request: Request,
    db: Session = Depends(get_db),
) -> str:
    """Local DEV only: legacy actor identification, not verified authentication.

    Do not expose this DEV server through a tunnel or reverse proxy.
    Production must use a real server-verified session/token dependency.
    """
    if settings.APP_ENV.strip().lower() != "development":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ระบบยืนยันตัวตนสำหรับการ Export PDF ยังไม่พร้อมใช้งาน",
        )

    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="PDF Export แบบ DEV ใช้ได้เฉพาะเครื่อง Local เท่านั้น",
        )

    if any(request.headers.get(name) for name in (
        "forwarded", "x-forwarded-for", "x-real-ip", "cf-connecting-ip",
    )):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ไม่อนุญาต PDF Export แบบ DEV ผ่าน Proxy หรือ Tunnel",
        )

    employee_code = extract_actor_employee_code(request)
    employee = db.query(Employees).filter(
        Employees.employee_code == employee_code,
    ).first()
    if employee is None or not employee.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ไม่พบพนักงานที่มีสถานะใช้งาน",
        )
    return employee.employee_code


# ============================================================
# Inspection Summary (MO-AO-F008) - PDF Export Jobs
# ใช้ตาราง report_export_job และ Worker เดิม
# ============================================================

@router.post(
    "/exports",
    response_model=InspectionSummaryExportResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def queue_inspection_summary_export(
    payload: InspectionSummaryExportCreate,
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> InspectionSummaryExportResponse:
    return InspectionSummaryExportService.queue_inspection_summary_export(
        db=db,
        payload=payload,
        authenticated_employee_code=authenticated_employee_code,
    )


@router.get(
    "/exports",
    response_model=list[InspectionSummaryExportResponse],
    status_code=status.HTTP_200_OK,
)
def get_inspection_summary_exports(
    skip: int = Query(DBConstants.DEFAULT_PAGE_SKIP, ge=0),
    limit: int = Query(
        DBConstants.DEFAULT_PAGE_LIMIT,
        ge=1,
        le=DBConstants.MAX_PAGE_LIMIT,
    ),
    requested_by: str | None = Query(
        default=None,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    ),
    job_status: ReportExportJobStatus | None = Query(default=None),
    include_deleted: bool = Query(default=False),
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> list[InspectionSummaryExportResponse]:
    return InspectionSummaryExportService.get_inspection_summary_exports(
        db=db,
        authenticated_employee_code=authenticated_employee_code,
        skip=skip,
        limit=limit,
        requested_by=requested_by,
        job_status=job_status,
        include_deleted=include_deleted,
    )


@router.get(
    "/exports/{export_job_id}",
    response_model=InspectionSummaryExportResponse,
    status_code=status.HTTP_200_OK,
)
def get_inspection_summary_export(
    export_job_id: int = Path(..., gt=0),
    include_deleted: bool = Query(default=False),
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> InspectionSummaryExportResponse:
    return InspectionSummaryExportService.get_inspection_summary_export(
        db=db,
        export_job_id=export_job_id,
        authenticated_employee_code=authenticated_employee_code,
        include_deleted=include_deleted,
    )


@router.get(
    "/exports/{export_job_id}/download",
    status_code=status.HTTP_200_OK,
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def download_inspection_summary_export(
    export_job_id: int = Path(..., gt=0),
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> Response:
    return InspectionSummaryExportService.download_inspection_summary_export(
        db=db,
        export_job_id=export_job_id,
        authenticated_employee_code=authenticated_employee_code,
    )


@router.patch(
    "/exports/{export_job_id}/cancel",
    response_model=InspectionSummaryExportResponse,
    status_code=status.HTTP_200_OK,
)
def cancel_inspection_summary_export(
    payload: InspectionSummaryExportAction,
    export_job_id: int = Path(..., gt=0),
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> InspectionSummaryExportResponse:
    return InspectionSummaryExportService.cancel_inspection_summary_export(
        db=db,
        export_job_id=export_job_id,
        authenticated_employee_code=authenticated_employee_code,
        updated_by=payload.updated_by,
    )


@router.post(
    "/exports/{export_job_id}/retry",
    response_model=InspectionSummaryExportResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_inspection_summary_export(
    payload: InspectionSummaryExportAction,
    export_job_id: int = Path(..., gt=0),
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> InspectionSummaryExportResponse:
    return InspectionSummaryExportService.retry_inspection_summary_export(
        db=db,
        export_job_id=export_job_id,
        authenticated_employee_code=authenticated_employee_code,
        updated_by=payload.updated_by,
    )


@router.patch(
    "/exports/{export_job_id}/delete",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_inspection_summary_export(
    payload: InspectionSummaryExportAction,
    export_job_id: int = Path(..., gt=0),
    authenticated_employee_code: str = Depends(get_authenticated_export_employee_code),
    db: Session = Depends(get_db),
) -> Response:
    InspectionSummaryExportService.delete_inspection_summary_export(
        db=db,
        export_job_id=export_job_id,
        authenticated_employee_code=authenticated_employee_code,
        updated_by=payload.updated_by,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
