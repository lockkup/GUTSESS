
from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.schemas.work_report_plan_item import (
    WorkReportPlanItemAction,
    WorkReportPlanItemCreate,
    WorkReportPlanItemResponse,
    WorkReportPlanItemUpdate,
)
from app.services.work_report_plan_item import (
    WorkReportPlanItemService,
)


router = APIRouter(tags=["Work Report Plan Items"])


# ============================================================
# Create planned report item
# ============================================================

@router.post(
    "/",
    response_model=WorkReportPlanItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_report_plan_item(
    payload: WorkReportPlanItemCreate,
    db: Session = Depends(get_db),
) -> WorkReportPlanItemResponse:
    return WorkReportPlanItemService.create_work_report_plan_item(
        db=db,
        payload=payload,
    )


# ============================================================
# Get planned report items
# ============================================================

@router.get(
    "/",
    response_model=list[WorkReportPlanItemResponse],
    status_code=status.HTTP_200_OK,
)
def get_work_report_plan_items(
    skip: int = Query(
        DBConstants.DEFAULT_PAGE_SKIP,
        ge=0,
    ),
    limit: int = Query(
        DBConstants.DEFAULT_PAGE_LIMIT,
        ge=1,
        le=DBConstants.MAX_PAGE_LIMIT,
    ),
    work_report_id: int | None = Query(
        default=None,
        gt=0,
    ),
    section_no: int | None = Query(
        default=None,
        ge=1,
        le=7,
    ),
    is_active: bool | None = Query(
        default=None,
    ),
    include_deleted: bool = Query(
        default=False,
    ),
    db: Session = Depends(get_db),
) -> list[WorkReportPlanItemResponse]:
    return WorkReportPlanItemService.get_work_report_plan_items(
        db=db,
        skip=skip,
        limit=limit,
        work_report_id=work_report_id,
        section_no=section_no,
        is_active=is_active,
        include_deleted=include_deleted,
    )


# ============================================================
# Get planned report item by ID
# ============================================================

@router.get(
    "/{work_report_plan_item_id}",
    response_model=WorkReportPlanItemResponse,
    status_code=status.HTTP_200_OK,
)
def get_work_report_plan_item_by_id(
    work_report_plan_item_id: int = Path(
        ...,
        gt=0,
    ),
    include_deleted: bool = Query(
        default=False,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPlanItemResponse:
    return WorkReportPlanItemService.get_work_report_plan_item_by_id(
        db=db,
        work_report_plan_item_id=work_report_plan_item_id,
        include_deleted=include_deleted,
    )


# ============================================================
# Update planned report item
# ============================================================

@router.patch(
    "/{work_report_plan_item_id}",
    response_model=WorkReportPlanItemResponse,
    status_code=status.HTTP_200_OK,
)
def update_work_report_plan_item(
    payload: WorkReportPlanItemUpdate,
    work_report_plan_item_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPlanItemResponse:
    return WorkReportPlanItemService.update_work_report_plan_item(
        db=db,
        work_report_plan_item_id=work_report_plan_item_id,
        payload=payload,
    )


# ============================================================
# Deactivate planned report item
# ============================================================

@router.patch(
    "/{work_report_plan_item_id}/deactivate",
    response_model=WorkReportPlanItemResponse,
    status_code=status.HTTP_200_OK,
)
def deactivate_work_report_plan_item(
    payload: WorkReportPlanItemAction,
    work_report_plan_item_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPlanItemResponse:
    return WorkReportPlanItemService.deactivate_work_report_plan_item(
        db=db,
        work_report_plan_item_id=work_report_plan_item_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Activate planned report item
# ============================================================

@router.patch(
    "/{work_report_plan_item_id}/activate",
    response_model=WorkReportPlanItemResponse,
    status_code=status.HTTP_200_OK,
)
def activate_work_report_plan_item(
    payload: WorkReportPlanItemAction,
    work_report_plan_item_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPlanItemResponse:
    return WorkReportPlanItemService.activate_work_report_plan_item(
        db=db,
        work_report_plan_item_id=work_report_plan_item_id,
        updated_by=payload.updated_by,
    )


# ============================================================
# Soft delete planned report item
# ============================================================

@router.delete(
    "/{work_report_plan_item_id}",
    response_model=WorkReportPlanItemResponse,
    status_code=status.HTTP_200_OK,
)
def delete_work_report_plan_item(
    payload: WorkReportPlanItemAction,
    work_report_plan_item_id: int = Path(
        ...,
        gt=0,
    ),
    db: Session = Depends(get_db),
) -> WorkReportPlanItemResponse:
    return WorkReportPlanItemService.delete_work_report_plan_item(
        db=db,
        work_report_plan_item_id=work_report_plan_item_id,
        updated_by=payload.updated_by,
    )
