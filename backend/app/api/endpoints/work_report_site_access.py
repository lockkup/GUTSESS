
from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.schemas.work_report_site_access import (
    WorkReportSiteAccessAction,
    WorkReportSiteAccessCreate,
    WorkReportSiteAccessResponse,
    WorkReportSiteAccessUpdate,
)
from app.services.work_report_site_access import (
    WorkReportSiteAccessService,
)


router = APIRouter(tags=["Work Report Site Access"])


# ============================================================
# Create site access
# ============================================================

@router.post(
    "/",
    response_model=WorkReportSiteAccessResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_report_site_access(
    payload: WorkReportSiteAccessCreate,
    db: Session = Depends(get_db),
) -> WorkReportSiteAccessResponse:
    return WorkReportSiteAccessService.create_work_report_site_access(
        db=db,
        payload=payload,
    )


# ============================================================
# Get site access list
# ============================================================

@router.get(
    "/",
    response_model=list[WorkReportSiteAccessResponse],
    status_code=status.HTTP_200_OK,
)
def get_work_report_site_accesses(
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
) -> list[WorkReportSiteAccessResponse]:
    return WorkReportSiteAccessService.get_work_report_site_accesses(
        db=db,
        skip=skip,
        limit=limit,
        work_report_plan_item_id=work_report_plan_item_id,
        is_active=is_active,
        include_deleted=include_deleted,
    )


# ============================================================
# Get site access by ID
# ============================================================

@router.get(
    "/{work_report_site_access_id}",
    response_model=WorkReportSiteAccessResponse,
    status_code=status.HTTP_200_OK,
)
def get_work_report_site_access_by_id(
    work_report_site_access_id: int = Path(
        ...,
        gt=0,
    ),
    include_deleted: bool = Query(
        default=False,
    ),
    db: Session = Depends(get_db),
) -> WorkReportSiteAccessResponse:
    return WorkReportSiteAccessService.get_work_report_site_access_by_id(
        db=db,
        work_report_site_access_id=work_report_site_access_id,
        include_deleted=include_deleted,
    )


# ============================================================
# Update site access
# ============================================================

@router.patch(
    "/{work_report_site_access_id}",
    response_model=WorkReportSiteAccessResponse,
    status_code=status.HTTP_200_OK,
)
def update_work_report_site_access(
    payload: WorkReportSiteAccessUpdate,
    work_report_site_access_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportSiteAccessResponse:
    return WorkReportSiteAccessService.update_work_report_site_access(
        db=db,
        work_report_site_access_id=work_report_site_access_id,
        payload=payload,
    )


# ============================================================
# Deactivate site access
# ============================================================

@router.patch(
    "/{work_report_site_access_id}/deactivate",
    response_model=WorkReportSiteAccessResponse,
    status_code=status.HTTP_200_OK,
)
def deactivate_work_report_site_access(
    payload: WorkReportSiteAccessAction,
    work_report_site_access_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportSiteAccessResponse:
    return WorkReportSiteAccessService.deactivate_work_report_site_access(
        db=db,
        work_report_site_access_id=work_report_site_access_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Activate site access
# ============================================================

@router.patch(
    "/{work_report_site_access_id}/activate",
    response_model=WorkReportSiteAccessResponse,
    status_code=status.HTTP_200_OK,
)
def activate_work_report_site_access(
    payload: WorkReportSiteAccessAction,
    work_report_site_access_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportSiteAccessResponse:
    return WorkReportSiteAccessService.activate_work_report_site_access(
        db=db,
        work_report_site_access_id=work_report_site_access_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Soft delete site access
# ============================================================

@router.delete(
    "/{work_report_site_access_id}",
    response_model=WorkReportSiteAccessResponse,
    status_code=status.HTTP_200_OK,
)
def delete_work_report_site_access(
    payload: WorkReportSiteAccessAction,
    work_report_site_access_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportSiteAccessResponse:
    return WorkReportSiteAccessService.delete_work_report_site_access(
        db=db,
        work_report_site_access_id=work_report_site_access_id,
        updated_by=payload.updated_by,
    )
