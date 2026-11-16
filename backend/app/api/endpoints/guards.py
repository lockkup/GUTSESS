
"""GUTS-ESS Phase 2 — read-only guard lookup for planned reports.

Uses the existing `guards` table through GuardsService.
Does not change the patrol `employees` API or any database records.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.core import get_db
from app.schemas.guards import GuardLookupResponse
from app.services.guards import GuardsService


router = APIRouter(tags=["Guards"])


# ============================================================
# Get - Guard by Guards ID (Planned Work Report)
#
# Mount under /api/guards to expose GET /api/guards/{guards_id}.
# Database lookup and validation are handled by GuardsService.
# ============================================================

@router.get(
    "/{guards_id}",
    response_model=GuardLookupResponse,
    status_code=status.HTTP_200_OK,
)
def get_guard_by_id(
    guards_id: str = Path(..., min_length=1, max_length=10),
    db: Session = Depends(get_db),
) -> GuardLookupResponse:
    guard_data = GuardsService.get_guard_by_id(
        db=db,
        guards_id=guards_id,
    )
    return GuardLookupResponse.model_validate(guard_data)
