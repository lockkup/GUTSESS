from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.core.constants import DBConstants
from app.schemas.employee_office_organization import (
    EmployeeOfficeOrganizationAction,
    EmployeeOfficeOrganizationCreate,
    EmployeeOfficeOrganizationResponse,
    EmployeeOfficeOrganizationUpdate,
)
from app.services.employee_office_organization import (
    EmployeeOfficeOrganizationService,
)

router = APIRouter()


@router.post(
    "/",
    response_model=EmployeeOfficeOrganizationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_employee_office_organization(
    payload: EmployeeOfficeOrganizationCreate,
    db: Session = Depends(get_db),
) -> EmployeeOfficeOrganizationResponse:
    return EmployeeOfficeOrganizationService.create_employee_office_organization(
        db=db,
        payload=payload,
    )


@router.get(
    "/",
    response_model=list[EmployeeOfficeOrganizationResponse],
    status_code=status.HTTP_200_OK,
)
def get_employee_office_organizations(
    skip: int = Query(DBConstants.DEFAULT_PAGE_SKIP, ge=0),
    limit: int = Query(
        DBConstants.DEFAULT_PAGE_LIMIT,
        ge=1,
        le=DBConstants.MAX_PAGE_LIMIT,
    ),
    employee_code: str | None = Query(
        default=None,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    ),
    field_id: int | None = Query(default=None, gt=0),
    department_id: int | None = Query(default=None, gt=0),
    division_id: int | None = Query(default=None, gt=0),
    position_id: int | None = Query(default=None, gt=0),
    routes_id: int | None = Query(default=None, gt=0),
    include_deleted: bool = Query(default=False),
    only_effective: bool = Query(default=False),
    work_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[EmployeeOfficeOrganizationResponse]:
    return EmployeeOfficeOrganizationService.get_employee_office_organizations(
        db=db,
        skip=skip,
        limit=limit,
        employee_code=employee_code,
        field_id=field_id,
        department_id=department_id,
        division_id=division_id,
        position_id=position_id,
        routes_id=routes_id,
        include_deleted=include_deleted,
        only_effective=only_effective,
        work_date=work_date,
    )


@router.get(
    "/{employee_office_organization_id}",
    response_model=EmployeeOfficeOrganizationResponse,
    status_code=status.HTTP_200_OK,
)
def get_employee_office_organization(
    employee_office_organization_id: int = Path(..., gt=0),
    include_deleted: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> EmployeeOfficeOrganizationResponse:
    return EmployeeOfficeOrganizationService.get_employee_office_organization(
        db=db,
        employee_office_organization_id=employee_office_organization_id,
        include_deleted=include_deleted,
    )


@router.patch(
    "/{employee_office_organization_id}",
    response_model=EmployeeOfficeOrganizationResponse,
    status_code=status.HTTP_200_OK,
)
def update_employee_office_organization(
    payload: EmployeeOfficeOrganizationUpdate,
    employee_office_organization_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> EmployeeOfficeOrganizationResponse:
    return EmployeeOfficeOrganizationService.update_employee_office_organization(
        db=db,
        employee_office_organization_id=employee_office_organization_id,
        payload=payload,
    )


@router.delete(
    "/{employee_office_organization_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_employee_office_organization(
    payload: EmployeeOfficeOrganizationAction,
    employee_office_organization_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> Response:
    EmployeeOfficeOrganizationService.soft_delete_employee_office_organization(
        db=db,
        employee_office_organization_id=employee_office_organization_id,
        payload=payload,
    )

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/{employee_office_organization_id}/restore",
    response_model=EmployeeOfficeOrganizationResponse,
    status_code=status.HTTP_200_OK,
)
def restore_employee_office_organization(
    payload: EmployeeOfficeOrganizationAction,
    employee_office_organization_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> EmployeeOfficeOrganizationResponse:
    return EmployeeOfficeOrganizationService.restore_employee_office_organization(
        db=db,
        employee_office_organization_id=employee_office_organization_id,
        payload=payload,
    )
