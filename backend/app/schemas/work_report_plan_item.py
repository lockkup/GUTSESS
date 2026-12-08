from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.constants import DBConstants


_NON_NULLABLE_UPDATE_FIELDS = (
    "section_no",
    "sequence_no",
    "section_item",
    "is_active",
)


class WorkReportPlanItemBase(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    work_report_id: int = Field(
        ...,
        gt=0,
    )

    section_no: int = Field(
        ...,
        ge=DBConstants.WORK_REPORT_PLAN_SECTION_NO_MIN,
        le=DBConstants.WORK_REPORT_PLAN_SECTION_NO_MAX,
    )

    sequence_no: int = Field(
        ...,
        ge=1,
        le=DBConstants.UNSIGNED_SMALLINT_MAX,
    )

    section_item: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PLAN_SECTION_ITEM_LENGTH,
    )

    personnel_position_id: int | None = Field(
        default=None,
        gt=0,
    )

    total_personnel: int | None = Field(
        default=None,
        ge=0,
        le=DBConstants.UNSIGNED_INT_MAX,
    )

    absent_personnel: int | None = Field(
        default=None,
        ge=0,
        le=DBConstants.UNSIGNED_INT_MAX,
    )

    unit: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PLAN_UNIT_LENGTH,
    )

    item_note: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PLAN_ITEM_NOTE_LENGTH,
    )

    is_active: bool = Field(
        default=True,
    )

    @model_validator(mode="after")
    def validate_personnel_counts(self) -> WorkReportPlanItemBase:
        if (
            self.total_personnel is not None
            and self.absent_personnel is not None
            and self.absent_personnel > self.total_personnel
        ):
            raise ValueError(
                "absent_personnel must not exceed total_personnel"
            )
        return self

    @model_validator(mode="after")
    def validate_personnel_position(self) -> WorkReportPlanItemBase:
        if self.personnel_position_id is not None and self.section_no != 1:
            raise ValueError(
                "personnel_position_id is only allowed for section_no = 1"
            )
        return self


class WorkReportPlanItemCreate(WorkReportPlanItemBase):
    created_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class WorkReportPlanItemUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    section_no: int | None = Field(
        default=None,
        ge=DBConstants.WORK_REPORT_PLAN_SECTION_NO_MIN,
        le=DBConstants.WORK_REPORT_PLAN_SECTION_NO_MAX,
    )

    sequence_no: int | None = Field(
        default=None,
        ge=1,
        le=DBConstants.UNSIGNED_SMALLINT_MAX,
    )

    section_item: str | None = Field(
        default=None,
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PLAN_SECTION_ITEM_LENGTH,
    )

    personnel_position_id: int | None = Field(
        default=None,
        gt=0,
    )

    total_personnel: int | None = Field(
        default=None,
        ge=0,
        le=DBConstants.UNSIGNED_INT_MAX,
    )

    absent_personnel: int | None = Field(
        default=None,
        ge=0,
        le=DBConstants.UNSIGNED_INT_MAX,
    )

    unit: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PLAN_UNIT_LENGTH,
    )

    item_note: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PLAN_ITEM_NOTE_LENGTH,
    )

    is_active: bool | None = None

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    @model_validator(mode="before")
    @classmethod
    def validate_no_null_for_required_db_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        null_fields = [
            field
            for field in _NON_NULLABLE_UPDATE_FIELDS
            if field in data and data[field] is None
        ]

        if null_fields:
            raise ValueError(
                f"{', '.join(null_fields)} cannot be null"
            )
        return data

    @model_validator(mode="after")
    def validate_personnel_counts(self) -> WorkReportPlanItemUpdate:
        if (
            self.total_personnel is not None
            and self.absent_personnel is not None
            and self.absent_personnel > self.total_personnel
        ):
            raise ValueError(
                "absent_personnel must not exceed total_personnel"
            )
        return self

    @model_validator(mode="after")
    def validate_personnel_position(self) -> WorkReportPlanItemUpdate:
        # Partial updates may omit section_no or personnel_position_id.
        # The service must validate the effective values against the existing row.
        if (
            self.section_no is not None
            and self.section_no != 1
            and self.personnel_position_id is not None
        ):
            raise ValueError(
                "personnel_position_id is only allowed for section_no = 1"
            )
        return self


class WorkReportPlanItemAction(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class WorkReportPlanItemResponse(WorkReportPlanItemBase):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    work_report_plan_item_id: int = Field(
        ...,
        gt=0,
    )

    active_sequence_no: int | None = Field(
        default=None,
        ge=1,
        le=DBConstants.UNSIGNED_SMALLINT_MAX,
    )

    mark_flag: bool

    created_at: datetime
    updated_at: datetime

    created_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    updated_by: str | None = Field(
        default=None,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )
