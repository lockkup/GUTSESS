from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.constants import DBConstants
from app.core.error_messages import INVALID_EFFECTIVE_DATE_DETAIL


class EmployeeOfficeOrganizationBase(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    employee_code: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    field_id: int | None = Field(default=None, ge=1)
    department_id: int | None = Field(default=None, ge=1)
    division_id: int | None = Field(default=None, ge=1)
    position_id: int | None = Field(default=None, ge=1)
    routes_id: int | None = Field(default=None, ge=1)

    effective_from: date
    effective_to: date | None = None

    @model_validator(mode="after")
    def validate_effective_date(
        self,
    ) -> "EmployeeOfficeOrganizationBase":
        if (
            self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError(INVALID_EFFECTIVE_DATE_DETAIL)

        return self


class EmployeeOfficeOrganizationCreate(
    EmployeeOfficeOrganizationBase
):
    created_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class EmployeeOfficeOrganizationUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    field_id: int | None = Field(default=None, ge=1)
    department_id: int | None = Field(default=None, ge=1)
    division_id: int | None = Field(default=None, ge=1)
    position_id: int | None = Field(default=None, ge=1)
    routes_id: int | None = Field(default=None, ge=1)

    effective_from: date | None = None
    effective_to: date | None = None

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    @model_validator(mode="after")
    def validate_effective_date(
        self,
    ) -> "EmployeeOfficeOrganizationUpdate":

        if (
            "effective_from" in self.model_fields_set
            and self.effective_from is None
        ):
            raise ValueError("effective_from must not be null")

        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError(INVALID_EFFECTIVE_DATE_DETAIL)

        return self


class EmployeeOfficeOrganizationAction(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class EmployeeOfficeOrganizationResponse(
    EmployeeOfficeOrganizationBase
):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    employee_office_organization_id: int

    mark_flag: bool

    created_at: datetime
    updated_at: datetime

    created_by: str
    updated_by: str | None = None
