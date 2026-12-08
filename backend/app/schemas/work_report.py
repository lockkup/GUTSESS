from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.constants import DBConstants
from app.schemas.work_report_purpose_selection import (
    WorkReportPurposeSelectionResponse,
)


WorkReportStatus = Literal["active", "cancelled"]
WorkReportType = Literal["planned", "unplanned"]

_NON_NULLABLE_UPDATE_FIELDS = ("purpose_selections",)


class WorkReportPurposeSelectionInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    purpose_id: int = Field(..., gt=0)
    purpose_detail: str | None = Field(default=None, max_length=500)


class WorkReportBase(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    time_record_id: int = Field(..., gt=0)
    additional_note: str | None = Field(default=None, max_length=500)

    # Client / representative
    client_name_prefix: str | None = Field(default=None, max_length=20)
    client_first_name: str | None = Field(
        default=None,
        max_length=DBConstants.FIRST_NAME_LENGTH,
    )
    client_last_name: str | None = Field(
        default=None,
        max_length=DBConstants.LAST_NAME_LENGTH,
    )
    client_position: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_SIGNATURE_POSITION_LENGTH,
    )
    signature_path: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_SIGNATURE_PATH_LENGTH,
    )


# Create - Unplanned Work Report
class WorkReportCreate(WorkReportBase):
    purpose_selections: list[WorkReportPurposeSelectionInput] = Field(
        ...,
        min_length=1,
        max_length=3,
    )

    @model_validator(mode="after")
    def validate_unique_purpose_selections(self) -> WorkReportCreate:
        purpose_ids = [item.purpose_id for item in self.purpose_selections]
        if len(purpose_ids) != len(set(purpose_ids)):
            raise ValueError(
                "purpose_selections contains duplicate purpose_id"
            )
        return self


# Create - Planned Work Report: header only
class WorkReportPlannedCreate(WorkReportBase):
    guard_shift_id: int = Field(..., gt=0)


# Update - Unplanned Work Report
class WorkReportUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    purpose_selections: (
        list[WorkReportPurposeSelectionInput] | None
    ) = Field(
        default=None,
        min_length=1,
        max_length=3,
    )
    additional_note: str | None = Field(default=None, max_length=500)
    client_name_prefix: str | None = Field(default=None, max_length=20)
    client_first_name: str | None = Field(
        default=None,
        max_length=DBConstants.FIRST_NAME_LENGTH,
    )
    client_last_name: str | None = Field(
        default=None,
        max_length=DBConstants.LAST_NAME_LENGTH,
    )
    client_position: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_SIGNATURE_POSITION_LENGTH,
    )
    signature_path: str | None = Field(
        default=None,
        max_length=DBConstants.WORK_REPORT_SIGNATURE_PATH_LENGTH,
    )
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
            raise ValueError(f"{', '.join(null_fields)} cannot be null")
        return data

    @model_validator(mode="after")
    def validate_unique_purpose_selections(self) -> WorkReportUpdate:
        if self.purpose_selections is None:
            return self
        purpose_ids = [item.purpose_id for item in self.purpose_selections]
        if len(purpose_ids) != len(set(purpose_ids)):
            raise ValueError(
                "purpose_selections contains duplicate purpose_id"
            )
        return self


class WorkReportAction(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )


class WorkReportResponse(WorkReportBase):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    work_report_id: int = Field(..., gt=0)
    report_type: WorkReportType
    guard_shift_id: int | None = Field(default=None, gt=0)
    document_no: str | None = Field(default=None, max_length=50)
    report_status: WorkReportStatus
    is_active: bool
    purpose_selections: list[
        WorkReportPurposeSelectionResponse
    ] = Field(default_factory=list)
    signature_datetime: datetime | None = None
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


# ============================================================
# Save - Planned Work Report (sections 1-7)
# ============================================================

SectionNo = Literal["2", "3", "4", "5", "6", "7"]
SiteAccessPermission = Literal[
    "allow-entry-photo",
    "allow-entry-no-photo",
    "deny-entry-photo",
]


class PlannedHeadcountSave(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(..., min_length=1)
    position: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PLAN_SECTION_ITEM_LENGTH,
    )
    personnel_position_id: int | None = Field(
        default=None,
        gt=0,
    )
    total: int = Field(..., ge=0, le=DBConstants.UNSIGNED_INT_MAX)
    absent: int = Field(..., ge=0, le=DBConstants.UNSIGNED_INT_MAX)
    unit: str = Field(
        default="คน",
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PLAN_UNIT_LENGTH,
    )

    @model_validator(mode="after")
    def validate_counts(self) -> PlannedHeadcountSave:
        if self.absent > self.total:
            raise ValueError("absent cannot exceed total")
        return self


class PlannedSectionRowSave(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(..., min_length=1)
    text: str = Field(
        ...,
        min_length=1,
        max_length=DBConstants.WORK_REPORT_PLAN_SECTION_ITEM_LENGTH,
    )
    detail: str = Field(
        default="",
        max_length=DBConstants.WORK_REPORT_PLAN_ITEM_NOTE_LENGTH,
    )
    imageDataUrl: str | None = None


class PlannedSiteDetailRowSave(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(..., min_length=1)
    text: str = Field(default="")
    detail: str = Field(
        default="",
        max_length=DBConstants.WORK_REPORT_PERSONNEL_ITEM_NOTE_LENGTH,
    )
    staffName: str = Field(
        default="",
        max_length=DBConstants.WORK_REPORT_PERSONNEL_FULL_NAME_LENGTH,
    )
    # Personnel code maps to guards.guards_id in the current ESS source.
    # Accept the existing frontend employeeCode key during the transition.
    personnelCode: str = Field(
        default="",
        max_length=10,
    )
    appearanceIssue: str = Field(
        default="",
        max_length=DBConstants.WORK_REPORT_PERSONNEL_APPEARANCE_ISSUE_LENGTH,
    )
    namePrefix: str = Field(
        default="",
        max_length=DBConstants.WORK_REPORT_PERSONNEL_NAME_PREFIX_LENGTH,
    )
    position: str = Field(
        default="",
        max_length=DBConstants.WORK_REPORT_PERSONNEL_POSITION_NAME_LENGTH,
    )
    imageDataUrl: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_personnel_code(cls, data: Any) -> Any:
        if not isinstance(data, dict) or "employeeCode" not in data:
            return data

        # The legacy frontend can submit employeeCode alongside personnelCode
        # when reusing a saved lookup row. Normalize only this staffing field.
        normalized = data.copy()
        legacy_code = normalized.pop("employeeCode")
        current_code = normalized.get("personnelCode")

        if not current_code:
            normalized["personnelCode"] = legacy_code
        elif legacy_code and legacy_code != current_code:
            raise ValueError(
                "personnelCode and legacy employeeCode do not match"
            )

        return normalized


class PlannedSiteDetailsSave(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    appearance: list[PlannedSiteDetailRowSave] = Field(default_factory=list)
    staffing: list[PlannedSiteDetailRowSave] = Field(default_factory=list)


class WorkReportPlannedDraftSave(BaseModel):
    """Complete editable draft for one planned work report."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    guardDutyShift: Literal["day", "night"]
    headcounts: list[PlannedHeadcountSave] = Field(...)
    headcountNote: str = Field(default="", max_length=500)
    sections: dict[SectionNo, list[PlannedSectionRowSave]]
    siteDetails: dict[str, PlannedSiteDetailsSave] = Field(
        default_factory=dict,
    )
    siteAccessPermissions: dict[str, SiteAccessPermission] = Field(
        default_factory=dict,
    )
    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    @model_validator(mode="after")
    def validate_links(self) -> WorkReportPlannedDraftSave:
        if set(self.sections) != {"2", "3", "4", "5", "6", "7"}:
            raise ValueError("sections must contain exactly 2 through 7")

        headcount_ids = [row.id for row in self.headcounts]
        if len(headcount_ids) != len(set(headcount_ids)):
            raise ValueError("headcounts contains duplicate row id")

        position_ids = [
            row.personnel_position_id
            for row in self.headcounts
            if row.personnel_position_id is not None
        ]
        if len(position_ids) != len(set(position_ids)):
            raise ValueError("headcounts contains duplicate personnel_position_id")

        for section_no, rows in self.sections.items():
            ids = [row.id for row in rows]
            if len(ids) != len(set(ids)):
                raise ValueError(f"section {section_no} contains duplicate row id")

        site_ids = {row.id for row in self.sections["2"]}
        unknown = (
            set(self.siteDetails) | set(self.siteAccessPermissions)
        ) - site_ids
        if unknown:
            raise ValueError("site details or permissions refer to an unknown site")

        for details in self.siteDetails.values():
            for group in (details.appearance, details.staffing):
                ids = [row.id for row in group]
                if len(ids) != len(set(ids)):
                    raise ValueError("site details contain duplicate row id")
            if any(not row.staffName for row in details.staffing):
                raise ValueError("staffing rows require staffName")

        # Section 1 supports master positions and legacy rows without a position ID.
        # A named 0/0 row is valid; a completely empty PUT must still be rejected.
        if not (
            self.headcounts
            or self.headcountNote.strip()
            or any(self.sections.values())
            or any(
                details.appearance or details.staffing
                for details in self.siteDetails.values()
            )
            or self.siteAccessPermissions
        ):
            raise ValueError("planned report has no entered data")
        return self


class WorkReportPlannedDraftPatch(BaseModel):
    """Only the supplied parts of a planned draft are changed.

    Each supplied section is a complete snapshot of that section. An empty
    list clears that section. Each supplied siteDetails entry is a complete
    snapshot of that site's child rows. Omitted sections/sites are untouched.
    Send an empty string to clear headcountNote and null to clear a supplied
    site's access permission.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    guardDutyShift: Literal["day", "night"]
    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )
    headcounts: list[PlannedHeadcountSave] | None = Field(
        default=None,
    )
    headcountNote: str | None = Field(default=None, max_length=500)
    sections: dict[SectionNo, list[PlannedSectionRowSave]] = Field(
        default_factory=dict,
    )
    siteDetails: dict[str, PlannedSiteDetailsSave] = Field(
        default_factory=dict,
    )
    siteAccessPermissions: dict[str, SiteAccessPermission | None] = Field(
        default_factory=dict,
    )

    @model_validator(mode="before")
    @classmethod
    def reject_null_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for name in (
                "headcounts",
                "headcountNote",
                "sections",
                "siteDetails",
                "siteAccessPermissions",
            ):
                if name in data and data[name] is None:
                    raise ValueError(f"{name} cannot be null; omit it instead")
        return data

    @model_validator(mode="after")
    def validate_patch(self) -> WorkReportPlannedDraftPatch:
        if not (
            self.headcounts is not None
            or self.headcountNote is not None
            or self.sections
            or self.siteDetails
            or self.siteAccessPermissions
        ):
            raise ValueError("at least one planned report field must be supplied")

        if self.headcounts is not None:
            ids = [row.id for row in self.headcounts]
            if len(ids) != len(set(ids)):
                raise ValueError("headcounts contains duplicate row id")

            position_ids = [
                row.personnel_position_id
                for row in self.headcounts
                if row.personnel_position_id is not None
            ]
            if len(position_ids) != len(set(position_ids)):
                raise ValueError("headcounts contains duplicate personnel_position_id")

        for section_no, rows in self.sections.items():
            ids = [row.id for row in rows]
            if len(ids) != len(set(ids)):
                raise ValueError(f"section {section_no} contains duplicate row id")

        for site_id, details in self.siteDetails.items():
            if not site_id:
                raise ValueError("siteDetails requires a site id")
            for group in (details.appearance, details.staffing):
                ids = [row.id for row in group]
                if len(ids) != len(set(ids)):
                    raise ValueError("site details contain duplicate row id")
            if any(not row.staffName for row in details.staffing):
                raise ValueError("staffing rows require staffName")

        if any(not site_id for site_id in self.siteAccessPermissions):
            raise ValueError("siteAccessPermissions requires a site id")
        return self


class WorkReportPlannedGuardShiftChange(BaseModel):
    """Confirm correction of the guard shift on the same saved report."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_guard_duty_shift: Literal["day", "night"]
    guard_duty_shift: Literal["day", "night"]
    updated_by: str = Field(
        ...,
        min_length=DBConstants.EMPLOYEE_CODE_LENGTH,
        max_length=DBConstants.EMPLOYEE_CODE_LENGTH,
    )

    @model_validator(mode="after")
    def validate_shift_change(self) -> WorkReportPlannedGuardShiftChange:
        if self.expected_guard_duty_shift == self.guard_duty_shift:
            raise ValueError("new guard duty shift must differ from the current shift")
        return self
