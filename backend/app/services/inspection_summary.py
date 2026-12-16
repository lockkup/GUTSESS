# backend/app/services/inspection_summary.py
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from typing import Iterable

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.schemas.inspection_summary import (
    InspectionSummaryDay,
    InspectionSummaryEvent,
    InspectionSummaryFilterOption,
    InspectionSummaryFilterOptionsResponse,
    InspectionSummaryRulePeriod,
    InspectionSummaryUnitOption,
    InspectionSummaryResponse,
    InspectionSummaryRow,
)


# ============================================================
# Inspection Summary (MO-AO-F008)
#
# Read-only service: ไม่สร้าง / แก้ไข Assignment หรือ Report
# ใช้ vw_inspection_summary สำหรับ Assignment; ตารางอื่นยังดึงตามเดิม
# ============================================================


INSPECTION_FREQUENCY_LABELS: dict[str, str] = {
    "DAILY": "ตรวจทุกวัน",
    "WEEKLY": "1 สัปดาห์",
    "FLEXIBLE_7": "ภายในช่วง 7 วัน",
    "FLEXIBLE_15": "ภายในช่วง 15 วัน",
    "FLEXIBLE_MONTHLY": "ภายใน 1-สิ้นเดือน",
    "FLEXIBLE_N": "กำหนดได้เอง",
    "SPLIT_MONTH": "1-15 และ16-สิ้นเดือน",
    "SPLIT_MONTH_WEEKDAY": "1-15 และ16-สิ้นเดือน ตามวันที่กำหนด",
    "EXACT_7": "วันที่เริ่มนับไป 7 วัน",
    "EXACT_15": "วันที่เริ่มนับไป 15 วัน",
    "EXACT_MONTHLY": "วันที่เริ่มจนถึงสิ้นเดือน",
}

# Python date.weekday(): 0 = Monday, 6 = Sunday.
_THAI_WEEKDAYS: dict[int, str] = {
    0: "จันทร์",
    1: "อังคาร",
    2: "พุธ",
    3: "พฤหัสบดี",
    4: "ศุกร์",
    5: "เสาร์",
    6: "อาทิตย์",
}
_SHIFT_LABELS: dict[int, str] = {1: "กลางวัน", 2: "กลางคืน"}
_WEEKDAY_MODES = frozenset({"WEEKLY", "SPLIT_MONTH_WEEKDAY"})


def _clean(value: object) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _as_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _as_datetime(value: datetime | str | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace(" ", "T", 1))


def _month_bounds(year: int, month: int) -> tuple[date, date, date]:
    first_day = date(year, month, 1)
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    return first_day, last_day, last_day + timedelta(days=1)


def _completed_report_date(
    *,
    planned_date: date,
    started_at: datetime | None,
) -> date | None:
    """Return the Assignment business workday for the summary grid.

    Align with Patrol Report PDF: a completed visit belongs to the
    Assignment's work_date, even when its actual check-in is after midnight.
    Keep event.actual_date and the recorded timestamps unchanged.
    """
    return planned_date if started_at is not None else None


def _frequency(
    inspection_mode: str | None,
    plan_days: set[int],
) -> tuple[str, str]:
    """Label of the inspection cycle, not the number of visits per day."""
    mode = (inspection_mode or "").strip().upper()
    if mode in INSPECTION_FREQUENCY_LABELS:
        return INSPECTION_FREQUENCY_LABELS[mode], "inspection_mode"

    # Legacy schedule items may exist without a Rule Set.
    if plan_days:
        label = "/".join(str(day) for day in sorted(plan_days))
        return f"{label} วัน", "schedule_item.plan_day (legacy)"

    return "-", "unavailable"


def _mode_on_date(
    periods: list[InspectionSummaryRulePeriod],
    target: date,
) -> str | None:
    """Resolve inspection mode using the effective Rule Set."""
    period = _period_for_date(periods, target)
    return period.inspection_mode if period is not None else None



def _month_frequency(
    periods: list[InspectionSummaryRulePeriod],
    first_day: date,
    last_day: date,
    fallback_mode: str | None,
    legacy_plan_days: set[int],
) -> tuple[str, str]:
    """แสดงการเปลี่ยนกฎกลางเดือนโดยไม่ใช้กฎล่าสุดย้อนหลังทั้งเดือน"""
    modes: list[str] = []
    current = first_day
    while current <= last_day:
        mode = _mode_on_date(periods, current)
        if mode and (not modes or modes[-1] != mode):
            modes.append(mode)
        current += timedelta(days=1)

    if len(modes) >= 2:
        labels = [INSPECTION_FREQUENCY_LABELS.get(mode, mode) for mode in modes]
        return " → ".join(labels), "inspection_mode_history"
    if modes:
        return _frequency(modes[-1], legacy_plan_days)
    return _frequency(fallback_mode, legacy_plan_days)


def _period_for_date(
    periods: list[InspectionSummaryRulePeriod],
    target: date,
) -> InspectionSummaryRulePeriod | None:
    """Resolve the effective Rule Set; prefer newer versions on overlap."""
    applicable = [
        period
        for period in periods
        if period.effective_from <= target
        and (period.effective_to is None or target <= period.effective_to)
    ]
    return max(
        applicable,
        key=lambda period: (
            period.version_no, period.effective_from, period.rule_set_id,
        ),
        default=None,
    )


def _requires_call_in_month(
    periods: list[InspectionSummaryRulePeriod],
    call_required_rule_set_ids: set[int],
    first_day: date,
    last_day: date,
) -> bool:
    """Report call requirements only from Rule Sets effective on a report day."""
    current = first_day
    while current <= last_day:
        period = _period_for_date(periods, current)
        if period is not None and period.rule_set_id in call_required_rule_set_ids:
            return True
        current += timedelta(days=1)
    return False


def _is_effective_plan_assignment(
    periods: list[InspectionSummaryRulePeriod],
    planned_date: date,
    linked_rule_set_id: int | None,
    assignment_mode: str | None,
    first_day: date,
) -> bool:
    """Cut off superseded plans on the effective date of a new Rule Set.

    This is a *reporting-only* check. It does not cancel or edit any Assignment.
    A historical date without a surviving Rule Set is treated as legacy data.
    When a new Rule Set takes effect within the report month, an unlinked
    Assignment after that change cannot be confirmed as part of the new plan.
    """
    active_period = _period_for_date(periods, planned_date)
    if active_period is None:
        # Before the earliest surviving Rule Set, preserve legacy history.
        # A gap after a known Rule Set expires is not a valid planned period.
        return not any(period.effective_from <= planned_date for period in periods)

    if linked_rule_set_id is not None:
        return linked_rule_set_id == active_period.rule_set_id

    # For older assignments without a Rule Set foreign key, mode is the
    # strongest evidence still available.
    normalized_mode = (assignment_mode or "").strip().upper()
    if normalized_mode and normalized_mode != active_period.inspection_mode:
        return False

    # Once a Rule Set is edited during the month, do not accidentally carry
    # unlinked pending plans from the old version into the new effective range.
    changed_during_month = any(
        first_day < period.effective_from <= planned_date
        for period in periods
    )
    return not changed_during_month


def _weekday_name_list(days: set[int]) -> str:
    return "/".join(
        _THAI_WEEKDAYS[weekday]
        for weekday in sorted(days)
        if weekday in _THAI_WEEKDAYS
    )


def _weekday_frequency_lines(
    mode: str,
    planned_events: list[InspectionSummaryEvent],
) -> list[str]:
    """Summarize WEEKLY weekday choices evidenced by scheduled Assignments.

    Do not infer a configured weekday from a completed visit, or from
    absent / ungenerated Assignment rows. The actual Rule configuration
    remains the authoritative source when it is available.
    """
    lines: list[str] = []
    if mode == "WEEKLY":
        for shift_id, shift_name in _SHIFT_LABELS.items():
            weekdays = {
                event.planned_date.weekday()
                for event in planned_events
                if event.shift_id == shift_id
            }
            if weekdays:
                lines.append(f"{shift_name} : {_weekday_name_list(weekdays)}")
    elif mode == "SPLIT_MONTH_WEEKDAY":
        for half, label in ((1, "1–15"), (2, "16–สิ้นเดือน")):
            for shift_id, shift_name in _SHIFT_LABELS.items():
                weekdays = {
                    event.planned_date.weekday()
                    for event in planned_events
                    if event.shift_id == shift_id
                    and (1 if event.planned_date.day <= 15 else 2) == half
                }
                if weekdays:
                    lines.append(
                        f"{shift_name} ({label}) : {_weekday_name_list(weekdays)}"
                    )
    return lines


def _format_frequency_with_weekdays(
    row: InspectionSummaryRow,
    first_day: date,
    last_day: date,
    effective_plan_assignment_ids: set[int],
) -> str:
    """Show a month containing one or multiple rules with chosen weekdays.

    Uses planned_date of generated Assignments tied to that Rule Set.
    It does not silently create missing plan dates or alter statistics.
    """
    periods = row.rule_periods
    if not periods:
        return row.frequency

    # Split at each effective Rule Set change, including a WEEKLY->WEEKLY
    # revision with different selected weekdays.
    segments: list[tuple[InspectionSummaryRulePeriod, date, date]] = []
    cursor = first_day
    while cursor <= last_day:
        period = _period_for_date(periods, cursor)
        if period is not None:
            if segments and segments[-1][0].rule_set_id == period.rule_set_id and segments[-1][2] + timedelta(days=1) == cursor:
                prior, started, _ = segments[-1]
                segments[-1] = (prior, started, cursor)
            else:
                segments.append((period, cursor, cursor))
        cursor += timedelta(days=1)

    if not segments:
        return row.frequency

    show_ranges = len(segments) > 1
    chunks: list[str] = []
    observed_weekdays_by_segment: list[
        tuple[InspectionSummaryRulePeriod, date, date, tuple[str, ...]]
    ] = []
    for period, started, ended in segments:
        mode = period.inspection_mode.strip().upper()
        label = INSPECTION_FREQUENCY_LABELS.get(mode, mode)
        if show_ranges:
            label += f" ({started.day}–{ended.day})"
        lines = [label]
        weekday_lines: list[str] = []
        if mode in _WEEKDAY_MODES:
            matched: list[InspectionSummaryEvent] = []
            for event in row.events:
                # Actual visits from superseded plans remain in events, but
                # must not be used to infer the new Rule Set's chosen weekdays.
                if event.assignment_id not in effective_plan_assignment_ids:
                    continue
                if event.status == "cancelled":
                    continue
                if not (started <= event.planned_date <= ended):
                    continue
                if event.schedule_rule_set_id is not None:
                    if event.schedule_rule_set_id != period.rule_set_id:
                        continue
                elif (event.inspection_mode or "").strip().upper() != mode:
                    continue
                matched.append(event)
            weekday_lines = _weekday_frequency_lines(mode, matched)
            lines.extend(weekday_lines)
        observed_weekdays_by_segment.append(
            (period, started, ended, tuple(weekday_lines))
        )
        chunks.append("\n".join(lines))

    # For modes that define inspection weekdays, compare the actual planned
    # weekday/shift pattern, not the Rule Set version number. This includes
    # WEEKLY and SPLIT_MONTH_WEEKDAY (and any future _WEEKDAY_MODES).
    # A version without effective scheduled Assignments does not establish
    # a weekday change, so avoid showing a separate empty version heading.
    # Rule Set history and statistics remain unchanged.
    if all(
        period.inspection_mode.strip().upper() in _WEEKDAY_MODES
        for period, _, _, _ in observed_weekdays_by_segment
    ):
        # SPLIT_MONTH_WEEKDAY may be split across two halves of the month.
        # Compare shift + weekday, not the half label alone; otherwise a
        # Rule Set version starting on day 16 looks like a changed schedule.
        patterns: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []
        for period, _, _, weekday_lines in observed_weekdays_by_segment:
            if not weekday_lines:
                continue
            mode = period.inspection_mode.strip().upper()
            signature_parts: set[str] = set()
            for line in weekday_lines:
                shift_part, weekday_part = line.split(" : ", 1)
                shift_part = shift_part.split(" (")[0]
                signature_parts.add(f"{shift_part} : {weekday_part}")
            signature = tuple(sorted(signature_parts))

            if patterns and patterns[-1][0] == mode and patterns[-1][1] == signature:
                prior_mode, prior_signature, prior_lines = patterns[-1]
                # Retain each half's confirmed weekday wording when two
                # consecutive versions have the same day/shift pattern.
                merged_lines = tuple(dict.fromkeys((*prior_lines, *weekday_lines)))
                patterns[-1] = (prior_mode, prior_signature, merged_lines)
            else:
                patterns.append((mode, signature, weekday_lines))

        if len(patterns) == 1:
            mode, _, weekdays = patterns[0]
            return "\n".join([INSPECTION_FREQUENCY_LABELS.get(mode, mode), *weekdays])

        if len(patterns) >= 2:
            lines: list[str] = []
            for index, (mode, _, weekdays) in enumerate(patterns):
                base_label = INSPECTION_FREQUENCY_LABELS.get(mode, mode)
                if index == len(patterns) - 1:
                    label = f"{base_label} (ปัจจุบัน)"
                elif index == len(patterns) - 2:
                    label = f"{base_label} (รอบก่อน)"
                else:
                    label = f"{base_label} (รอบก่อน {len(patterns) - 1 - index})"
                lines.extend([label, *weekdays])
            return "\n".join(lines)

    # Preserve date-scoped history for modes without configured weekdays,
    # or when no usable planned weekday evidence is present.
    return "\n".join(chunks)


def _load_latest_assignment_calls(
    db: Session,
    assignment_ids: Iterable[int],
) -> dict[int, tuple[int, datetime]]:
    """Read the latest active, non-deleted call per Assignment in batches."""
    ids = sorted(set(assignment_ids))
    latest: dict[int, tuple[int, datetime]] = {}
    if not ids:
        return latest

    stmt = text(
        """
        SELECT assignment_id, call_status, call_datetime
        FROM checkpoint_assignment_call
        WHERE assignment_id IN :assignment_ids
          AND is_active = 1
          AND mark_flag = 0
        ORDER BY assignment_id, call_datetime DESC, assignment_call_id DESC
        """
    ).bindparams(bindparam("assignment_ids", expanding=True))
    for offset in range(0, len(ids), 1000):
        call_rows = db.execute(
            stmt, {"assignment_ids": ids[offset:offset + 1000]}
        ).mappings().all()
        for call in call_rows:
            assignment_id = int(call["assignment_id"])
            if assignment_id not in latest:
                latest[assignment_id] = (
                    int(call["call_status"]),
                    _as_datetime(call["call_datetime"]),
                )
    return latest


def _load_other_inspection_counts(
    db: Session,
    reports: dict[int, InspectionSummaryRow],
    first_day: date,
    next_month: date,
) -> None:
    """Attach distinct visit records from follow-up/assigned visits to daily cells.

    Use the View's business workday and resolved shift. Resolve the historical
    route-site link with the same ordering and effective dates as the View;
    never duplicate a visit across overlapping route-site rows or pages.
    Count each time_record_id once, including repeated visits by the same worker.
    Completed and check-in-only visits are counted separately; a completed
    visit takes precedence only for the same time_record_id.
    """
    if not reports:
        return

    stmt = text(
        """
        SELECT
            rsl.route_site_location_id,
            v.workday,
            v.shift_id,
            COUNT(DISTINCT v.time_record_id) AS visit_count,
            COUNT(DISTINCT CASE
                WHEN v.completed_datetime IS NOT NULL
                THEN v.time_record_id
            END) AS completed_count
        FROM vw_checkin_unplanned AS v
        JOIN route_site_location AS rsl
          ON rsl.route_site_location_id = (
              SELECT x.route_site_location_id
              FROM route_site_location AS x
              WHERE x.location_id = v.location_id
                AND COALESCE(x.mark_flag, 0) = 0
                AND (COALESCE(x.is_active, 1) = 1 OR x.effective_to IS NOT NULL)
                AND x.effective_from <= v.workday
                AND (x.effective_to IS NULL OR x.effective_to >= v.workday)
              ORDER BY x.effective_from DESC, x.route_site_location_id DESC
              LIMIT 1
          )
        WHERE v.location_id IN :location_ids
          AND rsl.route_site_location_id IN :route_ids
          AND v.workday >= :first_day
          AND v.workday < :next_month
          AND v.shift_id IN (1, 2)
          AND v.started_datetime IS NOT NULL
          AND NULLIF(TRIM(v.employee_code), '') IS NOT NULL
        GROUP BY rsl.route_site_location_id, v.workday, v.shift_id
        """
    ).bindparams(
        bindparam("location_ids", expanding=True),
        bindparam("route_ids", expanding=True),
    )
    counts = db.execute(
        stmt,
        {
            "location_ids": sorted({row.location_id for row in reports.values()}),
            "route_ids": sorted(reports),
            "first_day": first_day,
            "next_month": next_month,
        },
    ).mappings().all()

    for item in counts:
        report_row = reports.get(int(item["route_site_location_id"]))
        if report_row is None:
            continue
        workday = _as_date(item["workday"])
        if not first_day <= workday < next_month:
            continue
        daily = report_row.days[workday.day - 1]
        completed = int(item["completed_count"] or 0)
        checkin_only = int(item["visit_count"] or 0) - completed
        if int(item["shift_id"]) == 1:
            daily.other_day_completed = completed
            daily.other_day_checkin = checkin_only
        elif int(item["shift_id"]) == 2:
            daily.other_night_completed = completed
            daily.other_night_checkin = checkin_only


class InspectionSummaryService:
    """Read-only monthly inspection summary for on-screen and PDF consumers."""

    # ============================================================
    # Filter Options - ภาค / เขต / เส้นทาง / หน่วยงาน
    # ============================================================

    @staticmethod
    def get_filter_options(
        db: Session,
    ) -> InspectionSummaryFilterOptionsResponse:
        stmt = text(
            """
            SELECT DISTINCT
                dep.department_id,
                dep.department_name,
                d.division_id,
                d.division_name,
                r.route_id,
                r.route_name,
                sl.location_id,
                sl.contract_code,
                sl.location_name
            FROM route_site_location AS rsl
            JOIN site_location AS sl
              ON sl.location_id = rsl.location_id
            JOIN divisions AS d
              ON d.division_id = rsl.division_id
            JOIN departments AS dep
              ON dep.department_id = d.department_id
            JOIN routes AS r
              ON r.route_id = rsl.routes_id
            WHERE rsl.mark_flag = 0
              AND sl.mark_flag = 0
            ORDER BY
                dep.department_name,
                d.division_name,
                r.route_name,
                sl.location_name,
                sl.contract_code
            """
        )
        raw_rows = db.execute(stmt).mappings().all()

        departments: dict[int, InspectionSummaryFilterOption] = {}
        divisions: dict[int, InspectionSummaryFilterOption] = {}
        # A route can belong to several division associations in rsl.
        # Deduplicating by route_id alone discards all but the last division.
        routes: dict[tuple[int, int, int], InspectionSummaryFilterOption] = {}
        units: dict[tuple[int, int, int, int], InspectionSummaryUnitOption] = {}

        for item in raw_rows:
            department_id = int(item["department_id"])
            division_id = int(item["division_id"])
            route_id = int(item["route_id"])

            departments[department_id] = InspectionSummaryFilterOption(
                id=department_id,
                name=str(item["department_name"]),
            )
            divisions[division_id] = InspectionSummaryFilterOption(
                id=division_id,
                name=str(item["division_name"]),
                department_id=department_id,
            )
            routes[(department_id, division_id, route_id)] = InspectionSummaryFilterOption(
                id=route_id,
                name=str(item["route_name"]),
                department_id=department_id,
                division_id=division_id,
            )

            # Show only units with a usable contract code in the code selector.
            contract_code = _clean(item["contract_code"])
            if contract_code:
                location_id = int(item["location_id"])
                units[(department_id, division_id, route_id, location_id)] = (
                    InspectionSummaryUnitOption(
                        id=location_id,
                        contract_code=contract_code,
                        name=str(item["location_name"]),
                        department_id=department_id,
                        division_id=division_id,
                        route_id=route_id,
                    )
                )

        return InspectionSummaryFilterOptionsResponse(
            departments=list(departments.values()),
            divisions=list(divisions.values()),
            routes=list(routes.values()),
            units=list(units.values()),
        )

    # ============================================================
    # Monthly Report - MO-AO-F008
    # ============================================================

    @staticmethod
    def get_monthly_report(
        *,
        db: Session,
        month: int,
        year: int,
        department_id: int | None = None,
        division_id: int | None = None,
        route_id: int | None = None,
        contract_code: str | None = None,
        page: int = 1,
        page_size: int = 30,
        include_other: bool = False,
    ) -> InspectionSummaryResponse:
        first_day, last_day, next_month = _month_bounds(year, month)
        days_in_month = calendar.monthrange(year, month)[1]

        # คัดเฉพาะหน่วยงานที่มีช่วงเวลาผูกเส้นทางทับเดือนรายงาน
        # เงื่อนไข SQL เป็นค่าคงที่ทั้งหมด; ข้อมูลจากผู้ใช้เป็น bind params
        conditions = [
            "rsl.mark_flag = 0",
            "sl.mark_flag = 0",
            "rsl.effective_from <= :last_day",
            "(rsl.effective_to IS NULL OR rsl.effective_to >= :first_day)",
            "sl.effective_from <= :last_day",
            "(sl.effective_to IS NULL OR sl.effective_to >= :first_day)",
        ]
        params: dict[str, object] = {
            "first_day": first_day,
            "last_day": last_day,
        }

        if department_id is not None:
            conditions.append("d.department_id = :department_id")
            params["department_id"] = department_id
        if division_id is not None:
            conditions.append("rsl.division_id = :division_id")
            params["division_id"] = division_id
        if route_id is not None:
            conditions.append("rsl.routes_id = :route_id")
            params["route_id"] = route_id
        if _clean(contract_code):
            conditions.append("sl.contract_code LIKE :contract_code")
            params["contract_code"] = f"%{contract_code.strip()}%"

        from_where = (
            """
            FROM route_site_location AS rsl
            JOIN site_location AS sl
              ON sl.location_id = rsl.location_id
            JOIN divisions AS d
              ON d.division_id = rsl.division_id
            JOIN routes AS r
              ON r.route_id = rsl.routes_id
            WHERE
            """
            + " AND ".join(conditions)
        )

        total = int(
            db.scalar(text("SELECT COUNT(*) " + from_where), params) or 0
        )
        total_pages = (total + page_size - 1) // page_size

        site_stmt = text(
            """
            SELECT
                rsl.route_site_location_id,
                sl.location_id,
                sl.contract_code,
                sl.location_name,
                sl.supervisor,
                sl.telephone,
                sl.liability_amount,
                sl.location_detail,
                sl.effective_from,
                d.department_id,
                rsl.division_id,
                rsl.routes_id AS route_id
            """
            + from_where
            + """
            ORDER BY
                sl.contract_code,
                sl.location_name,
                rsl.route_site_location_id
            LIMIT :limit_rows OFFSET :skip_rows
            """
        )
        sites = db.execute(
            site_stmt,
            {
                **params,
                "limit_rows": page_size,
                "skip_rows": (page - 1) * page_size,
            },
        ).mappings().all()

        if not sites:
            return InspectionSummaryResponse(
                month=month,
                year=year,
                days_in_month=days_in_month,
                total=total,
                page=page,
                page_size=page_size,
                total_pages=total_pages,
                rows=[],
            )

        route_site_location_ids = [
            int(site["route_site_location_id"]) for site in sites
        ]
        route_ids_param = bindparam("route_ids", expanding=True)

        # ============================================================
        # Rule Set - ประวัติช่วงวันที่มีผลในเดือนรายงาน
        #
        # รวมกฎรุ่นเก่าที่ mark_flag เปลี่ยนแล้วด้วย เพื่อรายงานย้อนหลัง
        # ไม่ JOIN Rule หลายรายการเข้ากับ Assignment เพื่อกันแถวซ้ำ
        # ============================================================

        rule_set_stmt = text(
            """
            SELECT
                rs.route_site_location_id,
                rs.rule_set_id,
                rs.version_no,
                rs.effective_from,
                rs.effective_to,
                rs.inspection_mode,
                EXISTS (
                    SELECT 1
                    FROM checkpoint_schedule_rule AS sr
                    WHERE sr.rule_set_id = rs.rule_set_id
                      AND sr.require_call = 1
                      AND sr.is_active = 1
                      AND sr.mark_flag = 0
                ) AS requires_call
            FROM checkpoint_schedule_rule_set AS rs
            WHERE rs.route_site_location_id IN :route_ids
              AND rs.effective_from <= :last_day
              AND (rs.effective_to IS NULL OR rs.effective_to >= :first_day)
            ORDER BY
                rs.route_site_location_id,
                rs.effective_from DESC,
                rs.version_no DESC,
                rs.rule_set_id DESC
            """
        ).bindparams(route_ids_param)
        rule_sets = db.execute(
            rule_set_stmt,
            {
                "route_ids": route_site_location_ids,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().all()

        rule_periods_by_site: dict[int, list[InspectionSummaryRulePeriod]] = {
            site_id: [] for site_id in route_site_location_ids
        }
        call_required_rule_set_ids = {
            int(item["rule_set_id"])
            for item in rule_sets
            if int(item["requires_call"]) == 1
        }
        for item in rule_sets:
            site_id = int(item["route_site_location_id"])
            rule_periods_by_site[site_id].append(
                InspectionSummaryRulePeriod(
                    rule_set_id=int(item["rule_set_id"]),
                    inspection_mode=str(item["inspection_mode"]).strip().upper(),
                    effective_from=_as_date(item["effective_from"]),
                    effective_to=(
                        _as_date(item["effective_to"])
                        if item["effective_to"] is not None else None
                    ),
                    version_no=int(item["version_no"] or 0),
                )
            )

        # ============================================================
        # Legacy schedule - ใช้ plan_day เมื่อไม่มี Rule Set
        # ============================================================

        plan_stmt = text(
            """
            SELECT route_site_location_id, shift_id, plan_day
            FROM checkpoint_schedule_item
            WHERE route_site_location_id IN :route_ids
              AND mark_flag = 0
            """
        ).bindparams(route_ids_param)
        plan_rows = db.execute(
            plan_stmt,
            {"route_ids": route_site_location_ids},
        ).mappings().all()

        plan_days: dict[int, set[int]] = {
            route_id: set() for route_id in route_site_location_ids
        }
        for item in plan_rows:
            route_id_value = int(item["route_site_location_id"])
            plan_days[route_id_value].add(int(item["plan_day"]))

        # ============================================================
        # Assignment + Time Record + Planned Work Report
        #
        # หนึ่งแถวต่อ Assignment: work_report มี UNIQUE(time_record_id)
        # work_date ใช้นับแผนและผลตรวจตามวันที่รอบงาน (แบบ PDF)
        # started_at ใช้แสดงวันตรวจจริงใน event.actual_date เท่านั้น
        # ไม่สร้างวันที่ตรวจ 7 วันขึ้นเองจาก WEEKLY
        # ============================================================

        assignment_stmt = text(
            """
            SELECT
                route_site_location_id,
                planned_shift_id,
                assignment_id,
                work_date,
                assignment_status,
                started_at,
                completed_at,
                time_record_id,
                schedule_rule_set_id,
                schedule_rule_run_id,
                run_rule_set_id,
                assignment_inspection_mode,
                rule_run_start_date,
                rule_run_end_date,
                actual_shift_id,
                checkin,
                checkout,
                work_report_id,
                document_no
            FROM vw_inspection_summary
            WHERE route_site_location_id IN :route_ids
              AND (
                  work_date BETWEEN :first_day AND :last_day
                  OR (
                      started_at >= :start_datetime
                      AND started_at < :end_datetime
                  )
              )
            ORDER BY work_date, assignment_id
            """
        ).bindparams(route_ids_param)
        assignments = db.execute(
            assignment_stmt,
            {
                "route_ids": route_site_location_ids,
                "first_day": first_day,
                "last_day": last_day,
                "start_datetime": datetime.combine(first_day, time.min),
                "end_datetime": datetime.combine(next_month, time.min),
            },
        ).mappings().all()

        # Read calls separately: never multiply rows in vw_inspection_summary.
        latest_calls = _load_latest_assignment_calls(
            db, (int(item["assignment_id"]) for item in assignments)
        )

        # ============================================================
        # เตรียมแถวรายงานตามหน่วยงาน
        # ============================================================

        reports: dict[int, InspectionSummaryRow] = {}
        for site in sites:
            route_site_location_id = int(site["route_site_location_id"])
            site_rule_periods = rule_periods_by_site[route_site_location_id]
            inspection_mode = _mode_on_date(site_rule_periods, last_day)
            frequency, frequency_source = _month_frequency(
                site_rule_periods,
                first_day,
                last_day,
                inspection_mode,
                plan_days[route_site_location_id],
            )

            reports[route_site_location_id] = InspectionSummaryRow(
                route_site_location_id=route_site_location_id,
                location_id=int(site["location_id"]),
                contract_code=_clean(site["contract_code"]),
                location_name=str(site["location_name"]),
                department_id=int(site["department_id"]),
                division_id=int(site["division_id"]),
                route_id=int(site["route_id"]),
                supervisor=_clean(site["supervisor"]),
                telephone=_clean(site["telephone"]),
                liability_amount=_clean(site["liability_amount"]),
                location_detail=_clean(site["location_detail"]),
                effective_from=_as_date(site["effective_from"]),
                inspection_mode=inspection_mode,
                frequency=frequency,
                frequency_source=frequency_source,
                rule_periods=site_rule_periods,
                requires_call=_requires_call_in_month(
                    site_rule_periods,
                    call_required_rule_set_ids,
                    first_day,
                    last_day,
                ),
                days=[
                    InspectionSummaryDay(day=day)
                    for day in range(1, days_in_month + 1)
                ],
                events=[],
            )

        # ============================================================
        # ลงผลตรวจรายวัน - แยกกะกลางวันและกลางคืน
        # ============================================================
        # เก็บ ID ของแผนที่ยังมีผลตาม Rule Set แต่ละช่วง เพื่อนำไปใช้
        # แสดงวันประจำสัปดาห์ โดยไม่เอาแผนเก่าหลัง Cut-off มาปะปน
        effective_plan_ids_by_site: dict[int, set[int]] = {
            site_id: set() for site_id in route_site_location_ids
        }
        # SPLIT_MONTH: นับจำนวนรอบที่ต้องตรวจแยกตาม Rule Set / ครึ่งเดือน / ผลัด
        # ไม่ใช้จำนวน Assignment รายวันเป็นยอด "จุดต้องตรวจ" ของรอบนี้
        split_month_cycles_by_site: dict[int, set[tuple[int, int, int]]] = {
            site_id: set() for site_id in route_site_location_ids
        }
        # FLEXIBLE_15: นับจำนวนรอบตรวจในเดือนตามครึ่งเดือนและผลัด
        # ช่วงวันที่ 16–สิ้นเดือนรวมวันเศษ ไม่เพิ่มรอบที่สามในเดือน 31 วัน
        flexible_15_cycles_by_site: dict[int, set[tuple[int, int, int]]] = {
            site_id: set() for site_id in route_site_location_ids
        }
        # FLEXIBLE_MONTHLY: หนึ่งรอบต่อผลัดต่อเดือน ไม่ใช่หนึ่งรอบต่อวัน
        # นับเฉพาะ Assignment ที่มีผลจริง และไม่นับผลัดเดิมซ้ำเมื่อเปลี่ยน Rule Set
        flexible_monthly_shifts_by_site: dict[int, set[int]] = {
            site_id: set() for site_id in route_site_location_ids
        }

        for item in assignments:
            route_site_location_id = int(item["route_site_location_id"])
            report_row = reports.get(route_site_location_id)
            if report_row is None:
                continue

            planned_date = _as_date(item["work_date"])
            started_at = _as_datetime(item["started_at"])
            completed_at = _as_datetime(item["completed_at"])
            actual_date = started_at.date() if started_at else None

            planned_shift_id = int(item["planned_shift_id"])
            actual_shift_id = (
                int(item["actual_shift_id"])
                if item["actual_shift_id"] is not None
                else None
            )
            assignment_status = str(item["assignment_status"])
            time_record_id = (
                int(item["time_record_id"])
                if item["time_record_id"] is not None
                else None
            )
            work_report_id = (
                int(item["work_report_id"])
                if item["work_report_id"] is not None
                else None
            )

            # ถ้า Assignment ไม่มี FK ไป Rule Set ให้ย้อนจาก Rule Run ก่อน
            # และค่อย fallback ตาม effective date ของแผนจริง
            assignment_mode = _clean(item["assignment_inspection_mode"])
            if assignment_mode is None:
                assignment_mode = _mode_on_date(report_row.rule_periods, planned_date)
            if assignment_mode is not None:
                assignment_mode = assignment_mode.upper()

            # Prefer the explicit Rule Set FK; fall back to the Rule Run's
            # Rule Set FK, so older assignments can still be matched.
            linked_rule_set_id = (
                int(item["schedule_rule_set_id"])
                if item["schedule_rule_set_id"] is not None
                else (
                    int(item["run_rule_set_id"])
                    if item["run_rule_set_id"] is not None
                    else None
                )
            )
            is_effective_plan = _is_effective_plan_assignment(
                report_row.rule_periods,
                planned_date,
                linked_rule_set_id,
                assignment_mode,
                first_day,
            )

            has_checkin_checkout = bool(item["checkin"] and item["checkout"])
            has_planned_report = work_report_id is not None
            completed_by_visit = (
                assignment_status == "completed"
                and started_at is not None
                and completed_at is not None
                and time_record_id is not None
                and has_checkin_checkout
            )

            assignment_id = int(item["assignment_id"])
            call_status, call_datetime = latest_calls.get(assignment_id, (None, None))
            completed_by_call = (
                assignment_status != "cancelled"
                and call_status == 1
                and not completed_by_visit
            )
            counted_as_completed = completed_by_visit or completed_by_call
            if is_effective_plan and assignment_status != "cancelled":
                effective_plan_ids_by_site[route_site_location_id].add(
                    assignment_id
                )

            # Skip only an obsolete plan without visit or successful call evidence.
            # Preserve actual inspection evidence from superseded Rule Sets.
            if (
                not is_effective_plan
                and started_at is None
                and time_record_id is None
                and completed_at is None
                and not completed_by_call
            ):
                continue

            if (
                call_status is not None
                and assignment_status != "cancelled"
                and first_day <= planned_date <= last_day
            ):
                report_row.has_call_record = True

            event = InspectionSummaryEvent(
                assignment_id=assignment_id,
                planned_date=planned_date,
                actual_date=actual_date,
                shift_id=planned_shift_id,
                actual_shift_id=actual_shift_id,
                schedule_rule_set_id=(
                    int(item["schedule_rule_set_id"])
                    if item["schedule_rule_set_id"] is not None else None
                ),
                schedule_rule_run_id=(
                    int(item["schedule_rule_run_id"])
                    if item["schedule_rule_run_id"] is not None else None
                ),
                inspection_mode=assignment_mode,
                rule_run_start_date=(
                    _as_date(item["rule_run_start_date"])
                    if item["rule_run_start_date"] is not None else None
                ),
                rule_run_end_date=(
                    _as_date(item["rule_run_end_date"])
                    if item["rule_run_end_date"] is not None else None
                ),
                status=assignment_status,
                started_at=started_at,
                completed_at=completed_at,
                time_record_id=time_record_id,
                work_report_id=work_report_id,
                document_no=_clean(item["document_no"]),
                has_checkin_checkout=has_checkin_checkout,
                has_planned_report=has_planned_report,
                counted_as_completed=counted_as_completed,
                call_status=call_status,
                call_datetime=call_datetime,
                completed_by_call=completed_by_call,
            )
            report_row.events.append(event)

            # แผน: ใช้เฉพาะ Assignment ที่ตรงกับ Rule Set ซึ่งมีผล
            # ณ planned_date; ไม่ย้อนนับแผนเก่าหลังวันที่ Cut-off
            if (
                first_day <= planned_date <= last_day
                and assignment_status != "cancelled"
                and is_effective_plan
            ):
                planned_day = report_row.days[planned_date.day - 1]
                if planned_shift_id == 1:
                    planned_day.planned_day += 1
                elif planned_shift_id == 2:
                    planned_day.planned_night += 1

                if assignment_mode == "SPLIT_MONTH" and planned_shift_id in (1, 2):
                    # 1–15 และ 16–สิ้นเดือนเป็นคนละรอบ แต่ Assignment
                    # อาจถูกสร้างให้ทุกวัน: นับหนึ่งครั้งต่อผลัดในแต่ละรอบ
                    active_rule = _period_for_date(report_row.rule_periods, planned_date)
                    cycle_rule_set_id = (
                        active_rule.rule_set_id
                        if active_rule is not None
                        else (linked_rule_set_id or 0)
                    )
                    half_month = 1 if planned_date.day <= 15 else 2
                    split_month_cycles_by_site[route_site_location_id].add(
                        (cycle_rule_set_id, half_month, planned_shift_id)
                    )
                elif assignment_mode == "FLEXIBLE_15" and planned_shift_id in (1, 2):
                    # นับ 1 รอบต่อ Rule Set / ช่วง 1–15 หรือ 16–สิ้นเดือน / ผลัด
                    # ไม่ใช้จำนวน Assignment ที่อาจถูกสร้างทุกวัน
                    active_rule = _period_for_date(report_row.rule_periods, planned_date)
                    cycle_rule_set_id = (
                        active_rule.rule_set_id
                        if active_rule is not None
                        else (linked_rule_set_id or 0)
                    )
                    half_month = 1 if planned_date.day <= 15 else 2
                    flexible_15_cycles_by_site[route_site_location_id].add(
                        (cycle_rule_set_id, half_month, planned_shift_id)
                    )
                elif assignment_mode == "FLEXIBLE_MONTHLY" and planned_shift_id in (1, 2):
                    # Assignment อาจมีทุกวัน แต่นับ 1 รอบต่อผลัดตลอดเดือน
                    flexible_monthly_shifts_by_site[route_site_location_id].add(
                        planned_shift_id
                    )
                elif planned_shift_id == 1:
                    report_row.planned_day_total += 1
                elif planned_shift_id == 2:
                    report_row.planned_night_total += 1

            # ผลตรวจ: จัดลงวันที่ของ Assignment.work_date เหมือน PDF
            # แม้ตรวจกลางคืนข้ามเที่ยงคืน ก็อยู่วันของรอบงานเดิม
            # วัน/เวลาตรวจจริงคงอยู่ใน event.actual_date และ started_at
            completed_report_date = (
                planned_date if completed_by_call else _completed_report_date(
                    planned_date=planned_date,
                    started_at=started_at,
                )
            )
            if (
                counted_as_completed
                and completed_report_date is not None
                and first_day <= completed_report_date <= last_day
            ):
                completed_day = report_row.days[completed_report_date.day - 1]
                effective_shift = (
                    actual_shift_id
                    if not completed_by_call and actual_shift_id in (1, 2)
                    else planned_shift_id
                )

                if effective_shift == 1:
                    completed_day.completed_day += 1
                    report_row.completed_day_total += 1
                elif effective_shift == 2:
                    completed_day.completed_night += 1
                    report_row.completed_night_total += 1
                report_row.completed_total += 1

        # รวมจำนวนรอบ SPLIT_MONTH เข้าในยอดจุดต้องตรวจเท่านั้น
        # days[] และยอดตรวจสำเร็จยังคงนับตาม Assignment จริงเช่นเดิม
        for site_id, cycles in split_month_cycles_by_site.items():
            report_row = reports[site_id]
            report_row.planned_day_total += sum(
                1 for _, _, shift_id in cycles if shift_id == 1
            )
            report_row.planned_night_total += sum(
                1 for _, _, shift_id in cycles if shift_id == 2
            )

        # FLEXIBLE_15: เพิ่มยอดต้องตรวจเป็นจำนวนรอบ ไม่ใช่จำนวนวัน
        # การแสดงสีรายวันและยอด completed_* ยังใช้ผล Assignment จริง
        for site_id, cycles in flexible_15_cycles_by_site.items():
            report_row = reports[site_id]
            report_row.planned_day_total += sum(
                1 for _, _, shift_id in cycles if shift_id == 1
            )
            report_row.planned_night_total += sum(
                1 for _, _, shift_id in cycles if shift_id == 2
            )

        # FLEXIBLE_MONTHLY: เพิ่มยอดจุดต้องตรวจเพียง 1 รอบต่อผลัดต่อเดือน
        # ไม่เปลี่ยน days[] และยอดตรวจสำเร็จที่นับจาก Assignment จริง
        for site_id, shifts in flexible_monthly_shifts_by_site.items():
            report_row = reports[site_id]
            report_row.planned_day_total += int(1 in shifts)
            report_row.planned_night_total += int(2 in shifts)

        # ติดตาม / มอบหมาย: อ่านแยกจาก Assignment และไม่เปลี่ยนยอดตามแผน
        # เปิดใช้เฉพาะเมื่อผู้เรียกส่ง include_other=True
        if include_other:
            _load_other_inspection_counts(db, reports, first_day, next_month)

        # Display selected weekdays from actual planned Assignment dates.
        # Do not affect assignment counts, check-in/out, or Rule Run history.
        for report_row in reports.values():
            report_row.frequency = _format_frequency_with_weekdays(
                report_row,
                first_day,
                last_day,
                effective_plan_ids_by_site[report_row.route_site_location_id],
            )

        return InspectionSummaryResponse(
            month=month,
            year=year,
            days_in_month=days_in_month,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            rows=list(reports.values()),
        )
