
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.constants import DBConstants


MAX_WORK_REPORT_PERSONNEL_IMAGES = DBConstants.WORK_REPORT_PERSONNEL_MAX_IMAGES

_NON_NULLABLE_UPDATE_FIELDS = (
    "sequence_no",
    "full_name",
    "is_active",
)


class WorkReportPersonnelBase(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    work_report_plan_item_id: int = Field(
        ...,
        gt=0,
    )

    sequence_no: int = Field(
        ...,
        ge=1,
        le=DBConstants.UNSIGNED_SMALLINT_MAX,
    )

    # Personnel reference:
    # Current source: guards.guards_id
    # Future source: IGENCO via backend mapping.
    personnel_code: str | None = Field(
        default=None,
        min_length=1,
        max_length=10,
    )

    name_prefix: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_NAME_PREFIX_LENGTH,
    )

    full_name: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_FULL_NAME_LENGTH,
    )

    position_name: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_POSITION_NAME_LENGTH,
    )

    appearance_issue: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_APPEARANCE_ISSUE_LENGTH,
    )

    item_note: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_ITEM_NOTE_LENGTH,
    )

    is_active: bool = Field(
        default=True,
    )


# ============================================================
# Create
# ============================================================

class WorkReportPersonnelCreate(WorkReportPersonnelBase):
    created_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


# ============================================================
# Update
# ============================================================

class WorkReportPersonnelUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    sequence_no: int | None = Field(
        default=None,
        ge=1,
        le=DBConstants.UNSIGNED_SMALLINT_MAX,
    )

    personnel_code: str | None = Field(
        default=None,
        min_length=1,
        max_length=10,
    )

    name_prefix: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_NAME_PREFIX_LENGTH,
    )

    full_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_FULL_NAME_LENGTH,
    )

    position_name: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_POSITION_NAME_LENGTH,
    )

    appearance_issue: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_APPEARANCE_ISSUE_LENGTH,
    )

    item_note: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_ITEM_NOTE_LENGTH,
    )

    is_active: bool | None = None

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    @model_validator(mode="before")
    @classmethod
    def validate_no_null_for_required_db_fields(
        cls,
        data: Any,
    ) -> Any:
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


# ============================================================
# Activate / Deactivate / Soft delete
# ============================================================

class WorkReportPersonnelAction(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


# ============================================================
# Personnel images
#
# Images are stored in time_record_image.
# image_type = "work_report_plan"
# image_scope_id = work_report_personnel_id
# ============================================================

class WorkReportPersonnelImagesSave(BaseModel):
    """
    Supports two image update modes.

    Legacy mode:
      - image_ids is omitted
      - image_base64_values contains the final images

    Differential mode:
      - image_ids aligns with image_base64_values
      - int = existing image to retain
      - None = newly captured image
      - deleted_image_ids = existing images to remove

    Image ownership must be checked by the service.
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    image_base64_values: list[str] = Field(
        default_factory=list,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_MAX_IMAGES,
    )

    image_ids: list[int | None] | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_MAX_IMAGES,
    )

    deleted_image_ids: list[int] = Field(
        default_factory=list,
        max_length=DBConstants.WORK_REPORT_PERSONNEL_MAX_IMAGES,
    )

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    @model_validator(mode="after")
    def validate_image_changes(
        self,
    ) -> WorkReportPersonnelImagesSave:
        if self.image_ids is not None:
            if len(self.image_ids) != len(
                self.image_base64_values
            ):
                raise ValueError(
                    "image_ids must have the same length as "
                    "image_base64_values"
                )

            existing_ids = [
                image_id
                for image_id in self.image_ids
                if image_id is not None
            ]

            if len(existing_ids) != len(set(existing_ids)):
                raise ValueError(
                    "image_ids contains duplicate image id"
                )

            if any(
                image_id <= 0 for image_id in existing_ids
            ):
                raise ValueError(
                    "image_ids must contain positive ids"
                )

            for image_id, value in zip(
                self.image_ids,
                self.image_base64_values,
            ):
                if image_id is None and not value.strip():
                    raise ValueError(
                        "new image must contain image_base64 value"
                    )

        elif any(
            not value.strip()
            for value in self.image_base64_values
        ):
            raise ValueError(
                "image_base64_values cannot contain empty images"
            )

        if len(self.deleted_image_ids) != len(
            set(self.deleted_image_ids)
        ):
            raise ValueError(
                "deleted_image_ids contains duplicate image id"
            )

        if any(
            image_id <= 0
            for image_id in self.deleted_image_ids
        ):
            raise ValueError(
                "deleted_image_ids must contain positive ids"
            )

        if self.image_ids is not None:
            kept_ids = {
                image_id
                for image_id in self.image_ids
                if image_id is not None
            }

            if kept_ids.intersection(
                self.deleted_image_ids
            ):
                raise ValueError(
                    "the same image cannot be kept and deleted"
                )

        return self


# ============================================================
# Response
# ============================================================

class WorkReportPersonnelResponse(WorkReportPersonnelBase):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    work_report_personnel_id: int = Field(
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
