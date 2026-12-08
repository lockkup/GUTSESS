from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.schemas.work_report_personnel_position import (
    WorkReportPersonnelPositionAction,
    WorkReportPersonnelPositionCreate,
    WorkReportPersonnelPositionResponse,
    WorkReportPersonnelPositionUpdate,
)
from app.services.work_report_personnel_position import WorkReportPersonnelPositionService


router = APIRouter(tags=["Work Report Personnel Positions"])


@router.post(
    "/",
    response_model=WorkReportPersonnelPositionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_report_personnel_position(
    payload: WorkReportPersonnelPositionCreate,
    db: Session = Depends(get_db),
) -> WorkReportPersonnelPositionResponse:
    return WorkReportPersonnelPositionService.create_work_report_personnel_position(
        db=db,
        payload=payload,
    )


@router.get(
    "/",
    response_model=list[WorkReportPersonnelPositionResponse],
    status_code=status.HTTP_200_OK,
)
def get_work_report_personnel_positions(
    skip: int = Query(DBConstants.DEFAULT_PAGE_SKIP, ge=0),
    limit: int = Query(
        DBConstants.DEFAULT_PAGE_LIMIT,
        ge=1,
        le=DBConstants.MAX_PAGE_LIMIT,
    ),
    position_name: str | None = Query(
        default=None,
        min_length=1,
        max_length=150,
    ),
    is_active: bool | None = Query(default=True),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[WorkReportPersonnelPositionResponse]:
    return WorkReportPersonnelPositionService.get_work_report_personnel_positions(
        db=db,
        skip=skip,
        limit=limit,
        position_name=position_name,
        is_active=is_active,
        include_deleted=include_deleted,
    )


@router.get(
    "/{personnel_position_id}",
    response_model=WorkReportPersonnelPositionResponse,
    status_code=status.HTTP_200_OK,
)
def get_work_report_personnel_position_by_id(
    personnel_position_id: int = Path(..., gt=0),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelPositionResponse:
    return WorkReportPersonnelPositionService.get_work_report_personnel_position_by_id(
        db=db,
        personnel_position_id=personnel_position_id,
        include_deleted=include_deleted,
    )


@router.patch(
    "/{personnel_position_id}",
    response_model=WorkReportPersonnelPositionResponse,
    status_code=status.HTTP_200_OK,
)
def update_work_report_personnel_position(
    payload: WorkReportPersonnelPositionUpdate,
    personnel_position_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelPositionResponse:
    return WorkReportPersonnelPositionService.update_work_report_personnel_position(
        db=db,
        personnel_position_id=personnel_position_id,
        payload=payload,
    )


@router.patch(
    "/{personnel_position_id}/deactivate",
    response_model=WorkReportPersonnelPositionResponse,
    status_code=status.HTTP_200_OK,
)
def deactivate_work_report_personnel_position(
    payload: WorkReportPersonnelPositionAction,
    personnel_position_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelPositionResponse:
    return WorkReportPersonnelPositionService.deactivate_work_report_personnel_position(
        db=db,
        personnel_position_id=personnel_position_id,
        updated_by=payload.updated_by,
    )


@router.patch(
    "/{personnel_position_id}/activate",
    response_model=WorkReportPersonnelPositionResponse,
    status_code=status.HTTP_200_OK,
)
def activate_work_report_personnel_position(
    payload: WorkReportPersonnelPositionAction,
    personnel_position_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelPositionResponse:
    return WorkReportPersonnelPositionService.activate_work_report_personnel_position(
        db=db,
        personnel_position_id=personnel_position_id,
        updated_by=payload.updated_by,
    )


@router.delete(
    "/{personnel_position_id}",
    response_model=WorkReportPersonnelPositionResponse,
    status_code=status.HTTP_200_OK,
)
def delete_work_report_personnel_position(
    payload: WorkReportPersonnelPositionAction,
    personnel_position_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> WorkReportPersonnelPositionResponse:
    return WorkReportPersonnelPositionService.delete_work_report_personnel_position(
        db=db,
        personnel_position_id=personnel_position_id,
        updated_by=payload.updated_by,
    )
