"""Read-only A -> B -> C lookup for GUTS-ESS planned work reports.

A: Current planned report with recorded data and an assigned guard duty shift,
   return sections 1-7.
B: No current report for the selected guard duty shift (including when
   the current report was saved for the other shift): return sections 1-2
   of the latest earlier active planned report for the same unit and shift.
C: No eligible previous report for the selected shift, return {"case": "C"}.

Case A returns image paths for the current report only. Case B never returns
the earlier report's images. No writes.
IMPORTANT: The API router must enforce authenticated caller access to the
requested time_record_id. This service has no authenticated user argument.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, load_only

from app.models.employees import Employees
from app.models.shift import Shift
from app.models.time_record import TimeRecord
from app.models.time_record_image import TimeRecordImage
from app.models.work_report import WorkReport
from app.models.work_report_item import WorkReportItem
from app.models.work_report_item_type import WorkReportItemType
from app.models.work_report_plan_item import WorkReportPlanItem


logger = logging.getLogger("uvicorn.error")

GuardDutyShift = Literal["day", "night"]


class WorkReportPlannedLookupService:
    """Query helpers for planned reports only; no mutations."""

    @staticmethod
    def _error(code: int, detail: str) -> None:
        raise HTTPException(status_code=code, detail=detail)

    @staticmethod
    def _active(model: Any) -> list[Any]:
        clauses = []
        if hasattr(model, "mark_flag"):
            clauses.append(model.mark_flag.is_(False))
        if hasattr(model, "is_active"):
            clauses.append(model.is_active.is_(True))
        return clauses

    @staticmethod
    def _classify_shift(shift: Shift) -> GuardDutyShift | None:
        """Read shift labels, never infer from shift_id or patrol shift."""
        for key in (
            "shift_name_en", "shift_name_th", "shift_name", "shift_type",
            "shift_code", "name", "code", "shift_label",
        ):
            value = getattr(shift, key, None)
            if not isinstance(value, str):
                continue
            label = value.strip().casefold().replace("_", " ").replace("-", " ")
            if not label:
                continue
            if "กลางคืน" in label or "night" in label or label in {"n", "กะดึก", "ผลัดดึก"}:
                return "night"
            if "กลางวัน" in label or "day" in label or label in {"d", "กะเช้า", "ผลัดเช้า"}:
                return "day"
        return None

    @staticmethod
    def _get_guard_shift_id(db: Session, requested: GuardDutyShift) -> int:
        matches = [
            row.shift_id
            for row in db.scalars(select(Shift).where(*WorkReportPlannedLookupService._active(Shift))).all()
            if WorkReportPlannedLookupService._classify_shift(row) == requested
        ]
        if not matches:
            WorkReportPlannedLookupService._error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Cannot resolve guard duty shift from shift labels. Verify Shift model/data; do not hardcode day/night IDs.",
            )
        if len(matches) != 1:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "More than one shift matches the selected guard duty shift. Configure an unambiguous guard-shift mapping.",
            )
        return matches[0]

    @staticmethod
    def _has_recorded_data(db: Session, report: WorkReport) -> bool:
        item_id = db.scalar(
            select(WorkReportPlanItem.work_report_plan_item_id)
            .where(WorkReportPlanItem.work_report_id == report.work_report_id)
            .limit(1)
        )
        return (
            item_id is not None
            or bool(str(getattr(report, "additional_note", None) or "").strip())
            or getattr(report, "updated_by", None) is not None
        )

    # ============================================================
    # Latest saved planned report - selected location and guard shift
    # ============================================================

    @staticmethod
    def _get_last_saved(
        db: Session,
        current: TimeRecord,
        selected_shift_id: int,
    ) -> dict[str, str | None] | None:
        """Return the latest actual save, not an automatically created header.

        Scope to the same site as the current check-in and the selected
        guard-duty shift. Only include the current or earlier check-ins,
        matching the A/B/C report lookup's historical scope.

        A recorded report is one with an item (including a soft-deleted
        item), a nonempty note, or an updated_by value, consistent with
        _has_recorded_data. No tables are written or created.
        """
        location_id = (
            current.checkin_location_id
            if current.checkin_location_id is not None
            else current.checkout_location_id
        )
        if location_id is None:
            # Preserve existing Case A behavior if old data has no location.
            # Do not claim a different location's report was the last save.
            return None

        recorded_item_exists = (
            select(WorkReportPlanItem.work_report_plan_item_id)
            .where(WorkReportPlanItem.work_report_id == WorkReport.work_report_id)
            .exists()
        )
        location_expression = func.coalesce(
            TimeRecord.checkin_location_id,
            TimeRecord.checkout_location_id,
        )

        last_saved_row = db.execute(
            select(
                WorkReport.updated_at,
                WorkReport.created_at,
                WorkReport.updated_by,
                WorkReport.created_by,
            )
            .join(TimeRecord, WorkReport.time_record_id == TimeRecord.time_record_id)
            .where(
                WorkReport.report_type == "planned",
                WorkReport.guard_shift_id == selected_shift_id,
                WorkReport.report_status == "active",
                *WorkReportPlannedLookupService._active(WorkReport),
                location_expression == location_id,
                TimeRecord.checkin.is_not(None),
                TimeRecord.checkin <= current.checkin,
                or_(
                    recorded_item_exists,
                    WorkReport.updated_by.is_not(None),
                    func.length(func.trim(func.coalesce(WorkReport.additional_note, ""))) > 0,
                ),
            )
            .order_by(
                WorkReport.updated_at.desc(),
                WorkReport.work_report_id.desc(),
            )
            .limit(1)
        ).first()
        if last_saved_row is None:
            return None

        saved_at = last_saved_row.updated_at or last_saved_row.created_at
        if not isinstance(saved_at, datetime):
            # Do not invent a save timestamp if the database data is invalid.
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Saved planned report has no valid timestamp",
            )
        bangkok = ZoneInfo("Asia/Bangkok")
        if saved_at.tzinfo is None:
            # ESS stores MySQL DATETIME values in Bangkok local time.
            saved_at = saved_at.replace(tzinfo=bangkok)
        else:
            saved_at = saved_at.astimezone(bangkok)

        saved_by_code = str(
            last_saved_row.updated_by or last_saved_row.created_by or ""
        ).strip()
        saved_by_name: str | None = None
        if saved_by_code:
            employee = db.execute(
                select(Employees.first_name, Employees.last_name).where(
                    Employees.employee_code == saved_by_code
                )
            ).first()
            if employee is not None:
                saved_by_name = " ".join(
                    part for part in (
                        str(employee.first_name or "").strip(),
                        str(employee.last_name or "").strip(),
                    ) if part
                ) or None

        return {
            "saved_at": saved_at.isoformat(timespec="seconds"),
            "saved_by_code": saved_by_code,
            "saved_by_name": saved_by_name,
        }

    @staticmethod
    def get_saved_guard_shift(
        db: Session, time_record_id: int,
    ) -> GuardDutyShift | None:
        """Return the saved report's shift, or None for an unedited header."""
        exists = db.scalar(
            select(TimeRecord.time_record_id).where(
                TimeRecord.time_record_id == time_record_id,
            )
        )
        if exists is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_404_NOT_FOUND, "Time record not found"
            )
        report = db.scalar(
            select(WorkReport).where(WorkReport.time_record_id == time_record_id)
        )
        if report is None:
            return None
        if report.report_type != "planned":
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Current time_record_id already belongs to a different report type",
            )
        if (
            getattr(report, "mark_flag", False)
            or not getattr(report, "is_active", True)
            or getattr(report, "report_status", "active") != "active"
        ):
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Current planned report is cancelled or inactive",
            )
        if not WorkReportPlannedLookupService._has_recorded_data(db, report):
            return None
        if report.guard_shift_id is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Current planned report has recorded data but no assigned guard duty shift",
            )
        shift = db.scalar(
            select(Shift).where(Shift.shift_id == report.guard_shift_id)
        )
        kind = WorkReportPlannedLookupService._classify_shift(shift) if shift else None
        if kind is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Saved guard duty shift cannot be identified from shift labels",
            )
        return kind

    @staticmethod
    def _location_id(record: TimeRecord) -> int:
        """Read the unit ID from the current check-in, never from patrol shift.

        TimeRecord has no assignment_id FK. Checkout location is only a
        fallback for historical records with an absent check-in location.
        """
        location_id = (
            record.checkin_location_id
            if record.checkin_location_id is not None
            else record.checkout_location_id
        )
        if location_id is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Cannot determine site location: both checkin_location_id and "
                "checkout_location_id are empty.",
            )
        return int(location_id)

    @staticmethod
    def _get_plan_items(
        db: Session, work_report_id: int, sections: tuple[int, ...]
    ) -> list[WorkReportPlanItem]:
        return list(
            db.scalars(
                select(WorkReportPlanItem)
                .where(
                    WorkReportPlanItem.work_report_id == work_report_id,
                    WorkReportPlanItem.section_no.in_(sections),
                    *WorkReportPlannedLookupService._active(WorkReportPlanItem),
                )
                .order_by(
                    WorkReportPlanItem.section_no.asc(),
                    WorkReportPlanItem.sequence_no.asc(),
                )
            ).all()
        )

    @staticmethod
    def _saved_headcounts(
        saved_items: list[WorkReportPlanItem],
    ) -> list[dict[str, Any]]:
        """Return only saved section-1 rows; do not read master positions."""
        return [
            {
                "id": str(item.work_report_plan_item_id),
                "position": item.section_item,
                "personnel_position_id": item.personnel_position_id,
                "total": item.total_personnel or 0,
                "absent": item.absent_personnel or 0,
                "unit": item.unit or "คน",
            }
            for item in saved_items
        ]

    @staticmethod
    def _load_site_children(
        db: Session, report_id: int, sites: list[WorkReportPlanItem],
        image_paths: dict[tuple[str, int], str],
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Read section 2 child data using known ORM mappings only.

        Do not silently return missing/partial data when a child schema differs;
        raise a descriptive error rather than presenting an incomplete form.
        """
        details: dict[str, Any] = {
            str(site.work_report_plan_item_id): {"appearance": [], "staffing": []}
            for site in sites
        }
        permissions: dict[str, str] = {}
        if not sites:
            return details, permissions

        site_ids = set(details)

        try:
            from app.models.work_report_personnel import WorkReportPersonnel
            from app.models.work_report_site_access import WorkReportSiteAccess
        except ImportError as exc:
            WorkReportPlannedLookupService._error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Planned child ORM models not found: verify work_report_personnel and work_report_site_access modules.",
            )
            raise AssertionError from exc  # unreachable

        def get_children(model: Any) -> list[Any]:
            parent_fk = getattr(model, "work_report_plan_item_id", None)
            report_fk = getattr(model, "work_report_id", None)
            if parent_fk is not None:
                predicate = parent_fk.in_([int(x) for x in site_ids])
            elif report_fk is not None:
                predicate = report_fk == report_id
            else:
                WorkReportPlannedLookupService._error(
                    status.HTTP_500_INTERNAL_SERVER_ERROR,
                    f"{model.__name__} has no supported report or site foreign key.",
                )
            stmt = select(model).where(predicate, *WorkReportPlannedLookupService._active(model))
            if hasattr(model, "sequence_no"):
                stmt = stmt.order_by(model.sequence_no.asc())
            return list(db.scalars(stmt).all())

        def site_key(row: Any) -> str:
            for key in ("work_report_plan_item_id", "site_plan_item_id", "site_item_id"):
                value = getattr(row, key, None)
                if value is not None and str(value) in site_ids:
                    return str(value)
            WorkReportPlannedLookupService._error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "A planned child row cannot be linked to a section-2 site item; check its foreign key.",
            )
            return ""  # unreachable

        # WorkReportPersonnel stores staff rows for section-2 sites.
        # There is no detail_type/personnel_type column in this model.
        # appearance_issue is an attribute of a person, not a row type.
        for row in get_children(WorkReportPersonnel):
            site = site_key(row)
            staff_id = str(row.work_report_personnel_id)
            full_name = (row.full_name or "").strip()
            name_prefix = (row.name_prefix or "").strip()
            position = (row.position_name or "").strip()
            item_note = (row.item_note or "").strip()
            appearance_issue = (row.appearance_issue or "").strip()

            if not full_name:
                WorkReportPlannedLookupService._error(
                    status.HTTP_409_CONFLICT,
                    "Planned personnel row has no full_name; cannot display the saved staff member.",
                )

            # The DB may store a prefix in full_name as well as name_prefix.
            # Keep the form's editable staffName free of a repeated prefix.
            staff_name = full_name
            if name_prefix and full_name.startswith(name_prefix):
                remainder = full_name[len(name_prefix):].strip()
                if remainder:
                    staff_name = remainder
            display_name = " ".join(part for part in (name_prefix, staff_name) if part)
            display = " - ".join(part for part in (display_name, position) if part)
            if item_note:
                display += f" ({item_note})"

            details[site]["staffing"].append({
                "id": staff_id,
                "text": display,
                "detail": item_note,
                "staffName": staff_name,
                # Preserve the old frontend key until it is migrated.
                "personnelCode": row.personnel_code or "",
                "employeeCode": row.personnel_code or "",
                "appearanceIssue": appearance_issue,
                "namePrefix": name_prefix,
                "position": position,
                "imageDataUrl": image_paths.get(
                    ("work_report_plan", row.work_report_personnel_id)
                ),
            })

        # access_permission is nullable in both the SQLAlchemy model and
        # MySQL CHECK constraint. NULL means no selection yet, not a DB error.
        allowed = {"allow-entry-photo", "allow-entry-no-photo", "deny-entry-photo"}
        for row in get_children(WorkReportSiteAccess):
            site = site_key(row)
            permission = row.access_permission
            if permission is None:
                continue
            if permission not in allowed:
                WorkReportPlannedLookupService._error(
                    status.HTTP_500_INTERNAL_SERVER_ERROR,
                    "Unsupported site-access permission value.",
                )
            if site in permissions:
                WorkReportPlannedLookupService._error(
                    status.HTTP_409_CONFLICT,
                    "More than one site-access permission for this site.",
                )
            permissions[site] = permission
        return details, permissions

    @staticmethod
    def _form_data(
        db: Session, report: WorkReport, selected_shift: GuardDutyShift, *, current: bool
    ) -> dict[str, Any]:
        image_paths: dict[tuple[str, int], str] = {}
        if current:
            images = db.scalars(
                select(TimeRecordImage).where(
                    TimeRecordImage.time_record_id == report.time_record_id,
                    TimeRecordImage.image_type.in_(
                        ("work_report_site", "work_report_plan")
                    ),
                    TimeRecordImage.sequence_no == 1,
                )
            ).all()
            for image in images:
                if not image.image_path.startswith("/uploads/time_record/"):
                    WorkReportPlannedLookupService._error(
                        status.HTTP_409_CONFLICT,
                        "Saved planned report image path is invalid",
                    )
                image_paths[(image.image_type, image.image_scope_id)] = image.image_path

        section_numbers = (1, 2, 3, 4, 5, 6, 7) if current else (1, 2)
        items = WorkReportPlannedLookupService._get_plan_items(
            db, report.work_report_id, section_numbers
        )
        section_one_items: list[WorkReportPlanItem] = []
        sections: dict[str, list[dict[str, Any]]] = {
            str(i): [] for i in range(2, 8) if current or i == 2
        }
        sites: list[WorkReportPlanItem] = []
        headcount_note = ""
        for item in items:
            if item.section_no == 1:
                section_one_items.append(item)
                if not headcount_note and item.item_note:
                    headcount_note = item.item_note
            else:
                key = str(item.section_no)
                sections[key].append({
                    "id": str(item.work_report_plan_item_id),
                    "text": item.section_item,
                    "detail": item.item_note or "",
                    "imageDataUrl": image_paths.get(
                        ("work_report_site", item.work_report_plan_item_id)
                    ) if item.section_no == 2 else None,
                })
                if item.section_no == 2:
                    sites.append(item)

        headcounts = WorkReportPlannedLookupService._saved_headcounts(
            section_one_items
        )

        # A report-level additional_note, if present, may also be used for
        # planned headcount notes by the save service; do not overwrite an
        # item-specific note already found.
        if not headcount_note:
            headcount_note = str(getattr(report, "additional_note", None) or "")
        site_details, site_access = WorkReportPlannedLookupService._load_site_children(
            db, report.work_report_id, sites, image_paths
        )
        if not current:
            # Case B is a template, NOT an editable copy of the old report.
            # Give every row a non-database temporary key; remap site child
            # dictionaries so the frontend can still associate them by key.
            for index, row in enumerate(headcounts, start=1):
                row["id"] = f"template-headcount-{index}"

            remapped_details: dict[str, Any] = {}
            remapped_access: dict[str, str] = {}
            for index, row in enumerate(sections["2"], start=1):
                original_key = row["id"]
                template_key = f"template-site-{index}"
                row["id"] = template_key
                if original_key in site_details:
                    entry = site_details[original_key]
                    for group in ("appearance", "staffing"):
                        for position, person in enumerate(entry.get(group, []), start=1):
                            person["id"] = f"template-{group}-{index}-{position}"
                    remapped_details[template_key] = entry
                if original_key in site_access:
                    remapped_access[template_key] = site_access[original_key]
            site_details = remapped_details
            site_access = remapped_access

        return {
            "headcounts": headcounts,
            "headcountNote": headcount_note,
            "guardDutyShift": selected_shift,
            "sections": sections,
            "siteDetails": site_details,
            "siteAccessPermissions": site_access,
        }

    @staticmethod
    def _get_form_data_impl(
        db: Session, time_record_id: int, guard_duty_shift: GuardDutyShift
    ) -> dict[str, Any]:
        """Read A -> B -> C. DB failures must propagate, not become C."""
        if guard_duty_shift not in ("day", "night"):
            WorkReportPlannedLookupService._error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "guard_duty_shift must be day or night",
            )
        logger.info("[PlannedLookup] STEP 1: load TimeRecord id=%s", time_record_id)
        # Do not load legacy images_checkin_* / images_checkout_* columns.
        current = db.scalar(
            select(TimeRecord)
            .options(load_only(
                TimeRecord.time_record_id,
                TimeRecord.checkin_location_id,
                TimeRecord.checkout_location_id,
                TimeRecord.checkin,
            ))
            .where(TimeRecord.time_record_id == time_record_id)
        )
        if current is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_404_NOT_FOUND, "Time record not found"
            )
        if not getattr(current, "checkin", None):
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT, "Checkpoint has not been checked in"
            )

        logger.info("[PlannedLookup] STEP 2: resolve guard shift=%s", guard_duty_shift)
        selected_id = WorkReportPlannedLookupService._get_guard_shift_id(
            db, guard_duty_shift
        )
        logger.info("[PlannedLookup] STEP 3: fetch current WorkReport")
        existing = db.scalar(
            select(WorkReport).where(WorkReport.time_record_id == time_record_id)
        )
        if existing is not None:
            if existing.report_type != "planned":
                WorkReportPlannedLookupService._error(
                    status.HTTP_409_CONFLICT,
                    "Current time_record_id already belongs to a different report type",
                )
            if getattr(existing, "mark_flag", False) or not getattr(existing, "is_active", True) or getattr(existing, "report_status", "active") != "active":
                WorkReportPlannedLookupService._error(
                    status.HTTP_409_CONFLICT,
                    "Current planned report is cancelled or inactive",
                )
            # An old frontend could create an empty header while selecting a
            # radio button. That header is not a saved form, even if it already
            # has guard_shift_id. Also count soft-deleted items so a deliberately
            # cleared saved report is never replaced with an older template.
            has_recorded_data = WorkReportPlannedLookupService._has_recorded_data(
                db, existing
            )
            if has_recorded_data:
                if existing.guard_shift_id is None:
                    WorkReportPlannedLookupService._error(
                        status.HTTP_409_CONFLICT,
                        "Current planned report has recorded data but no assigned guard duty shift",
                    )
                if existing.guard_shift_id == selected_id:
                    # Case A applies only to the current report's own guard shift.
                    # Never return the current report as if it belonged to another shift.
                    logger.info("[PlannedLookup] STEP 4A: load sections 1-7 report_id=%s", existing.work_report_id)
                    return {
                        "case": "A",
                        "report": WorkReportPlannedLookupService._form_data(
                            db, existing, guard_duty_shift, current=True
                        ),
                        "last_saved": WorkReportPlannedLookupService._get_last_saved(
                            db, current, selected_id
                        ),
                    }

                # The current time record has saved data for the OTHER shift.
                # Fall through to the read-only B/C lookup for the requested
                # guard shift; do not modify the report or its guard_shift_id.
                # Saving to this same time_record_id remains protected by the
                # write service and needs a separate design decision.
                logger.info(
                    "[PlannedLookup] Current report_id=%s belongs to another guard shift "
                    "(%s); search historical template for selected shift_id=%s",
                    existing.work_report_id, existing.guard_shift_id, selected_id,
                )

            else:
                # Planned ensure creates only the header/document_no. Load B/C for
                # this unedited header, including empty headers from the old flow.
                # Preserve the report and any previously assigned guard_shift_id;
                # binding the chosen shift belongs to the write/save flow.
                logger.info(
                    "[PlannedLookup] Current header has no recorded data; "
                    "continue to B/C report_id=%s guard_shift_id=%s selected_shift_id=%s",
                    existing.work_report_id, existing.guard_shift_id, selected_id,
                )

        # Case B uses the actual site_location.location_id, not contract_code:
        # one contract may contain multiple distinct posts/locations.
        # time_record.shift_id is the patrol shift and is intentionally unused.
        current_location = WorkReportPlannedLookupService._location_id(current)
        current_checkin = current.checkin
        previous_location = func.coalesce(
            TimeRecord.checkin_location_id,
            TimeRecord.checkout_location_id,
        )
        logger.info("[PlannedLookup] STEP 4B: find prior report for location_id=%s shift_id=%s", current_location, selected_id)
        previous = db.scalar(
            select(WorkReport)
            .join(TimeRecord, WorkReport.time_record_id == TimeRecord.time_record_id)
            .where(
                WorkReport.report_type == "planned",
                WorkReport.guard_shift_id == selected_id,
                WorkReport.time_record_id != time_record_id,
                WorkReport.report_status == "active",
                *WorkReportPlannedLookupService._active(WorkReport),
                previous_location == current_location,
                TimeRecord.checkin.is_not(None),
                TimeRecord.checkin < current_checkin,
            )
            .order_by(TimeRecord.checkin.desc(), WorkReport.work_report_id.desc())
            .limit(1)
        )
        if previous is None:
            return {
                "case": "C",
                "headcounts": [],
                "last_saved": None,
            }
        logger.info("[PlannedLookup] STEP 5B: load sections 1-2 report_id=%s", previous.work_report_id)
        return {
            "case": "B",
            "report": WorkReportPlannedLookupService._form_data(
                db, previous, guard_duty_shift, current=False
            ),
            "last_saved": WorkReportPlannedLookupService._get_last_saved(
                db, current, selected_id
            ),
        }


    @staticmethod
    def get_form_data(
        db: Session, time_record_id: int, guard_duty_shift: GuardDutyShift
    ) -> dict[str, Any]:
        """Keep A/B/C semantics; log the full backend traceback on unexpected 500s."""
        logger.info(
            "[PlannedLookup] START time_record_id=%s guard_duty_shift=%s",
            time_record_id, guard_duty_shift,
        )
        try:
            result = WorkReportPlannedLookupService._get_form_data_impl(
                db=db,
                time_record_id=time_record_id,
                guard_duty_shift=guard_duty_shift,
            )
            logger.info(
                "[PlannedLookup] DONE time_record_id=%s case=%s",
                time_record_id, result.get("case"),
            )
            return result
        except HTTPException as exc:
            # Keep HTTP status unchanged. Log the full traceback if a planned
            # service explicitly raised HTTP 500; other expected errors stay
            # warnings (and are never converted to case C).
            if exc.status_code >= 500:
                logger.exception(
                    "[PlannedLookup] HTTP %s ERROR time_record_id=%s guard_duty_shift=%s: %s",
                    exc.status_code, time_record_id, guard_duty_shift, exc.detail,
                )
            else:
                logger.warning(
                    "[PlannedLookup] HTTP %s for time_record_id=%s: %s",
                    exc.status_code, time_record_id, exc.detail,
                )
            raise
        except Exception:
            # Prints the root cause and full traceback to the Uvicorn terminal.
            # Do not expose database credentials/SQL internals to the browser.
            logger.exception(
                "[PlannedLookup] UNEXPECTED ERROR time_record_id=%s guard_duty_shift=%s",
                time_record_id, guard_duty_shift,
            )
            raise
    # ============================================================
    # Supplemental inspection: read-only lookup for an existing unplanned
    # report. Keep all original planned entry points and A/B/C rules intact.
    # ============================================================

    @staticmethod
    def _supplemental_context(
        db: Session,
        time_record_id: int,
        caller_employee_code: str,
    ) -> tuple[TimeRecord, WorkReport, WorkReportItem | None]:
        # Local import avoids the module-level dependency cycle: the write
        # service imports this lookup service to resolve guard-duty shifts.
        from app.services.work_report import WorkReportService

        # The router MUST supply an authenticated server-side identity.
        current = WorkReportService._authorize_supplemental_record(
            db, time_record_id, caller_employee_code,
        )
        report = WorkReportService.get_work_report_by_time_record_id(
            db=db, time_record_id=time_record_id,
        )
        WorkReportService._validate_supplemental_header(report)

        item_type = db.scalar(select(WorkReportItemType).where(
            WorkReportItemType.work_item_code == "supplemental_inspection",
            *WorkReportPlannedLookupService._active(WorkReportItemType),
        ))
        if item_type is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Supplemental inspection activity type is missing or inactive",
            )
        markers = list(db.scalars(select(WorkReportItem).where(
            WorkReportItem.work_report_id == report.work_report_id,
            WorkReportItem.work_item_type_id == item_type.work_item_type_id,
            WorkReportItem.mark_flag.is_(False),
        )).all())
        if len(markers) > 1 or any(not row.is_active for row in markers):
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Ambiguous or inactive supplemental activity; resolve existing records first",
            )

        # Only a committed supplemental save assigns both a guard shift and
        # an active marker. Ordinary unplanned updates and legacy activity
        # rows alone must not turn an unedited header into Case A.
        if report.guard_shift_id is None:
            existing_item = db.scalar(select(
                WorkReportPlanItem.work_report_plan_item_id
            ).where(
                WorkReportPlanItem.work_report_id == report.work_report_id,
                WorkReportPlanItem.mark_flag.is_(False),
            ).limit(1))
            if existing_item is not None:
                WorkReportPlannedLookupService._error(
                    status.HTTP_409_CONFLICT,
                    "Unassigned supplemental report already contains section data",
                )
            # Match the first-save guard in the write service. Never treat an
            # existing unplanned note as a supplemental headcount note.
            if str(report.additional_note or "").strip():
                WorkReportPlannedLookupService._error(
                    status.HTTP_409_CONFLICT,
                    "Existing unplanned additional note must be reviewed before the first supplemental save",
                )
            return current, report, None

        if not markers:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Saved supplemental inspection is missing its activity marker",
            )
        return current, report, markers[0]

    @staticmethod
    def get_supplemental_saved_guard_shift(
        db: Session,
        time_record_id: int,
        *,
        caller_employee_code: str,
    ) -> GuardDutyShift | None:
        """Read the saved supplemental shift, or None before its first save."""
        _, report, marker = WorkReportPlannedLookupService._supplemental_context(
            db, time_record_id, caller_employee_code,
        )
        if marker is None:
            return None
        shift = db.scalar(select(Shift).where(Shift.shift_id == report.guard_shift_id))
        kind = WorkReportPlannedLookupService._classify_shift(shift) if shift else None
        if kind is None:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Saved guard duty shift cannot be identified from shift labels",
            )
        return kind

    @staticmethod
    def _supplemental_last_saved(
        db: Session, marker: WorkReportItem,
    ) -> dict[str, str | None]:
        # The write service explicitly updates this marker on a supplemental
        # save/shift correction. The shared header's updated_at/updated_by
        # may instead describe an ordinary unplanned activity or signature.
        saved_at = marker.updated_at or marker.created_at
        saved_by_code = str(marker.updated_by or marker.created_by or "").strip()
        if not isinstance(saved_at, datetime) or not saved_by_code:
            WorkReportPlannedLookupService._error(
                status.HTTP_409_CONFLICT,
                "Saved supplemental inspection has invalid audit metadata",
            )
        bangkok = ZoneInfo("Asia/Bangkok")
        saved_at = (
            saved_at.replace(tzinfo=bangkok)
            if saved_at.tzinfo is None else saved_at.astimezone(bangkok)
        )
        employee = db.execute(select(
            Employees.first_name, Employees.last_name,
        ).where(Employees.employee_code == saved_by_code)).first()
        saved_by_name = None
        if employee is not None:
            saved_by_name = " ".join(
                part for part in (
                    str(employee.first_name or "").strip(),
                    str(employee.last_name or "").strip(),
                ) if part
            ) or None
        return {
            "saved_at": saved_at.isoformat(timespec="seconds"),
            "saved_by_code": saved_by_code,
            "saved_by_name": saved_by_name,
        }

    @staticmethod
    def get_supplemental_form_data(
        db: Session,
        time_record_id: int,
        guard_duty_shift: GuardDutyShift,
        *,
        caller_employee_code: str,
    ) -> dict[str, Any]:
        """A: this supplemental save; B: earlier planned template; C: empty.

        B intentionally reads planned history only, for the same location and
        guard-duty shift. Prior supplemental reports do not become templates.
        No writes, new report headers, assignment rows or document numbers.
        """
        try:
            if guard_duty_shift not in ("day", "night"):
                WorkReportPlannedLookupService._error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "guard_duty_shift must be day or night",
                )
            current, report, marker = WorkReportPlannedLookupService._supplemental_context(
                db, time_record_id, caller_employee_code,
            )
            selected_id = WorkReportPlannedLookupService._get_guard_shift_id(
                db, guard_duty_shift,
            )
            if marker is not None and report.guard_shift_id == selected_id:
                data = WorkReportPlannedLookupService._form_data(
                    db, report, guard_duty_shift, current=True,
                )
                # Supplemental notes use the same report-level column as
                # planned saves, not the activity marker's work_item_detail.
                data["headcountNote"] = report.additional_note or ""
                return {
                    "case": "A",
                    "report": data,
                    "last_saved": WorkReportPlannedLookupService._supplemental_last_saved(
                        db, marker,
                    ),
                }

            # An existing save for the other shift stays untouched. Allow
            # read-only B/C lookup; the write service prevents saving another
            # shift to this time_record_id without an explicit correction.
            location_id = WorkReportPlannedLookupService._location_id(current)
            previous_location = func.coalesce(
                TimeRecord.checkin_location_id, TimeRecord.checkout_location_id,
            )
            recorded_item_exists = select(
                WorkReportPlanItem.work_report_plan_item_id
            ).where(
                WorkReportPlanItem.work_report_id == WorkReport.work_report_id,
            ).exists()
            previous = db.scalar(select(WorkReport).join(
                TimeRecord, WorkReport.time_record_id == TimeRecord.time_record_id,
            ).where(
                WorkReport.report_type == "planned",
                WorkReport.guard_shift_id == selected_id,
                WorkReport.time_record_id != time_record_id,
                WorkReport.report_status == "active",
                *WorkReportPlannedLookupService._active(WorkReport),
                previous_location == location_id,
                TimeRecord.checkin.is_not(None),
                TimeRecord.checkin < current.checkin,
                # Skip automatically created headers with no actual save.
                or_(
                    recorded_item_exists,
                    WorkReport.updated_by.is_not(None),
                    func.length(func.trim(func.coalesce(WorkReport.additional_note, ""))) > 0,
                ),
            ).order_by(
                TimeRecord.checkin.desc(), WorkReport.work_report_id.desc(),
            ).limit(1))
            if previous is None:
                return {"case": "C", "headcounts": [], "last_saved": None}
            return {
                "case": "B",
                "report": WorkReportPlannedLookupService._form_data(
                    db, previous, guard_duty_shift, current=False,
                ),
                "last_saved": WorkReportPlannedLookupService._get_last_saved(
                    db, current, selected_id,
                ),
            }
        except HTTPException as exc:
            if exc.status_code >= 500:
                logger.exception("[SupplementalLookup] HTTP %s time_record_id=%s shift=%s",
                                 exc.status_code, time_record_id, guard_duty_shift)
            else:
                logger.warning("[SupplementalLookup] HTTP %s time_record_id=%s: %s",
                               exc.status_code, time_record_id, exc.detail)
            raise
        except Exception:
            logger.exception("[SupplementalLookup] UNEXPECTED ERROR time_record_id=%s shift=%s",
                             time_record_id, guard_duty_shift)
            raise
