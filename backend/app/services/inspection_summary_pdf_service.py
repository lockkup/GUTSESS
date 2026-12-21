# backend/app/services/inspection_summary_pdf_service.py
# MO-AO-F008 — A4 landscape; read-only report, no job or database mutations.
from __future__ import annotations

import calendar
import html
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from typing import Callable, Literal
from uuid import uuid4

from pythainlp.tokenize import word_tokenize
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph
from sqlalchemy.orm import Session

from app.schemas.inspection_summary import InspectionSummaryRow, InspectionSummaryEvent
from app.schemas.inspection_summary_export import InspectionSummaryExportFilter
from app.services.inspection_summary import InspectionSummaryService

logger = logging.getLogger(__name__)
ProgressCallback = Callable[[int, int], None]
CancelledCallback = Callable[[], bool]
CellStatus = Literal['completed', 'checkin', 'scheduled', 'missed', 'overdue'] | None
SHIFTS = (1, 2)
EXACT = {'EXACT_7', 'EXACT_15', 'EXACT_MONTHLY'}
FREE = {'SPLIT_MONTH', 'FLEXIBLE_15', 'FLEXIBLE_MONTHLY'}
MONTHS = ('มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน',
          'กรกฎาคม', 'สิงหาคม', 'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม')
WEEKDAYS = ('จันทร์', 'อังคาร', 'พุธ', 'พฤหัสบดี', 'ศุกร์', 'เสาร์', 'อาทิตย์')
SHORT_WEEKDAYS = ('จ', 'อ', 'พ', 'พฤ', 'ศ', 'ส', 'อา')
SHIFT_NAMES = {1: 'กลางวัน', 2: 'กลางคืน'}
TITLES = {'DAILY': 'ตรวจทุกวัน', 'WEEKLY': '1 สัปดาห์', 'FLEXIBLE_7': 'ภายในช่วง 7 วัน',
          'FLEXIBLE_15': 'ภายในช่วง 15 วัน', 'FLEXIBLE_MONTHLY': 'ภายใน 1-สิ้นเดือน',
          'FLEXIBLE_N': 'กำหนดได้เอง', 'SPLIT_MONTH': '1–15 และ 16–สิ้นเดือน',
          'SPLIT_MONTH_WEEKDAY': '1–15 และ 16–สิ้นเดือน ตามวันที่กำหนด',
          'EXACT_7': 'วันที่เริ่มนับไป 7 วัน', 'EXACT_15': 'วันที่เริ่มนับไป 15 วัน',
          'EXACT_MONTHLY': 'วันที่เริ่มจนถึงสิ้นเดือน'}
PALETTE = {'completed': ('#116839', '#ffffff'), 'checkin': ('#a7e6bd', '#124e2e'),
           'scheduled': ('#E5E7EB', '#111827'), 'missed': ('#f5bec4', '#92292f'),
           'overdue': ('#de3d42', '#ffffff')}


class InspectionSummaryPdfBuildError(Exception):
    """ไม่สามารถสร้าง PDF ได้."""


class InspectionSummaryPdfCancelledError(Exception):
    """Job ถูกยกเลิก."""


class InspectionSummaryPdfNoDataError(Exception):
    """ไม่มีหน่วยงานตามตัวกรอง."""


@dataclass(frozen=True)
class InspectionSummaryPdfBuildResult:
    download_filename: str
    file_size_bytes: int
    report_row_count: int


@dataclass
class _ShiftEvidence:
    planned: bool = False
    completed: bool = False
    checkin: bool = False
    missed: bool = False
    pending: bool = False


@dataclass
class _Window:
    shifts: dict[int, _ShiftEvidence]

    @property
    def has_plan(self):
        return any(s.planned for s in self.shifts.values())

    @property
    def has_completed(self):
        return any(s.completed for s in self.shifts.values())

    @property
    def has_pending(self):
        return any(s.pending or s.checkin for s in self.shifts.values())

    @property
    def missed_all(self):
        return (self.has_plan and any(s.missed for s in self.shifts.values())
                and not self.has_completed and not self.has_pending)

    @property
    def both_missed(self):
        return all(s.planned and s.missed for s in self.shifts.values()) and self.missed_all


def _has_checkin(event: InspectionSummaryEvent) -> bool:
    return bool(event.started_at or event.time_record_id is not None)


def _event_shift(event: InspectionSummaryEvent) -> int:
    # Phone inspections use the planned shift, as in the Backend and web table.
    if event.completed_by_call:
        return event.shift_id
    return event.actual_shift_id if event.actual_shift_id in SHIFTS else event.shift_id


def _thai_date(value: date | None) -> str:
    return f'{value.day:02}/{value.month:02}/{value.year + 543}' if value else '-'


class _RowLogic:
    """Python counterpart of InspectionSummary/index.tsx presentation rules.

    Use Backend aggregates for effective plans; never invent assignments.
    Keep work_date rather than actual calendar date for cross-midnight results.
    """

    def __init__(self, row: InspectionSummaryRow, year: int, month: int, today: date):
        self.row, self.year, self.month, self.today = row, year, month, today
        self.end = calendar.monthrange(year, month)[1]
        self.events = [e for e in row.events if e.status != 'cancelled']
        self.days = {d.day: d for d in row.days}
        self.periods = {}
        self.by_day = {}
        self._windows = {}
        for day in range(1, self.end + 1):
            dt = self.dt(day)
            self.periods[day] = max((p for p in row.rule_periods
                                     if p.effective_from <= dt and (p.effective_to is None or dt <= p.effective_to)),
                                    key=lambda p: (p.effective_from, p.version_no, p.rule_set_id), default=None)
            self.by_day[day] = [e for e in self.events if e.planned_date == dt]

    def dt(self, day):
        return date(self.year, self.month, day)

    def rid(self, day):
        p = self.periods[day]
        return p.rule_set_id if p else None

    def mode(self, day, events=None):
        p = self.periods[day]
        if p:
            return p.inspection_mode.strip().upper()
        for e in self.by_day[day] if events is None else events:
            if e.inspection_mode:
                return e.inspection_mode.strip().upper()
        return None if self.row.rule_periods else (self.row.inspection_mode or '').strip().upper() or None

    def planned(self, day, shift, events=None):
        d = self.days.get(day)
        if d is not None:
            return (d.planned_day if shift == 1 else d.planned_night) > 0
        return any(e.shift_id == shift for e in self.by_day[day]) if events is None else bool(events)

    def completed(self, day, shift):
        d = self.days.get(day)
        return bool(d and (d.completed_day if shift == 1 else d.completed_night) > 0)

    def plan_events(self, day, shift=None, rule=None):
        return [e for e in self.by_day[day] if (shift is None or e.shift_id == shift)
                and (rule is None or e.schedule_rule_set_id is None or e.schedule_rule_set_id == rule)]

    def result_events(self, day, shift, rule=None):
        return [e for e in self.by_day[day] if _event_shift(e) == shift
                and (rule is None or e.schedule_rule_set_id is None or e.schedule_rule_set_id == rule)]

    def entered(self, day, shift, rule=None):
        return self.completed(day, shift) or any(e.counted_as_completed or _has_checkin(e)
                                                 for e in self.result_events(day, shift, rule))

    def window(self, lo, hi, rule):
        key = lo, hi, rule
        if key in self._windows:
            return self._windows[key]
        states = {s: _ShiftEvidence() for s in SHIFTS}
        for day in range(lo, min(hi, self.end) + 1):
            if rule is not None and self.rid(day) != rule:
                continue
            for shift, state in states.items():
                plans = self.plan_events(day, shift, rule)
                if not self.planned(day, shift, plans) or self.mode(day, plans) != 'WEEKLY':
                    continue
                state.planned = True
                results = self.result_events(day, shift, rule)
                if self.completed(day, shift) or any(e.counted_as_completed for e in results):
                    state.completed = True
                elif any(_has_checkin(e) for e in results + plans):
                    state.checkin = True
                elif self.dt(day) > self.today:
                    state.pending = True
                else:
                    state.missed = True
        result = _Window(states)
        self._windows[key] = result
        return result

    def weekly_missed(self, day, shift):
        lo = (day - 1) // 7 * 7 + 1
        hi = min(lo + 6, self.end)
        rule = self.rid(day)
        week = self.window(lo, hi, rule)
        prior = self.window(22, 28, rule) if lo == 29 else None
        if prior and (not prior.has_plan or prior.has_completed or prior.has_pending):
            return 'missed'
        monthly = self.window(1, self.end, rule)
        if not all(s.planned for s in monthly.shifts.values()):
            consecutive = 0
            for d in range(1, day + 1):
                state = self.window(d, d, rule).shifts[shift]
                if not state.planned:
                    continue
                if state.completed:
                    consecutive = 0
                elif state.missed:
                    consecutive += 1
            return 'overdue' if consecutive > 1 else 'missed'
        if prior and week.shifts[shift].missed and not week.has_completed and not week.has_pending and prior.both_missed:
            return 'overdue'
        if not week.both_missed or not week.shifts[shift].missed or self.today <= self.dt(hi):
            return 'missed'
        if lo == 22 and self.end > 28:
            tail = self.window(29, self.end, rule)
            if tail.has_plan and (tail.has_completed or tail.has_pending):
                return 'missed'
        return 'overdue'

    def same_rule(self, lo, hi):
        return all(self.rid(d) == self.rid(lo) for d in range(lo, hi + 1))

    def weekly_bands(self):
        bands = []
        for lo in (1, 8, 15, 22):
            hi = min(lo + 6, self.end)
            if not self.same_rule(lo, hi):
                if self.today <= self.dt(hi):
                    continue
                segments = []
                for d in range(lo, hi + 1):
                    if self.rid(d) is None or self.mode(d) != 'WEEKLY':
                        continue
                    if segments and segments[-1][2] == self.rid(d) and segments[-1][1] == d - 1:
                        segments[-1][1] = d
                    else:
                        segments.append([d, d, self.rid(d)])
                for start, end, rule in segments:
                    if not self.window(start, end, rule).missed_all:
                        continue
                    if lo < 22 or self.end <= 28 or end < 28 or not self.same_rule(start, self.end):
                        bands.append((start, end))
                        continue
                    tail = self.window(29, self.end, rule)
                    if not tail.has_plan:
                        bands.append((start, end))
                    elif tail.missed_all:
                        last = max((d for d in range(29, self.end + 1) if self.window(d, d, rule).has_plan), default=28)
                        if self.today >= self.dt(last):
                            bands.append((start, last))
                continue
            rule = self.rid(lo)
            if not self.window(lo, hi, rule).missed_all:
                continue
            if lo < 22 or self.end <= 28:
                if self.today > self.dt(hi):
                    bands.append((lo, hi))
                continue
            tail = self.window(29, self.end, rule)
            if not tail.has_plan:
                if self.today > self.dt(28):
                    bands.append((lo, 28))
            elif tail.missed_all:
                last = max((d for d in range(29, self.end + 1) if self.window(d, d, rule).has_plan), default=28)
                if self.today >= self.dt(last):
                    bands.append((lo, last))
        return bands

    def exact_bands(self):
        runs = {}
        bands = []
        for e in self.events:
            start, end = e.rule_run_start_date, e.rule_run_end_date
            if not start or not end or end < start or not self.dt(1) <= e.planned_date <= self.dt(self.end):
                continue
            day = e.planned_date.day
            rule = self.rid(day)
            if rule is not None and e.schedule_rule_set_id is not None and e.schedule_rule_set_id != rule:
                continue
            mode = self.mode(day, [e])
            if mode not in EXACT or (day in self.days and not self.planned(day, e.shift_id)):
                continue
            key = mode, start, end, rule if rule is not None else e.schedule_rule_set_id
            runs.setdefault(key, []).append(e)
        for (mode, start, end, rule), events in runs.items():
            if mode == 'EXACT_MONTHLY' or self.today <= end or any(_has_checkin(e) or e.counted_as_completed for e in events):
                continue
            if start < self.dt(1) or end > self.dt(self.end) or (end - start).days + 1 > (7 if mode == 'EXACT_7' else 15):
                continue
            valid = True
            for d in range(start.day, end.day + 1):
                p = self.periods[d]
                if p and (p.inspection_mode.strip().upper() != mode or (rule is not None and p.rule_set_id != rule)):
                    valid = False
                elif not p and self.row.rule_periods:
                    valid = False
            if valid:
                bands.append((start.day, end.day))
        # EXACT_MONTHLY: only the effective segment which reaches month end.
        if self.today > self.dt(self.end):
            last = self.end
            if self.mode(last, self.plan_events(last, rule=self.rid(last))) == 'EXACT_MONTHLY':
                first = last
                rule = self.rid(last)
                while first > 1 and self.rid(first - 1) == rule and self.mode(first - 1, self.plan_events(first - 1, rule=rule)) == 'EXACT_MONTHLY':
                    first -= 1
                has_plan = any(any(self.planned(d, s, self.plan_events(d, s, rule)) for s in SHIFTS) for d in range(first, last + 1))
                entered = any(any(_has_checkin(e) or e.counted_as_completed for e in self.plan_events(d, rule=rule))
                              or any(self.completed(d, s) for s in SHIFTS) for d in range(first, last + 1))
                if has_plan and not entered:
                    bands.append((first, last))
        return bands

    def free_status(self, day, shift, mode):
        lo, hi = (1, self.end) if mode == 'FLEXIBLE_MONTHLY' else ((1, 15) if day <= 15 else (16, self.end))
        p, rule = self.periods[day], self.rid(day)
        start = max(self.dt(lo), p.effective_from) if p else self.dt(lo)
        end = min(self.dt(hi), p.effective_to) if p and p.effective_to else self.dt(hi)
        plans, entered = set(), {}
        for d in range(lo, hi + 1):
            if not start <= self.dt(d) <= end or self.rid(d) != rule:
                continue
            # FLEXIBLE_15 assesses both shifts in the same half-month and Rule Set.
            for s in SHIFTS:
                scope = rule if mode in ('FLEXIBLE_MONTHLY', 'FLEXIBLE_15') else None
                events = self.plan_events(d, s, scope)
                if not self.planned(d, s, events) or self.mode(d, events) != mode:
                    continue
                plans.add(s)
                if self.entered(d, s, scope) or (mode == 'FLEXIBLE_MONTHLY' and any(_has_checkin(e) for e in events)):
                    entered.setdefault(s, d)
        if shift not in plans or shift in entered:
            return None
        other = 3 - shift
        if other in entered:
            return 'missed' if day == entered[other] else None
        if mode == 'FLEXIBLE_15':
            # All planned dates become overdue on the deadline only if neither
            # shift entered. Preserve the original cut-off for replaced rules.
            return 'overdue' if self.today >= self.dt(hi) and end == self.dt(hi) else 'missed'
        if self.today < start:
            return 'scheduled'
        overdue = self.today >= end if mode == 'FLEXIBLE_MONTHLY' else self.today > end
        return 'overdue' if overdue else 'missed'

    def status(self, day, shift) -> CellStatus:
        results = self.result_events(day, shift)
        if self.completed(day, shift) or any(e.counted_as_completed for e in results):
            return 'completed'
        if any(_has_checkin(e) for e in results):
            return 'checkin'
        events = self.plan_events(day, shift)
        if not self.planned(day, shift, events):
            return None
        mode = self.mode(day, events)
        if mode in FREE:
            return self.free_status(day, shift, mode)
        if self.dt(day) > self.today:
            return 'scheduled'
        if any(_has_checkin(e) for e in events):
            return None
        if mode == 'WEEKLY':
            return self.weekly_missed(day, shift)
        if mode in EXACT:
            return 'missed'
        if mode and mode != 'DAILY':
            ends = [e.rule_run_end_date for e in events if e.rule_run_end_date is not None]
            if ends and all(end < self.today for end in ends):
                return 'overdue'
        return 'missed'

    def other_counts(self, day, shift):
        entry = self.days.get(day)
        prefix = 'other_day' if shift == 1 else 'other_night'
        return (getattr(entry, prefix + '_completed', 0) or 0,
                getattr(entry, prefix + '_checkin', 0) or 0)

    def has_other_entry_in_cycle(self, start, end, reference, required_shift=None):
        # Combined report only: match the web report's effective cycle, Rule Set
        # and mode. Either completed or check-in-only other visits qualify.
        reference_date = self.dt(reference)
        rule, mode = self.rid(reference), self.mode(reference)
        if (not mode or start > end or start < self.dt(1) or end > self.dt(self.end)
                or not start <= reference_date <= end):
            return False
        allowed, days = set(), []
        for d in range(1, self.end + 1):
            dt = self.dt(d)
            if not start <= dt <= end or self.rid(d) != rule:
                continue
            events = self.plan_events(d, rule=rule)
            if self.mode(d, events) != mode:
                continue
            # Confirm allowed shifts anywhere in the cycle, even if the other
            # visit occurred before its planned assignment. Never infer a shift
            # from an other visit itself.
            for shift in SHIFTS:
                if self.planned(d, shift, [e for e in events if e.shift_id == shift]):
                    allowed.add(shift)
            if d in self.days and dt <= self.today:
                days.append(d)
        return any(any(count > 0 for count in self.other_counts(d, shift))
                   for d in days for shift in allowed
                   if required_shift is None or shift == required_shift)

    def suppress_band_with_other(self, band):
        lo, hi = band
        # WEEKLY has four main cycles; the fourth includes the month-end tail.
        if self.mode(lo) == 'WEEKLY' and lo >= 22 and hi >= 28:
            hi = self.end
        return self.has_other_entry_in_cycle(self.dt(lo), self.dt(hi), lo)

    def combined_red_status(self, day, shift, status):
        # Only hide red warnings. Never change green/gray marks or totals.
        if status not in ('missed', 'overdue'):
            return status
        selected = self.dt(day)
        rule = self.rid(day)
        events = self.plan_events(day, shift, rule)
        mode = self.mode(day, events)

        def visit(start, end, required_shift=None):
            return self.has_other_entry_in_cycle(start, end, day, required_shift)

        def calendar_visit(lo, hi, required_shift=None):
            return visit(self.dt(lo), self.dt(hi), required_shift)

        if mode == 'DAILY':
            relieved = calendar_visit(day, day, shift)
        elif mode == 'WEEKLY':
            lo = min((day - 1) // 7 * 7 + 1, 22)
            hi = self.end if lo == 22 else min(lo + 6, self.end)
            relieved = calendar_visit(lo, hi)
        elif mode in ('SPLIT_MONTH', 'SPLIT_MONTH_WEEKDAY', 'FLEXIBLE_15'):
            lo, hi = (1, min(15, self.end)) if day <= 15 else (16, self.end)
            relieved = calendar_visit(lo, hi)
        elif mode in ('FLEXIBLE_MONTHLY', 'EXACT_MONTHLY'):
            relieved = calendar_visit(1, self.end)
        elif mode in ('FLEXIBLE_7', 'FLEXIBLE_N', 'EXACT_7', 'EXACT_15'):
            # Require confirmed Rule Run boundaries for every relevant event,
            # including still-open runs. Missing or cross-month dates must not
            # hide a warning based on an assumed cycle.
            relieved = bool(events) and all(
                e.rule_run_start_date is not None and e.rule_run_end_date is not None
                and e.rule_run_start_date <= selected <= e.rule_run_end_date
                and visit(e.rule_run_start_date, e.rule_run_end_date) for e in events)
        else:
            return status
        return None if relieved else status

    def display_cells(self, *, include_planned=True, include_other=False):
        combined = include_planned and include_other
        bands = self.weekly_bands() + self.exact_bands() if include_planned else []
        if combined:
            bands = [band for band in bands if not self.suppress_band_with_other(band)]
        cells, checkins, other_total = [], 0, 0
        for d in range(1, self.end + 1):
            band = any(lo <= d <= hi for lo, hi in bands)
            statuses = [self.status(d, shift) for shift in SHIFTS]
            # Keep the existing planned check-in rule, only when selected.
            if include_planned:
                checkins += statuses.count('checkin')
            mode = self.mode(d)
            marks = []
            marked_shifts = set()
            for shift, status in zip(SHIFTS, statuses):
                if combined:
                    status = self.combined_red_status(d, shift, status)
                if band and status == 'missed':
                    status = 'overdue'
                if not include_planned:
                    status = None
                label = 'D' if shift == 1 else 'N'
                by_call = status == 'completed' and any(
                    e.shift_id == shift and e.counted_as_completed and e.completed_by_call
                    for e in self.by_day[d])
                completed, checkin = self.other_counts(d, shift) if include_other else (0, 0)
                # Count each other visit (both states) only when selected.
                # Keep the planned aggregate unchanged and add at display time.
                other_total += completed + checkin
                # Match getOtherShiftMarks in the web report: R starts at 1,
                # with independent completed and check-in-only visit counts.
                if completed or checkin:
                    planned_completed = status == 'completed'
                    marked_shifts.add(shift)
                    if planned_completed or completed > 0:
                        completed_label = (f'{label}+R{completed}' if completed > 0 else label) if planned_completed else f'{label}(R{completed})'
                        if planned_completed and by_call:
                            completed_label += '\n(โทร)'
                        marks.append(('completed', completed_label))
                    if checkin > 0:
                        checkin_label = f'{label}+R{checkin}' if status == 'checkin' else f'{label}(R{checkin})'
                        marks.append(('checkin', checkin_label))
                elif status is not None:
                    marked_shifts.add(shift)
                    if by_call:
                        label += '\n(โทร)'
                    marks.append((status, label))
            show_other_shift = (mode in ('SPLIT_MONTH', 'FLEXIBLE_15', 'FLEXIBLE_MONTHLY') and len(marked_shifts) == 2
                                and any(st in ('completed', 'checkin') for st, _ in marks))
            labels = [(st, '' if mode in FREE and st in ('missed', 'overdue')
                       and not show_other_shift else label) for st, label in marks]
            cells.append((band, labels))
        planned_total = self.row.completed_total + checkins if include_planned else 0
        return cells, planned_total + other_total

    def frequency_shifts(self, mode, lo, hi):
        found = set()
        for d in range(max(1, lo), min(hi, self.end) + 1):
            events = self.plan_events(d, rule=self.rid(d))
            if self.mode(d, events) == mode:
                for s in SHIFTS:
                    if self.planned(d, s, [e for e in events if e.shift_id == s]):
                        found.add(s)
        return found

    def weekday_lines(self, mode, lo, hi, *, history=False, half=None):
        weekdays = {s: set() for s in SHIFTS}
        for d in range(max(1, lo), min(hi, self.end) + 1):
            events = self.plan_events(d, rule=self.rid(d))
            if self.mode(d, events) != mode:
                continue
            for s in SHIFTS:
                planned = [e for e in events if e.shift_id == s]
                if history or mode == 'SPLIT_MONTH_WEEKDAY':
                    confirmed = any(not e.inspection_mode or e.inspection_mode.strip().upper() == mode for e in planned)
                    confirmed = confirmed and (d not in self.days or self.planned(d, s, planned))
                else:
                    confirmed = bool(planned) or (not self.plan_events(d, s) and self.planned(d, s, []))
                if confirmed:
                    weekdays[s].add(self.dt(d).weekday())
        return [f'{SHIFT_NAMES[s]}{f" ({half})" if half else ""} : ' + '/'.join(WEEKDAYS[w] for w in sorted(weekdays[s]))
                for s in SHIFTS if weekdays[s]]

    @staticmethod
    def shift_description(shifts):
        return {frozenset((1, 2)): 'ตรวจกลางวันหรือกลางคืน / ตรวจวันไหนก็ได้',
                frozenset((1,)): 'ตรวจเฉพาะกลางวัน / ตรวจวันไหนก็ได้',
                frozenset((2,)): 'ตรวจเฉพาะกลางคืน / ตรวจวันไหนก็ได้'}.get(frozenset(shifts))

    @staticmethod
    def source_chunks(frequency):
        def normalize(s):
            return re.sub(r'\s+', '', s.replace('–', '-').replace('—', '-'))
        titles = sorted(TITLES.items(), key=lambda p: -len(normalize(p[1])))
        chunks = []
        for raw in frequency.splitlines():
            line = raw.strip()
            if not line:
                continue
            n = normalize(line)
            mode = next((m for m, title in titles if n.startswith(normalize(title)) and
                         (n == normalize(title) or n[len(normalize(title)):].startswith('('))), None)
            if mode:
                span = re.search(r'\((\d{1,2})\s*[-–]\s*(\d{1,2})\)', line)
                marker = 'current' if '(ปัจจุบัน)' in line else 'old' if re.search(r'\(รอบก่อน(?:\s+\d+)?\)', line) else None
                chunks.append(dict(mode=mode, lo=int(span[1]) if span else None, hi=int(span[2]) if span else None,
                                   marker=marker, details=[]))
            elif chunks and re.match(r'^(กลาง(?:วัน|คืน)\s*(?:\([^)]*\))?\s*[:：]|ตรวจ(?:เฉพาะกลางวัน|เฉพาะกลางคืน|กลางวันหรือกลางคืน)|/\s*ตรวจวันไหนก็ได้|กำหนดผลัด|/\s*ไม่กำหนดวันตรวจ)', line):
                chunks[-1]['details'].append(line)
        return chunks

    @staticmethod
    def existing_description(lines, start):
        descriptions = {'ตรวจกลางวันหรือกลางคืน / ตรวจวันไหนก็ได้', 'ตรวจเฉพาะกลางวัน / ตรวจวันไหนก็ได้',
                        'ตรวจเฉพาะกลางคืน / ตรวจวันไหนก็ได้', 'กำหนดผลัด / ไม่กำหนดวันตรวจ'}
        first = {'ตรวจกลางวันหรือกลางคืน', 'ตรวจเฉพาะกลางวัน', 'ตรวจเฉพาะกลางคืน'}
        i, value = start, None
        while i + 1 < len(lines):
            nxt = lines[i + 1].strip()
            following = lines[i + 2].strip() if i + 2 < len(lines) else ''
            if nxt in descriptions:
                value = value or nxt
                i += 1
            elif (nxt in first and following == '/ ตรวจวันไหนก็ได้') or (nxt == 'กำหนดผลัด' and following == '/ ไม่กำหนดวันตรวจ'):
                value = value or f'{nxt} {following}'
                i += 2
            else:
                break
        return i, value

    def history_frequency(self):
        segments = []
        for d in range(1, self.end + 1):
            if self.rid(d) is None:
                if segments:
                    return None
                continue
            mode = self.mode(d)
            if mode not in TITLES:
                return None
            if segments and segments[-1][0] == self.rid(d) and segments[-1][3] == d - 1:
                segments[-1][3] = d
            else:
                segments.append([self.rid(d), mode, d, d])
        if len(segments) < 2:
            return None
        chunks = self.source_chunks(self.row.frequency)
        blocks = []
        for i, (_, mode, lo, hi) in enumerate(segments):
            same = [c for c in chunks if c['mode'] == mode]
            by_range = [c for c in same if c['lo'] == lo and c['hi'] == hi]
            marker = 'current' if i == len(segments) - 1 else 'old' if i == 0 else None
            by_marker = [c for c in same if marker and c['marker'] == marker]
            fallback = (by_range[0]['details'] if len(by_range) == 1 else by_marker[0]['details'] if len(by_marker) == 1 else
                        same[0]['details'] if len(same) == 1 and sum(seg[1] == mode for seg in segments) == 1 else [])
            detail = []
            if mode == 'WEEKLY' or mode in EXACT:
                supplied = self.weekday_lines(mode, lo, hi, history=True)
                for s in SHIFTS:
                    prefix = re.compile(r'^' + SHIFT_NAMES[s] + r'\s*[:：]')
                    line = next((l for l in supplied + fallback if prefix.match(l)), None)
                    if line:
                        detail.append(line)
            elif mode == 'SPLIT_MONTH_WEEKDAY':
                detail = ['กำหนดผลัดและวันตรวจ']
                for hs, he, half, pattern in ((1, 15, '1–15', r'1\s*[-–]\s*15'), (16, self.end, '16–สิ้นเดือน', r'16\s*[-–]\s*สิ้นเดือน')):
                    if he < lo or hs > hi:
                        continue
                    supplied = self.weekday_lines(mode, max(lo, hs), min(hi, he), history=True, half=half)
                    for s in SHIFTS:
                        prefix = re.compile(r'^' + SHIFT_NAMES[s] + r'\s*\(' + pattern + r'\)\s*[:：]')
                        line = next((l for l in supplied + fallback if prefix.match(l)), None)
                        if line:
                            detail.append(line)
                if len(detail) == 1:
                    detail.append('ยังไม่มีข้อมูลวันและผลัดที่ยืนยันจากแผน')
            elif mode not in ('DAILY', 'FLEXIBLE_N'):
                desc = self.shift_description(self.frequency_shifts(mode, lo, hi))
                if not desc:
                    desc = next((l for l in fallback if re.match(r'^ตรวจ(?:เฉพาะกลางวัน|เฉพาะกลางคืน|กลางวันหรือกลางคืน)', l)), None)
                    if desc and '/ ตรวจวันไหนก็ได้' not in desc and any(re.match(r'^/\s*ตรวจวันไหนก็ได้', l) for l in fallback):
                        desc += ' / ตรวจวันไหนก็ได้'
                    desc = desc or next((l for l in fallback if re.match(r'^กำหนดผลัด(?:\s*/\s*ไม่กำหนดวันตรวจ)?$', l)), None)
                if not desc and mode in FREE:
                    desc = 'กำหนดผลัด / ไม่กำหนดวันตรวจ'
                if desc:
                    detail.append(desc)
            title = TITLES['SPLIT_MONTH'] if mode == 'SPLIT_MONTH_WEEKDAY' else TITLES[mode]
            start, end = _thai_date(self.dt(lo)), _thai_date(self.dt(hi))
            suffix = f'ข้อมูลตั้งแต่ {start}' if i == len(segments) - 1 else f'ข้อมูลถึง {end}' if i == 0 else f'ข้อมูลตั้งแต่ {start} ถึง {end}'
            blocks.append('\n'.join([f'{title} ({suffix})', *detail]))
        return '\n'.join(reversed(blocks))

    def frequency(self):
        # Append once after all mode-specific and Rule Set history formatting.
        result = self._frequency_text()
        return f'{result}\nบันทึกการโทร' if (self.row.requires_call or self.row.has_call_record) else result

    def _frequency_text(self):
        history = self.history_frequency()
        if history is not None:
            return history.replace(' / ', '\n/ ')
        lines = self.row.frequency.split('\n')
        result = []
        i = 0
        suffix = r'(?:\s*\((\d{1,2})\s*[-–]\s*(\d{1,2})\))?(?:\s*\((?:รอบก่อน(?:\s+\d+)?|ปัจจุบัน)\))?$'
        while i < len(lines):
            line = lines[i].strip()
            monthly = re.fullmatch(r'วันที่เริ่มจนถึงสิ้นเดือน' + suffix, line)
            flex = re.fullmatch(r'(ภายในช่วง\s*(7|15)\s*วัน|วันที่เริ่มนับไป\s*(7|15)\s*วัน|ภายใน\s*1\s*[-–]\s*สิ้นเดือน)' + suffix, line)
            split = re.fullmatch(r'1\s*[-–]\s*15\s*และ\s*16\s*[-–]\s*สิ้นเดือน(\s+ตามวันที่กำหนด)?(\s*\(\d{1,2}\s*[-–]\s*\d{1,2}\))?(\s*\((?:รอบก่อน(?:\s+\d+)?|ปัจจุบัน)\))?', line)
            if monthly or flex:
                if monthly:
                    mode = 'EXACT_MONTHLY'
                    lo, hi = int(monthly[1] or 1), int(monthly[2] or self.end)
                else:
                    mode = f'FLEXIBLE_{flex[2]}' if flex[2] else f'EXACT_{flex[3]}' if flex[3] else 'FLEXIBLE_MONTHLY'
                    lo, hi = int(flex[4] or 1), int(flex[5] or self.end)
                result.append(lines[i])
                if mode in EXACT:
                    if mode != 'EXACT_MONTHLY':
                        i, _ = self.existing_description(lines, i)
                    existing = []
                    while i + 1 < len(lines) and re.match(r'^กลาง(?:วัน|คืน)\s*[:：]', lines[i + 1].strip()):
                        i += 1
                        existing.append(lines[i])
                    result.extend(self.weekday_lines(mode, lo, hi) or existing)
                else:
                    i, old = self.existing_description(lines, i)
                    desc = self.shift_description(self.frequency_shifts(mode, lo, hi)) or old
                    if not desc and mode in FREE:
                        desc = 'กำหนดผลัด / ไม่กำหนดวันตรวจ'
                    if desc:
                        result.append(desc)
            elif split:
                range_text, history_label = split[2] or '', split[3] or ''
                span = re.search(r'\((\d{1,2})\s*[-–]\s*(\d{1,2})\)', range_text)
                lo, hi = (int(span[1]), int(span[2])) if span else (1, self.end)
                result.append(TITLES['SPLIT_MONTH'] + range_text + history_label)
                if not split[1]:
                    i, old = self.existing_description(lines, i)
                    result.append(self.shift_description(self.frequency_shifts('SPLIT_MONTH', lo, hi)) or old or 'กำหนดผลัด / ไม่กำหนดวันตรวจ')
                else:
                    result.append('กำหนดผลัดและวันตรวจ')
                    supplied = []
                    while i + 1 < len(lines) and re.match(r'^กลาง(?:วัน|คืน)\s*\((?:1\s*[-–]\s*15|16\s*[-–]\s*สิ้นเดือน)\)\s*[:：]', lines[i + 1].strip()):
                        i += 1
                        supplied.append(lines[i])
                    planned = [] if history_label else self.weekday_lines('SPLIT_MONTH_WEEKDAY', lo, min(15, hi), half='1–15') + self.weekday_lines('SPLIT_MONTH_WEEKDAY', max(16, lo), hi, half='16–สิ้นเดือน')
                    keys = {l.split(':')[0].strip() for l in supplied}
                    result.extend(supplied + [l for l in planned if l.split(':')[0].strip() not in keys] or ['ยังไม่มีข้อมูลวันและผลัดที่ยืนยันจากแผน'])
            else:
                result.append(lines[i])
            i += 1
        return '\n'.join(result).replace(' / ', '\n/ ')


# ============================================================
# PDF layout — dimensions in mm; independent of browser viewport.
# ============================================================
@dataclass
class _PreparedRow:
    left: list[list[Paragraph]]
    cells: list
    total: int
    agreement: Paragraph
    liability: Paragraph
    main_height: float
    agreement_height: float
    liability_height: float
    extra_height: float = 0.0

    @property
    def height(self):
        return self.main_height + self.agreement_height + self.liability_height + self.extra_height


class InspectionSummaryPdfService:
    PAGE_SIZE = landscape(A4)
    MARGIN = 6 * mm
    PAGE_WIDTH, PAGE_HEIGHT = PAGE_SIZE
    TABLE_WIDTH = PAGE_WIDTH - 2 * MARGIN
    # ลำดับ / รหัส / จุดรักษาการณ์ / ความถี่ / D / N / 31 วัน / รวม
    LEFT_WIDTHS = tuple(v * mm for v in (7, 14, 40, 38, 8, 8))
    TOTAL_WIDTH = 9 * mm
    DAY_WIDTH = (TABLE_WIDTH - sum(LEFT_WIDTHS) - TOTAL_WIDTH) / 31
    COLUMN_WIDTHS = (*LEFT_WIDTHS, *((DAY_WIDTH,) * 31), TOTAL_WIDTH)
    HEADER_HEIGHT = 13 * mm
    HEADER_TOP = 8 * mm
    BODY_BOTTOM = 19 * mm
    FONT_REGULAR_NAME = 'Sarabun'
    FONT_BOLD_NAME = 'Sarabun-SemiBold'
    FONT_SIZE_BODY = 6.2
    FONT_SIZE_DETAIL = 5.8
    FONT_SIZE_NOTE = 5.8
    FONT_SIZE_HEADER = 6.5
    FONT_SIZE_SHIFT = 6.6
    PAD = 1.5
    LINE = colors.HexColor('#c1ccd8')
    TEXT = colors.HexColor('#111111')
    AGREEMENT = colors.HexColor('#c25a68')
    _fonts_registered = False
    PROGRESS_INTERVAL_SECONDS = 0.5
    CANCELLATION_INTERVAL_SECONDS = 1.0

    @staticmethod
    def _raise_if_cancelled(is_cancelled):
        if is_cancelled and is_cancelled():
            raise InspectionSummaryPdfCancelledError('ยกเลิกการสร้างรายงาน PDF แล้ว')

    @classmethod
    def _register_thai_fonts(cls):
        if cls._fonts_registered:
            return
        root = Path(__file__).resolve().parents[1] / 'resources' / 'fonts'
        for name, filename in ((cls.FONT_REGULAR_NAME, 'Sarabun-Regular.ttf'), (cls.FONT_BOLD_NAME, 'Sarabun-SemiBold.ttf')):
            path = root / filename
            if not path.is_file():
                raise InspectionSummaryPdfBuildError('ไม่พบไฟล์ฟอนต์ Sarabun สำหรับสร้าง PDF')
            pdfmetrics.registerFont(TTFont(name, str(path), shapable=True))
        pdfmetrics.registerFontFamily(cls.FONT_REGULAR_NAME, normal=cls.FONT_REGULAR_NAME, bold=cls.FONT_BOLD_NAME)
        cls._fonts_registered = True

    @classmethod
    def _paragraph(cls, value, width, *, size=None, bold=False, color=None):
        size = size or cls.FONT_SIZE_BODY
        font = cls.FONT_BOLD_NAME if bold else cls.FONT_REGULAR_NAME
        # Match existing service's Thai word tokenization. Escape before Paragraph markup.
        text = unicodedata.normalize('NFC', str(value if value is not None else '-'))
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
        wrapped = []
        for raw in text.splitlines() or ['']:
            line = ''
            for token in word_tokenize(raw, engine='newmm', keep_whitespace=True):
                if not token:
                    continue
                candidate = line + token
                if pdfmetrics.stringWidth(candidate, font, size) <= width:
                    line = candidate
                    continue
                if line.strip():
                    wrapped.append(line.rstrip())
                line = token.lstrip()
                # Oversized unbroken code / word: split at base+combining clusters.
                if pdfmetrics.stringWidth(line, font, size) > width:
                    clusters = []
                    for char in line:
                        if clusters and unicodedata.category(char).startswith('M'):
                            clusters[-1] += char
                        else:
                            clusters.append(char)
                    line = ''
                    for cluster in clusters:
                        if line and pdfmetrics.stringWidth(line + cluster, font, size) > width:
                            wrapped.append(line)
                            line = ''
                        line += cluster
            wrapped.append(line.rstrip() or ' ')
        style = ParagraphStyle('InspectionSummaryText', fontName=font, fontSize=size,
                               leading=size * 1.38, textColor=color or cls.TEXT,
                               spaceBefore=0, spaceAfter=0, splitLongWords=1, shaping=True)
        return Paragraph('<br/>'.join(html.escape(s) for s in wrapped), style)

    @classmethod
    def _measure(cls, paragraphs, width):
        return sum(p.wrap(width, cls.PAGE_HEIGHT)[1] for p in paragraphs)

    @classmethod
    def _prepare_row(cls, row, number, year, month, today, *, include_planned=True, include_other=False):
        logic = _RowLogic(row, year, month, today)
        cells, total = logic.display_cells(include_planned=include_planned, include_other=include_other)
        w = [v - 2 * cls.PAD for v in cls.LEFT_WIDTHS]
        left = [[cls._paragraph(number, w[0])],
                [cls._paragraph(row.contract_code or '-', w[1], bold=True), cls._paragraph('-', w[1], size=cls.FONT_SIZE_DETAIL)],
                [cls._paragraph(row.location_name, w[2], bold=True),
                 *[cls._paragraph(v, w[2], size=cls.FONT_SIZE_DETAIL) for v in
                   (f'ผู้ควบคุม : {row.supervisor or "-"}', f'โทร : {row.telephone or "-"}', f'วันเริ่ม : {_thai_date(row.effective_from)}')]],
                [cls._paragraph(logic.frequency(), w[3])],
                [cls._paragraph(row.planned_day_total, w[4])], [cls._paragraph(row.planned_night_total, w[5])]]
        note_width = cls.TABLE_WIDTH - sum(cls.LEFT_WIDTHS) - 2 * cls.PAD
        agreement = cls._paragraph(f'ข้อตกลงพิเศษ : {row.location_detail or "-"}', note_width, size=cls.FONT_SIZE_NOTE, color=cls.AGREEMENT)
        liability = cls._paragraph(f'วงเงินรับผิดชอบ : {row.liability_amount or "-"}', note_width, size=cls.FONT_SIZE_NOTE)
        ah = max(3.3 * mm, cls._measure([agreement], note_width) + 2 * cls.PAD)
        lh = max(3.3 * mm, cls._measure([liability], note_width) + 2 * cls.PAD)
        left_height = max(cls._measure(p, width) for p, width in zip(left, w)) + 2 * cls.PAD
        # Calendar height depends on status marks, not on the left-side text.
        main = 6.0 * mm
        # A date can now contain up to four stacked marks (D/N, completed
        # and check-in-only). Keep the original minimum for one/two marks,
        # increasing only the affected rows. All marks use equal heights.
        for _, marks in cells:
            count = len(marks)
            if count >= 2 and any('\n' in label for _, label in marks):
                main = max(main, count * 4.5 * mm)
            elif count > 2:
                main = max(main, count * 3.0 * mm)
        # Preserve the full row height for long frequency/site descriptions.
        extra = max(0.0, left_height - main - ah - lh)
        return _PreparedRow(left, cells, total, agreement, liability, main, ah, lh, extra)

    @classmethod
    def _rect(cls, c, x, y, w, h, fill=None):
        c.setStrokeColor(cls.LINE)
        c.setLineWidth(.35)
        if fill is not None:
            c.setFillColor(fill)
        c.rect(x, y, w, h, stroke=1, fill=int(fill is not None))

    @classmethod
    def _center(cls, c, text, x, y, w, h, *, size=None, bold=False, color=None):
        size = size or cls.FONT_SIZE_HEADER
        c.setFont(cls.FONT_BOLD_NAME if bold else cls.FONT_REGULAR_NAME, size)
        c.setFillColor(color or cls.TEXT)
        c.drawCentredString(x + w / 2, y + (h - size) / 2 + size * .17, str(text))

    @classmethod
    def _draw_shift_label(cls, c, label, x, y, w, h, *, size, color):
        first_line = label.split('\n', 1)[0]
        text_width = pdfmetrics.stringWidth(first_line, cls.FONT_BOLD_NAME, size)
        if text_width > w - 1.0:
            size *= (w - 1.0) / text_width
        if '\n' not in label:
            cls._center(c, label, x, y, w, h, size=size, bold=True, color=color)
            return
        shift, call = label.split('\n', 1)
        call_size = min(5.2, size * .85)
        # Fit the Thai label inside the existing cell, including small legend boxes.
        text_width = pdfmetrics.stringWidth(call, cls.FONT_BOLD_NAME, call_size)
        if text_width > w - 1.0:
            call_size *= (w - 1.0) / text_width
        upper, lower = size * 1.12, call_size * 1.25
        scale = min(1.0, (h - 1.0) / (upper + lower))
        size, call_size, upper, lower = (v * scale for v in (size, call_size, upper, lower))
        bottom = y + (h - upper - lower) / 2
        cls._center(c, shift, x, bottom + lower, w, upper, size=size, bold=True, color=color)
        cls._center(c, call, x, bottom, w, lower, size=call_size, bold=True, color=color)

    @classmethod
    def _draw_paragraphs(cls, c, ps, x, y, w, h, *, center=False):
        width = w - 2 * cls.PAD
        height = cls._measure(ps, width)
        top = y + (h + height) / 2
        for p in ps:
            _, ph = p.wrap(width, cls.PAGE_HEIGHT)
            if center:
                # Use Paragraph alignment, not centering a full-width flowable.
                p.style.alignment = 1
                p.wrap(width, cls.PAGE_HEIGHT)
            p.drawOn(c, x + cls.PAD, top - ph)
            top -= ph

    @classmethod
    def _draw_header(cls, c, top, year, month):
        h1, h2 = 6 * mm, 7 * mm
        x, y = cls.MARGIN, top - h1 - h2
        fill = colors.HexColor('#f2f2f2')
        for label, w in zip(('ลำดับ', 'รหัส / ประเภท', 'จุดรักษาการณ์', 'ความถี่การตรวจ'), cls.LEFT_WIDTHS[:4]):
            cls._rect(c, x, y, w, h1 + h2, fill)
            if label == 'รหัส / ประเภท':
                cls._center(c, 'รหัส', x, y + h2, w, h1, bold=True)
                c.line(x + 2, y + h2, x + w - 2, y + h2)
                cls._center(c, 'ประเภท', x, y, w, h2)
            else:
                cls._center(c, label, x, y, w, h1 + h2, bold=True)
            x += w
        required = sum(cls.LEFT_WIDTHS[4:])
        cls._rect(c, x, y + h2, required, h1, fill)
        cls._center(c, 'จุดต้องตรวจ', x, y + h2 + h1 / 2, required, h1 / 2, bold=True, size=6)
        cls._center(c, '(เป้าหมายการตรวจ)', x, y + h2, required, h1 / 2, size=5.5)
        for s, w in zip(('วัน (D)', 'คืน (N)'), cls.LEFT_WIDTHS[4:]):
            cls._rect(c, x, y, w, h2, fill)
            cls._center(c, s, x, y, w, h2, size=6, bold=True)
            x += w
        cls._rect(c, x, y + h2, 31 * cls.DAY_WIDTH, h1, fill)
        cls._center(c, f'ประจำเดือน {MONTHS[month - 1]} {year + 543}', x, y + h2, 31 * cls.DAY_WIDTH, h1, size=10, bold=True)
        end = calendar.monthrange(year, month)[1]
        for d in range(1, 32):
            weekday = date(year, month, d).weekday() if d <= end else None
            cls._rect(c, x, y, cls.DAY_WIDTH, h2, fill if weekday is not None else colors.HexColor('#eef0f3'))
            color = colors.HexColor('#c45562') if weekday in (5, 6) else cls.TEXT
            cls._center(c, d, x, y + h2 / 2, cls.DAY_WIDTH, h2 / 2, size=6.3, bold=True, color=color)
            cls._center(c, SHORT_WEEKDAYS[weekday] if weekday is not None else '-', x, y, cls.DAY_WIDTH, h2 / 2, size=5.5, color=color)
            x += cls.DAY_WIDTH
        cls._rect(c, x, y, cls.TOTAL_WIDTH, h1 + h2, fill)
        cls._center(c, 'รวม', x, y, cls.TOTAL_WIDTH, h1 + h2, bold=True)
        return y

    @classmethod
    def _draw_row(cls, c, row, top):
        x, bottom = cls.MARGIN, top - row.height
        for i, (ps, w) in enumerate(zip(row.left, cls.LEFT_WIDTHS)):
            cls._rect(c, x, bottom, w, row.height, colors.white)
            cls._draw_paragraphs(c, ps, x, bottom, w, row.height, center=i in (0, 4, 5))
            x += w
        grid_start = x
        main_y = top - row.main_height
        for day in range(31):
            w = cls.DAY_WIDTH
            if day >= len(row.cells):
                cls._rect(c, x, main_y, w, row.main_height, colors.HexColor('#f7f8fa'))
                c.saveState()
                path = c.beginPath(); path.rect(x, main_y, w, row.main_height)
                c.clipPath(path, stroke=0, fill=0)
                c.setStrokeColor(colors.HexColor('#e9edf2')); c.setLineWidth(.7)
                offset = -row.main_height
                while offset < w:
                    c.line(x + offset, main_y, x + offset + row.main_height, top)
                    offset += 4
                c.restoreState()
            else:
                band, marks = row.cells[day]
                cls._rect(c, x, main_y, w, row.main_height, colors.HexColor(PALETTE['overdue'][0]) if band else colors.white)
                for idx, (state, label) in enumerate(marks):
                    mh = row.main_height / len(marks)
                    my = top - (idx + 1) * mh
                    bg, fg = PALETTE[state]
                    cls._rect(c, x, my, w, mh, colors.HexColor(bg))
                    if label:
                        cls._draw_shift_label(c, label, x, my, w, mh, size=cls.FONT_SIZE_SHIFT if len(marks) == 1 else 5.7, color=colors.HexColor(fg))
                    if idx:
                        c.setStrokeColor(colors.HexColor('#111827')); c.setLineWidth(.45)
                        c.line(x, my + mh, x + w, my + mh)
            x += w
        cls._rect(c, x, main_y, cls.TOTAL_WIDTH, row.main_height, colors.HexColor('#fafbfd'))
        cls._center(c, row.total, x, main_y, cls.TOTAL_WIDTH, row.main_height, size=8, bold=True)
        note_w = 31 * cls.DAY_WIDTH + cls.TOTAL_WIDTH
        y = main_y - row.agreement_height
        cls._rect(c, grid_start, y, note_w, row.agreement_height, colors.white)
        cls._draw_paragraphs(c, [row.agreement], grid_start, y, note_w, row.agreement_height)
        liability_y = y - row.liability_height
        cls._rect(c, grid_start, liability_y, note_w, row.liability_height, colors.white)
        cls._draw_paragraphs(c, [row.liability], grid_start, liability_y, note_w, row.liability_height)
        # Fill excess space below the notes without stretching the calendar.
        if row.extra_height > 0:
            cls._rect(c, grid_start, bottom, note_w, row.extra_height, colors.white)
        return bottom

    @classmethod
    def _draw_footer(cls, c, page, pages, *, include_other=False):
        if include_other:
            cls._draw_combined_footer(c, page, pages)
            return
        x = cls.MARGIN
        c.setFont(cls.FONT_BOLD_NAME, 6.2); c.setFillColor(cls.TEXT)
        c.drawString(x, 15.7 * mm, 'รหัสกะ: D = กลางวัน | N = กลางคืน')
        legend = [('completed', 'เขียวเข้ม = ตรวจเรียบร้อย เข้างาน-ออกงาน'),
                  ('completed_call', 'เขียวเข้ม = ตรวจแล้ว (โทร)'),
                  ('checkin', 'เขียวอ่อน = เข้างาน แล้ว ยังไม่ ออกงาน (ผู้บังคับบัญชาตรวจสอบเหตุผลที่ไม่ลงเวลา)'),
                  ('missed', 'แดงอ่อน = รอบแรกที่ขาด ยังไม่ตรวจตามแผน'),
                  ('overdue', 'แดงเข้ม = ขาดตรวจต่อเนื่อง เลยกำหนดตามรอบ'),
                  ('scheduled', 'เทา = มีแผน แต่ยังไม่ถึงวันตรวจ')]
        # Flow legend across two lines; width measured using the selected font.
        y = 11.7 * mm
        c.setFont(cls.FONT_REGULAR_NAME, 5.8)
        for state, label in legend:
            is_call = state == 'completed_call'
            box_w, box_h = (15, 11.5) if is_call else (8, 8)
            text_offset = 2 * (box_w + 1) + 2
            length = pdfmetrics.stringWidth(label, cls.FONT_REGULAR_NAME, 5.8) + text_offset + 8
            if x + length > cls.PAGE_WIDTH - cls.MARGIN:
                x = cls.MARGIN; y -= 3.4 * mm
            bg, fg = PALETTE['completed' if is_call else state]
            for idx, s in enumerate(('D', 'N')):
                xx = x + idx * (box_w + 1)
                yy = y - 3.5 if is_call else y - 2
                cls._rect(c, xx, yy, box_w, box_h, colors.HexColor(bg))
                cls._draw_shift_label(c, s + '\n(โทร)' if is_call else s, xx, yy, box_w, box_h,
                                      size=5.5, color=colors.HexColor(fg))
            c.setFont(cls.FONT_REGULAR_NAME, 5.8); c.setFillColor(cls.TEXT)
            c.drawString(x + text_offset, y, label)
            x += length
        c.setFont(cls.FONT_REGULAR_NAME, 6); c.setFillColor(cls.TEXT)
        c.drawString(cls.MARGIN, 4.5 * mm, 'ไม่มีแผน = ช่องว่าง')
        c.drawRightString(cls.PAGE_WIDTH - cls.MARGIN, 4.5 * mm, f'{page}/{pages}')

    @classmethod
    def _combined_legend_lines(cls):
        # Flow all entries together, including R immediately after gray D/N.
        # Only wrap when the next entire entry does not fit in the page width.
        entries = [
            ('completed', ('D', 'N'), 'เขียวเข้ม = ตรวจเรียบร้อย เข้างาน-ออกงาน'),
            ('completed', ('D\n(โทร)', 'N\n(โทร)'), 'เขียวเข้ม = ตรวจแล้ว (โทร)'),
            ('checkin', ('D', 'N'), 'เขียวอ่อน = เข้างาน แล้ว ยังไม่ ออกงาน (ผู้บังคับบัญชาตรวจสอบเหตุผลที่ไม่ลงเวลา)'),
            ('missed', ('D', 'N'), 'แดงอ่อน = รอบแรกที่ขาด ยังไม่ตรวจตามแผน'),
            ('overdue', ('D', 'N'), 'แดงเข้ม = ขาดตรวจต่อเนื่อง เลยกำหนดตามรอบ'),
            ('scheduled', ('D', 'N'), 'เทา = มีแผน แต่ยังไม่ถึงวันตรวจ'),
            ('completed', ('D+R1', 'N+R1'), 'ตรวจตามแผนสำเร็จและงานติดตาม / มอบหมายตรวจครบ 1 ครั้ง'),
            ('checkin', ('D+R1', 'N+R1'), 'ตรวจตามแผนและงานติดตาม / มอบหมายเข้าตรวจแล้วแต่ยังไม่ออก 1 ครั้ง'),
            ('completed', ('D(R1)', 'N(R1)'), 'งานติดตาม / มอบหมาย ตรวจเข้า-ออกครบ 1 ครั้ง โดยไม่มีผลตรวจตามแผนสำเร็จที่แสดง'),
            ('checkin', ('D(R1)', 'N(R1)'), 'งานติดตาม / มอบหมาย เข้าตรวจแล้วแต่ยังไม่ออก 1 ครั้ง'),
            (None, (), 'R = จำนวนครั้งที่ตรวจติดตาม / มอบหมาย (รวมคนเดิมตรวจซ้ำ เริ่มที่ R1) นับในคอลัมน์รวมตามตัวกรองที่เลือก'),
        ]
        lines, line, used = [], [], 0.0
        for state, marks, label in entries:
            is_call = any('\n' in mark for mark in marks)
            box_w = (15 if is_call else max(8, max((pdfmetrics.stringWidth(mark, cls.FONT_BOLD_NAME, 5.5) + 3
                                                    for mark in marks), default=0)))
            box_h = 11.5 if is_call else 8
            offset = len(marks) * (box_w + 1) + 2 if marks else 0
            length = offset + pdfmetrics.stringWidth(label, cls.FONT_REGULAR_NAME, 5.8) + 8
            if line and used + length > cls.TABLE_WIDTH:
                lines.append(line)
                line, used = [], 0.0
            line.append((state, marks, label, box_w, box_h, offset, length))
            used += length
        if line:
            lines.append(line)
        return lines

    @classmethod
    def _footer_body_bottom(cls, include_other):
        if not include_other:
            return cls.BODY_BOTTOM
        # Last text baseline at 4.5 mm; 13 pt row spacing accommodates call
        # boxes. Reserve the same measured legend height on every page.
        return max(cls.BODY_BOTTOM, 4.5 * mm + 13 * (len(cls._combined_legend_lines()) + 1) + 11)

    @classmethod
    def _draw_combined_footer(cls, c, page, pages):
        lines = cls._combined_legend_lines()
        bottom = 4.5 * mm
        c.setFont(cls.FONT_BOLD_NAME, 6.2); c.setFillColor(cls.TEXT)
        c.drawString(cls.MARGIN, bottom + 13 * (len(lines) + 1), 'รหัสกะ: D = กลางวัน | N = กลางคืน')
        for idx, line in enumerate(lines):
            y = bottom + 13 * (len(lines) - idx)
            x = cls.MARGIN
            for state, marks, label, box_w, box_h, offset, length in line:
                if state is not None:
                    bg, fg = PALETTE[state]
                    for j, mark in enumerate(marks):
                        xx = x + j * (box_w + 1)
                        yy = y - (3.5 if '\n' in mark else 2)
                        cls._rect(c, xx, yy, box_w, box_h, colors.HexColor(bg))
                        cls._draw_shift_label(c, mark, xx, yy, box_w, box_h, size=5.5, color=colors.HexColor(fg))
                c.setFont(cls.FONT_REGULAR_NAME, 5.8); c.setFillColor(cls.TEXT)
                c.drawString(x + offset, y, label)
                x += length
        c.setFont(cls.FONT_REGULAR_NAME, 6); c.setFillColor(cls.TEXT)
        c.drawString(cls.MARGIN, bottom, 'ไม่มีผลตรวจที่เลือกแสดงและไม่มีแผนที่เลือกแสดง = ช่องว่าง')
        c.drawRightString(cls.PAGE_WIDTH - cls.MARGIN, bottom, f'{page}/{pages}')

    @classmethod
    def _scope(cls, db, filters):
        options = InspectionSummaryService.get_filter_options(db=db)
        department = next((o.name for o in options.departments if o.id == filters.department_id), f'ภาค {filters.department_id}')
        division = next((o.name for o in options.divisions if o.id == filters.division_id and o.department_id == filters.department_id), f'เขต {filters.division_id}')
        route = next((o.name for o in options.routes if o.id == filters.route_id and o.department_id == filters.department_id and o.division_id == filters.division_id), f'เส้นทาง {filters.route_id}' if filters.route_id else 'ทุกเส้นทาง')
        unit = f' | รหัส {filters.contract_code}' if filters.contract_code else ''
        return f'{department} | {division} | {route}{unit} | {MONTHS[filters.month - 1]} {filters.year + 543}'

    @classmethod
    def _fetch_rows(cls, db, filters, is_cancelled):
        rows = []
        page = 1
        ids = set()
        total = None
        while True:
            cls._raise_if_cancelled(is_cancelled)
            response = InspectionSummaryService.get_monthly_report(
                db=db, **filters.model_dump(exclude={'include_planned'}), page=page, page_size=100)
            if total is None:
                total = response.total
            if response.total != total:
                raise InspectionSummaryPdfBuildError('จำนวนข้อมูลรายงานเปลี่ยนระหว่างการสร้าง PDF กรุณาสร้างใหม่')
            for row in response.rows:
                if row.route_site_location_id in ids:
                    raise InspectionSummaryPdfBuildError('พบข้อมูลหน่วยงานซ้ำระหว่างการโหลดรายงาน กรุณาสร้างใหม่')
                ids.add(row.route_site_location_id); rows.append(row)
            if page >= response.total_pages:
                break
            if not response.rows:
                raise InspectionSummaryPdfBuildError('โหลดข้อมูลรายงานไม่ครบทุกหน้า')
            page += 1
        if len(rows) != total:
            raise InspectionSummaryPdfBuildError('โหลดข้อมูลรายงานไม่ครบทุกหน้า')
        return rows

    @classmethod
    def build_inspection_summary_pdf(cls, *, db: Session, filters: InspectionSummaryExportFilter,
                                     output_path: Path, include_images: bool = False,
                                     progress_callback: ProgressCallback | None = None,
                                     is_cancelled: CancelledCallback | None = None) -> InspectionSummaryPdfBuildResult:
        """Worker contract: return filename, bytes and unit count; never update Job here."""
        output_path = Path(output_path)
        temp_path = output_path.with_name(f'.{output_path.name}.{uuid4().hex}.tmp')
        published = False
        last_cancel_check_at: float | None = None
        last_progress_at: float | None = None

        def cancelled_throttled(*, force: bool = False) -> bool:
            nonlocal last_cancel_check_at
            if is_cancelled is None:
                return False
            now = monotonic()
            if (not force and last_cancel_check_at is not None
                    and now - last_cancel_check_at < cls.CANCELLATION_INTERVAL_SECONDS):
                return False
            cancelled = is_cancelled()
            last_cancel_check_at = monotonic()
            return cancelled

        def check_cancelled(*, force: bool = False) -> None:
            cls._raise_if_cancelled(lambda: cancelled_throttled(force=force))

        def report_progress(processed: int, total: int, *, force: bool = False) -> None:
            nonlocal last_progress_at
            if progress_callback is None:
                return
            now = monotonic()
            if (not force and last_progress_at is not None
                    and now - last_progress_at < cls.PROGRESS_INTERVAL_SECONDS):
                return
            progress_callback(processed, total)
            last_progress_at = monotonic()

        try:
            check_cancelled(force=True)
            if include_images:
                raise InspectionSummaryPdfBuildError('รายงาน MO-AO-F008 ไม่รองรับการแนบรูปภาพ')
            if not filters.include_planned and not filters.include_other:
                raise InspectionSummaryPdfBuildError('กรุณาเลือกประเภทรายงานอย่างน้อย 1 รายการ')
            rows = cls._fetch_rows(db, filters, cancelled_throttled)
            if not rows:
                raise InspectionSummaryPdfNoDataError('ไม่พบข้อมูลรายงานตามเงื่อนไขที่เลือก')
            total = len(rows)
            report_progress(0, total, force=True)
            cls._register_thai_fonts()
            scope = cls._scope(db, filters)
            # Use the same business date for all rows, independent of server timezone.
            today = datetime.now(timezone(timedelta(hours=7))).date()
            scope_p = cls._paragraph(scope, cls.TABLE_WIDTH, size=7)
            scope_h = scope_p.wrap(cls.TABLE_WIDTH, cls.PAGE_HEIGHT)[1]
            header_top = cls.PAGE_HEIGHT - 12 * mm - scope_h - 2 * mm
            capacity = header_top - cls.HEADER_HEIGHT - cls._footer_body_bottom(filters.include_other)
            pages = [[]]
            used = 0.0
            for number, row in enumerate(rows, 1):
                check_cancelled()
                prepared = cls._prepare_row(row, number, filters.year, filters.month, today,
                                            include_planned=filters.include_planned, include_other=filters.include_other)
                if prepared.height > capacity:
                    raise InspectionSummaryPdfBuildError(f'รายละเอียดหน่วยงานลำดับ {number} ยาวเกินพื้นที่กระดาษ A4')
                if used + prepared.height > capacity:
                    pages.append([]); used = 0.0
                pages[-1].append(prepared); used += prepared.height
            output_path.parent.mkdir(parents=True, exist_ok=True)
            c = Canvas(str(temp_path), pagesize=cls.PAGE_SIZE, pageCompression=1)
            c.setTitle('ใบแสดงสถิติการตรวจจุดและควบคุมคุณภาพ (MO-AO-F008)')
            c.setAuthor('GUTS-ESS')
            processed = 0
            for pno, page in enumerate(pages, 1):
                check_cancelled()
                c.setFont(cls.FONT_BOLD_NAME, 12); c.setFillColor(cls.TEXT)
                c.drawString(cls.MARGIN, cls.PAGE_HEIGHT - 10 * mm, 'ใบแสดงสถิติการตรวจจุดและควบคุมคุณภาพ')
                c.setFont(cls.FONT_REGULAR_NAME, 8)
                c.drawRightString(cls.PAGE_WIDTH - cls.MARGIN, cls.PAGE_HEIGHT - 10 * mm, 'MO-AO-F008')
                scope_p.drawOn(c, cls.MARGIN, header_top + 2 * mm)
                y = cls._draw_header(c, header_top, filters.year, filters.month)
                for row in page:
                    check_cancelled()
                    y = cls._draw_row(c, row, y)
                    processed += 1
                    if processed < total:
                        report_progress(processed, total)
                cls._draw_footer(c, pno, len(pages), include_other=filters.include_other); c.showPage()
            check_cancelled(force=True)
            c.save()
            check_cancelled(force=True)
            size = temp_path.stat().st_size
            if size <= 0:
                raise InspectionSummaryPdfBuildError('ไฟล์ PDF ที่สร้างมีขนาด 0 byte')
            temp_path.replace(output_path)
            published = True
            check_cancelled(force=True)
            report_progress(total, total, force=True)
            return InspectionSummaryPdfBuildResult(
                download_filename=f'MO-AO-F008_{filters.month:02d}-{filters.year + 543}_{datetime.now():%Y%m%d_%H%M%S}.pdf',
                file_size_bytes=size, report_row_count=total)
        except (InspectionSummaryPdfBuildError, InspectionSummaryPdfCancelledError, InspectionSummaryPdfNoDataError):
            if published:
                output_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if published:
                output_path.unlink(missing_ok=True)
            logger.exception('Inspection Summary PDF build failed')
            raise InspectionSummaryPdfBuildError('ไม่สามารถสร้างไฟล์ PDF รายงาน MO-AO-F008 ได้') from exc
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                logger.warning('Cannot remove partial Inspection Summary PDF: %s', temp_path)
