
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.schemas.work_report_personnel import (
    WorkReportPersonnelAction,
    WorkReportPersonnelCreate,
    WorkReportPersonnelImagesSave,
    WorkReportPersonnelResponse,
    WorkReportPersonnelUpdate,
)
from app.services.work_report_personnel import WorkReportPersonnelService


router = APIRouter(tags=["Work Report Personnel"])


# ============================================================
# Planned personnel image response
#
# The existing shared TimeRecordImageResponse does not yet
# support image_type="work_report_plan".
# Keep this response isolated from unplanned report images.
# ============================================================

class WorkReportPersonnelImageResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
    )

    time_record_image_id: int = Field(..., gt=0)
    time_record_id: int = Field(..., gt=0)
    work_report_item_id: int | None = None
    work_report_personnel_id: int = Field(..., gt=0)
    assignment_call_id: int | None = None

    image_type: Literal["work_report_plan"]

    image_scope_id: int = Field(..., gt=0)
    sequence_no: int = Field(..., gt=0)

    image_path: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.TIME_RECORD_IMAGE_PATH_LENGTH,
    )

    created_at: datetime

    created_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


# ============================================================
# Employee lookup response
# ============================================================

class WorkReportPersonnelEmployeeLookupResponse(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )

    employee_code: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    name_prefix: str | None = Field(
        default=None,
        max_length=20,
    )

    full_name: str = Field(
        ...,
        min_length=1,
        max_length=200,
    )

    position_name: str | None = Field(
        default=None,
        max_length=150,
    )


# ============================================================
# Create personnel
# ============================================================

@router.post(
    "/",
    response_model=WorkReportPersonnelResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_report_personnel(
    payload: WorkReportPersonnelCreate,
    db: Session = Depends(get_db),
) -> WorkReportPersonnelResponse:
    return WorkReportPersonnelService.create_work_report_personnel(
        db=db,
        payload=payload,
    )


# ============================================================
# Get personnel list
# ============================================================

@router.get(
    "/",
    response_model=list[WorkReportPersonnelResponse],
    status_code=status.HTTP_200_OK,
)
def get_work_report_personnel(
    skip: int = Query(
        DBConstants.DEFAULT_PAGE_SKIP,
        ge=0,
    ),
    limit: int = Query(
        DBConstants.DEFAULT_PAGE_LIMIT,
        ge=1,
        le=DBConstants.MAX_PAGE_LIMIT,
    ),
    work_report_plan_item_id: int | None = Query(
        default=None,
        gt=0,
    ),
    is_active: bool | None = Query(
        default=None,
    ),
    include_deleted: bool = Query(
        default=False,
    ),
    db: Session = Depends(get_db),
) -> list[WorkReportPersonnelResponse]:
    return WorkReportPersonnelService.get_work_report_personnel(
        db=db,
        skip=skip,
        limit=limit,
        work_report_plan_item_id=work_report_plan_item_id,
        is_active=is_active,
        include_deleted=include_deleted,
    )


# ============================================================
# Lookup employee by code
# ============================================================

@router.get(
    "/employees/{employee_code}/lookup",
    response_model=WorkReportPersonnelEmployeeLookupResponse,
    status_code=status.HTTP_200_OK,
)
def lookup_work_report_personnel_employee(
    employee_code: str = Path(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelEmployeeLookupResponse:
    return WorkReportPersonnelService.lookup_employee(
        db=db,
        employee_code=employee_code,
    )


# ============================================================
# Get personnel images
# ============================================================

@router.get(
    "/{work_report_personnel_id}/images",
    response_model=list[WorkReportPersonnelImageResponse],
    status_code=status.HTTP_200_OK,
)
def get_work_report_personnel_images(
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> list[WorkReportPersonnelImageResponse]:
    return WorkReportPersonnelService.get_work_report_personnel_images(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
    )


# ============================================================
# Save personnel images
# ============================================================

@router.post(
    "/{work_report_personnel_id}/images",
    response_model=list[WorkReportPersonnelImageResponse],
    status_code=status.HTTP_200_OK,
)
def save_work_report_personnel_images(
    payload: WorkReportPersonnelImagesSave,
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> list[WorkReportPersonnelImageResponse]:
    return WorkReportPersonnelService.save_work_report_personnel_images(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
        image_base64_values=payload.image_base64_values,
        updated_by=payload.updated_by,
        image_ids=payload.image_ids,
        deleted_image_ids=payload.deleted_image_ids,
    )


# ============================================================
# Get personnel by ID
# ============================================================

@router.get(
    "/{work_report_personnel_id}",
    response_model=WorkReportPersonnelResponse,
    status_code=status.HTTP_200_OK,
)
def get_work_report_personnel_by_id(
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    include_deleted: bool = Query(
        default=False,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelResponse:
    return WorkReportPersonnelService.get_work_report_personnel_by_id(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
        include_deleted=include_deleted,
    )


# ============================================================
# Update personnel
# ============================================================

@router.patch(
    "/{work_report_personnel_id}",
    response_model=WorkReportPersonnelResponse,
    status_code=status.HTTP_200_OK,
)
def update_work_report_personnel(
    payload: WorkReportPersonnelUpdate,
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelResponse:
    return WorkReportPersonnelService.update_work_report_personnel(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
        payload=payload,
    )


# ============================================================
# Deactivate personnel
# ============================================================

@router.patch(
    "/{work_report_personnel_id}/deactivate",
    response_model=WorkReportPersonnelResponse,
    status_code=status.HTTP_200_OK,
)
def deactivate_work_report_personnel(
    payload: WorkReportPersonnelAction,
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelResponse:
    return WorkReportPersonnelService.deactivate_work_report_personnel(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Activate personnel
# ============================================================

@router.patch(
    "/{work_report_personnel_id}/activate",
    response_model=WorkReportPersonnelResponse,
    status_code=status.HTTP_200_OK,
)
def activate_work_report_personnel(
    payload: WorkReportPersonnelAction,
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelResponse:
    return WorkReportPersonnelService.activate_work_report_personnel(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Soft delete personnel
# ============================================================

@router.delete(
    "/{work_report_personnel_id}",
    response_model=WorkReportPersonnelResponse,
    status_code=status.HTTP_200_OK,
)
def delete_work_report_personnel(
    payload: WorkReportPersonnelAction,
    work_report_personnel_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelResponse:
    return WorkReportPersonnelService.delete_work_report_personnel(
        db=db,
        work_report_personnel_id=work_report_personnel_id,
        updated_by=payload.updated_by,
    )
