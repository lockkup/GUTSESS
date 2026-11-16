
"""Read-only form-data endpoint for planned work reports (A -> B -> C).

Mount this router under the existing /work-reports prefix.
Only reads planned-report data. Creation and updating remain in their
existing endpoints/services.

IMPORTANT: The endpoint must be protected by the application's existing
user authentication and time-record authorization before production use.
"""

import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, model_validator
from sqlalchemy.orm import Session

from app.core import get_db
from app.services.work_report_planned_lookup import WorkReportPlannedLookupService


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Planned Work Report Lookup"])


class PlannedLastSavedResponse(BaseModel):
    """Last actual save for the selected location and guard-duty shift."""

    saved_at: datetime
    saved_by_code: str
    saved_by_name: str | None = None


class PlannedFormDataResponse(BaseModel):
    """A: current sections 1-7; B: previous sections 1-2; C: empty form.

    Case A can return saved images; Case B never returns previous images.
    last_saved is null when there is no recorded save for this shift/site.
    """

    case: Literal["A", "B", "C"]
    report: dict[str, Any] | None = None
    headcounts: list[dict[str, Any]] | None = None
    last_saved: PlannedLastSavedResponse | None = None

    @model_validator(mode="after")
    def validate_headcounts(self) -> "PlannedFormDataResponse":
        rows = (
            self.headcounts if self.case == "C"
            else self.report.get("headcounts") if self.report else None
        )
        if not isinstance(rows, list):
            raise ValueError(
                "Planned report section 1 headcounts must be a list"
            )
        return self


class PlannedSavedShiftResponse(BaseModel):
    guard_duty_shift: Literal["day", "night"] | None


@router.get(
    "/planned/time-record/{time_record_id}/saved-shift",
    response_model=PlannedSavedShiftResponse,
    status_code=status.HTTP_200_OK,
    summary="Read the guard shift saved for this planned report",
)
def get_planned_saved_shift(
    time_record_id: int = Path(..., gt=0),
    db: Session = Depends(get_db),
) -> PlannedSavedShiftResponse:
    return PlannedSavedShiftResponse(
        guard_duty_shift=WorkReportPlannedLookupService.get_saved_guard_shift(
            db=db, time_record_id=time_record_id,
        )
    )


@router.get(
    "/planned/form-data",
    response_model=PlannedFormDataResponse,
    # Include last_saved: null so the frontend can distinguish 'no data'
    # from 'last_saved was not included in the API response'.
    response_model_exclude_none=False,
    response_model_exclude_unset=True,
    status_code=status.HTTP_200_OK,
    summary="Load planned report form (current, previous, or empty)",
)
def get_planned_form_data(
    time_record_id: int = Query(..., gt=0),
    guard_duty_shift: Literal["day", "night"] = Query(...),
    db: Session = Depends(get_db),
) -> PlannedFormDataResponse:
    """Read A -> B -> C without modifying report data.

    guard_duty_shift refers to the guard's selected duty shift, not
    time_record.shift_id (the patrol employee's shift).
    """
    try:
        result = WorkReportPlannedLookupService.get_form_data(
            db=db,
            time_record_id=time_record_id,
            guard_duty_shift=guard_duty_shift,
        )
        # Validate inside the try so schema errors also produce a traceback.
        return PlannedFormDataResponse.model_validate(result)
    except HTTPException as exc:
        # Keep intentional 4xx responses unchanged. A Service-generated
        # HTTP 500 is logged with its stack, not silently swallowed.
        if exc.status_code >= 500:
            logger.exception(
                "[PlannedLookup] HTTP %s: time_record_id=%s shift=%s detail=%s",
                exc.status_code,
                time_record_id,
                guard_duty_shift,
                exc.detail,
            )
        raise
    except Exception:
        # Preserve the real exception for FastAPI/Uvicorn; the traceback
        # must be visible in the backend logs during diagnosis.
        logger.exception(
            "[PlannedLookup] UNEXPECTED ERROR: time_record_id=%s shift=%s",
            time_record_id,
            guard_duty_shift,
        )
        raise
