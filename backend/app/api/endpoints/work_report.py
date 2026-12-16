from fastapi import APIRouter, Body, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.core.security.request_actor import extract_actor_employee_code
from app.schemas.work_report import (
    WorkReportAction,
    WorkReportCreate,
    WorkReportPlannedCreate,
    WorkReportPlannedDraftPatch,
    WorkReportPlannedDraftSave,
    WorkReportPlannedGuardShiftChange,
    WorkReportResponse,
    WorkReportUpdate,
)
from app.services.work_report import WorkReportService


router = APIRouter(tags=["Work Reports"])


# ============================================================
# Create - Unplanned Work Report
# ============================================================

@router.post(
    "/",
    response_model=WorkReportResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_report(
    payload: WorkReportCreate,
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.create_work_report(
        db=db,
        payload=payload,
    )


# ============================================================
# Create - Planned Work Report
#
# report_type="planned" is assigned by the Service.
# Does not require purpose_selections.
# ============================================================

@router.post(
    "/planned",
    response_model=WorkReportResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_planned_report(
    payload: WorkReportPlannedCreate,
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.create_planned_report(
        db=db,
        payload=payload,
    )


# ============================================================
# Ensure - Planned Work Report (after successful Checkpoint Check-in)
#
# Creates or returns the existing planned work_report header and
# document_no without requiring a guard duty shift at this stage.
# Guard duty shift is assigned later through the planned report flow.
# This must NOT invoke the unplanned ensure service.
# ============================================================

@router.post(
    "/planned/time-record/{time_record_id}/ensure",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def ensure_planned_report_for_time_record(
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.ensure_planned_report_for_time_record(
        db=db,
        time_record_id=time_record_id,
    )


# ============================================================
# Save - Planned Work Report
# Replaces the current draft's sections 1-7 in one transaction.
# The service verifies the planned report, shift and related items.
# ============================================================

@router.put(
    "/planned/time-record/{time_record_id}/draft",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def save_planned_report_draft(
    payload: WorkReportPlannedDraftSave,
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.save_planned_report_draft(
        db=db,
        time_record_id=time_record_id,
        payload=payload,
    )


@router.patch(
    "/planned/time-record/{time_record_id}/draft",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def patch_planned_report_draft(
    payload: WorkReportPlannedDraftPatch,
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.patch_planned_report_draft(
        db=db,
        time_record_id=time_record_id,
        payload=payload,
    )


@router.patch(
    "/planned/time-record/{time_record_id}/guard-shift",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def change_planned_report_guard_shift(
    payload: WorkReportPlannedGuardShiftChange,
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.change_planned_report_guard_shift(
        db=db,
        time_record_id=time_record_id,
        payload=payload,
    )


# ============================================================
# Supplemental inspection - existing unplanned report only
# Reuse ESS legacy request actor extraction (employee-code header or
# existing employee-code Bearer value); no new JWT requirement.
# This is not cryptographic authentication. A trusted authentication
# layer is required before exposing these routes in production.
# ============================================================

@router.get(
    "/supplemental/time-record/{time_record_id}",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def get_supplemental_report_by_time_record_id(
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
    caller_employee_code: str = Depends(extract_actor_employee_code),
) -> WorkReportResponse:
    return WorkReportService.get_supplemental_report_by_time_record_id(
        db=db,
        time_record_id=time_record_id,
        caller_employee_code=caller_employee_code,
    )


@router.post(
    "/supplemental/time-record/{time_record_id}/ensure",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def ensure_supplemental_report_for_time_record(
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
    caller_employee_code: str = Depends(extract_actor_employee_code),
) -> WorkReportResponse:
    return WorkReportService.ensure_supplemental_report_for_time_record(
        db=db,
        time_record_id=time_record_id,
        caller_employee_code=caller_employee_code,
    )


@router.put(
    "/supplemental/time-record/{time_record_id}/draft",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def save_supplemental_report_draft(
    payload: WorkReportPlannedDraftSave,
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
    caller_employee_code: str = Depends(extract_actor_employee_code),
) -> WorkReportResponse:
    return WorkReportService.save_supplemental_report_draft(
        db=db,
        time_record_id=time_record_id,
        payload=payload,
        caller_employee_code=caller_employee_code,
    )


@router.patch(
    "/supplemental/time-record/{time_record_id}/draft",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def patch_supplemental_report_draft(
    payload: WorkReportPlannedDraftPatch,
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
    caller_employee_code: str = Depends(extract_actor_employee_code),
) -> WorkReportResponse:
    return WorkReportService.patch_supplemental_report_draft(
        db=db,
        time_record_id=time_record_id,
        payload=payload,
        caller_employee_code=caller_employee_code,
    )


@router.patch(
    "/supplemental/time-record/{time_record_id}/guard-shift",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def change_supplemental_report_guard_shift(
    payload: WorkReportPlannedGuardShiftChange,
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
    caller_employee_code: str = Depends(extract_actor_employee_code),
) -> WorkReportResponse:
    return WorkReportService.change_supplemental_report_guard_shift(
        db=db,
        time_record_id=time_record_id,
        payload=payload,
        caller_employee_code=caller_employee_code,
    )


# ============================================================
# Ensure - Unplanned Work Report
# ============================================================

@router.post(
    "/time-record/{time_record_id}/ensure",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def ensure_work_report_for_time_record(
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.ensure_work_report_for_time_record(
        db=db,
        time_record_id=time_record_id,
    )


# ============================================================
# Signature - Unplanned Work Report
# ============================================================

@router.post(
    "/{work_report_id}/signature",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def save_work_report_signature(
    work_report_id: int = Path(..., gt=0),
    signature_base64: str = Body(..., min_length=1),
    updated_by: str = Body(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    ),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.save_work_report_signature(
        db=db,
        work_report_id=work_report_id,
        signature_base64=signature_base64,
        updated_by=updated_by,
    )


# ============================================================
# List - Unplanned Work Reports
# ============================================================

@router.get(
    "/",
    response_model=list[WorkReportResponse],
    status_code=status.HTTP_200_OK,
)
def get_work_reports(
    skip: int = Query(DBConstants.DEFAULT_PAGE_SKIP, ge=0),
    limit: int = Query(
        DBConstants.DEFAULT_PAGE_LIMIT,
        ge=1,
        le=DBConstants.MAX_PAGE_LIMIT,
    ),
    time_record_id: int | None = Query(default=None, gt=0),
    purpose_id: int | None = Query(default=None, gt=0),
    is_active: bool | None = Query(default=None),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[WorkReportResponse]:
    return WorkReportService.get_work_reports(
        db=db,
        skip=skip,
        limit=limit,
        time_record_id=time_record_id,
        purpose_id=purpose_id,
        is_active=is_active,
        include_deleted=include_deleted,
    )


# ============================================================
# Get - Planned Work Report by Time Record ID
# ============================================================

@router.get(
    "/planned/time-record/{time_record_id}",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def get_planned_report_by_time_record_id(
    time_record_id: int = Path(..., gt=0),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.get_planned_report_by_time_record_id(
        db=db,
        time_record_id=time_record_id,
        include_deleted=include_deleted,
    )


# ============================================================
# Get - Unplanned Work Report by Time Record ID
# ============================================================

@router.get(
    "/time-record/{time_record_id}",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def get_work_report_by_time_record_id(
    time_record_id: int = Path(..., gt=0),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.get_work_report_by_time_record_id(
        db=db,
        time_record_id=time_record_id,
        include_deleted=include_deleted,
    )


# ============================================================
# Get - Unplanned Work Report by ID
# ============================================================

@router.get(
    "/{work_report_id}",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def get_work_report_by_id(
    work_report_id: int = Path(..., gt=0),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.get_work_report_by_id(
        db=db,
        work_report_id=work_report_id,
        include_deleted=include_deleted,
    )


# ============================================================
# Update - Unplanned Work Report
# ============================================================

@router.patch(
    "/{work_report_id}",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def update_work_report(
    payload: WorkReportUpdate,
    work_report_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.update_work_report(
        db=db,
        work_report_id=work_report_id,
        payload=payload,
    )


# ============================================================
# Cancel - Unplanned Work Report
# ============================================================

@router.patch(
    "/{work_report_id}/cancel",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def cancel_work_report(
    payload: WorkReportAction,
    work_report_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.cancel_work_report(
        db=db,
        work_report_id=work_report_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Deactivate - Unplanned Work Report
# ============================================================

@router.patch(
    "/{work_report_id}/deactivate",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def deactivate_work_report(
    payload: WorkReportAction,
    work_report_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.deactivate_work_report(
        db=db,
        work_report_id=work_report_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Activate - Unplanned Work Report
# ============================================================

@router.patch(
    "/{work_report_id}/activate",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def activate_work_report(
    payload: WorkReportAction,
    work_report_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.activate_work_report(
        db=db,
        work_report_id=work_report_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Delete - Unplanned Work Report
# ============================================================

@router.delete(
    "/{work_report_id}",
    response_model=WorkReportResponse,
    status_code=status.HTTP_200_OK,
)
def delete_work_report(
    payload: WorkReportAction,
    work_report_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportResponse:
    return WorkReportService.delete_work_report(
        db=db,
        work_report_id=work_report_id,
        updated_by=payload.updated_by,
    )
