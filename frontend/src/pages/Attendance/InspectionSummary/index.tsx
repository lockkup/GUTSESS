// src/pages/Attendance/InspectionSummary/index.tsx
// MO-AO-F008 — แสดงข้อมูลจริงจาก API และ PDF Export Job

import { Fragment, useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import {
  faArrowLeft,
  faFilePdf,
  faPenToSquare,
  faMagnifyingGlass,
  faRotateLeft,
} from "@fortawesome/free-solid-svg-icons";
import {
  inspectionSummaryService,
  type InspectionSummaryDay,
  type InspectionSummaryEvent,
  type InspectionSummaryExportResponse,
  type InspectionSummaryFilterOptions,
  type InspectionSummaryResponse,
  type InspectionSummaryRulePeriod,
} from "@/services/inspectionSummary.service";
import CheckpointMapModal, {
  type CheckpointMapLocation,
  type CheckpointMapDetailsUpdatePayload,
} from "@/components/CheckpointMapModal";
import LoadingModal from "@/components/LoadingModal";
import styles from "./InspectionSummary.module.css";

export type InspectionSummaryRow = {
  id: string;
  locationId?: number;
  departmentId?: number;
  divisionId?: number;
  routeId?: number;
  code: string;
  category: string;
  siteName: string;
  supervisor?: string | null;
  telephone?: string | null;
  startDate?: string | null;
  frequency: string;
  requiredDay: string | number;
  requiredNight: string | number;
  specialAgreement?: string | null;
  liabilityAmount?: string | null;
  days?: InspectionSummaryDay[];
  events?: InspectionSummaryEvent[];
  completedTotal?: number;
  frequencySource?: string;
  inspectionMode?: string | null;
  rulePeriods?: InspectionSummaryRulePeriod[];
  requiresCall?: boolean;
  hasCallRecord?: boolean;
};

type Props = {
  /** ใช้เชื่อมกลับหน้า Home ผ่าน App.tsx ภายหลัง */
  onBack?: () => void;
  /** Optional legacy prop: supplied rows override API fetch. */
  rows?: InspectionSummaryRow[];
};

type ReportFilters = {
  includePlanned: boolean;
  includeOther: boolean;
  field: string;
  division: string;
  route: string;
  unitCode: string;
  month: string;
  year: string;
};

function getDefaultFilters(): ReportFilters {
  const now = new Date();

  return {
    includePlanned: true,
    includeOther: false,
    field: "",
    division: "",
    route: "",
    unitCode: "",
    month: String(now.getMonth() + 1),
    year: String(now.getFullYear() + 543),
  };
}

const MONTH_NAMES = [
  "มกราคม",
  "กุมภาพันธ์",
  "มีนาคม",
  "เมษายน",
  "พฤษภาคม",
  "มิถุนายน",
  "กรกฎาคม",
  "สิงหาคม",
  "กันยายน",
  "ตุลาคม",
  "พฤศจิกายน",
  "ธันวาคม",
];

const WEEKDAY_NAMES = ["อา", "จ", "อ", "พ", "พฤ", "ศ", "ส"];
const DAYS = Array.from({ length: 31 }, (_, index) => index + 1);

const EMPTY_OPTIONS: InspectionSummaryFilterOptions = {
  departments: [], divisions: [], routes: [], units: [],
};

// กรองตัวเลือกซ้ำตาม ID ที่ใช้เป็น value จริง ไม่แก้ข้อมูลต้นทาง
function uniqueBy<T>(items: readonly T[], getKey: (item: T) => string | number): T[] {
  const seen = new Set<string | number>();
  return items.filter((item) => {
    const key = getKey(item);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function thaiDate(value: string | null | undefined): string {
  if (!value) return "-";
  const [year, month, day] = value.split("-").map(Number);
  if (!year || !month || !day) return value;
  return `${String(day).padStart(2, "0")}/${String(month).padStart(2, "0")}/${year + 543}`;
}

function mapApiRow(item: InspectionSummaryResponse["rows"][number]): InspectionSummaryRow {
  return {
    id: String(item.route_site_location_id),
    locationId: item.location_id,
    departmentId: item.department_id,
    divisionId: item.division_id,
    routeId: item.route_id,
    code: item.contract_code || "-",
    category: "-", // ประเภทหน่วยงานยังไม่มีแหล่งข้อมูลที่ยืนยันแล้ว
    siteName: item.location_name,
    supervisor: item.supervisor,
    telephone: item.telephone,
    startDate: thaiDate(item.effective_from),
    frequency: item.frequency,
    frequencySource: item.frequency_source,
    inspectionMode: item.inspection_mode,
    rulePeriods: item.rule_periods ?? [],
    requiresCall: item.requires_call,
    hasCallRecord: item.has_call_record,
    requiredDay: item.planned_day_total,
    requiredNight: item.planned_night_total,
    liabilityAmount: item.liability_amount,
    specialAgreement: item.location_detail,
    days: item.days,
    events: item.events,
    completedTotal: item.completed_total,
  };
}

function getDaysInMonth(buddhistYear: number, month: number): number {
  return new Date(buddhistYear - 543, month, 0).getDate();
}

function getWeekday(buddhistYear: number, month: number, day: number): number {
  return new Date(buddhistYear - 543, month - 1, day).getDay();
}

// ============================================================
// MO-AO-F008: Cut-off ตาม Rule Set ที่มีผลจริงในแต่ละวัน
// Backend ส่ง days[] ที่ตัด Assignment ของกฎเก่าหลังวันเปลี่ยนแล้ว
// - completed : เขียวเข้ม = ตรวจครบ
// - checkin   : เขียวอ่อน = เข้าตรวจแล้ว แต่ยังไม่ครบ
// - scheduled : เทา D/N สีดำ = มีแผนและวันตรวจยังมาไม่ถึง
// - missed    : แดงอ่อน = ถึงวันตรวจแล้ว แต่ยังไม่มีการเข้าตรวจ
// - overdue   : แดงเข้ม = ครบกำหนดรอบแล้ว แต่ไม่มีการเข้าตรวจ
// วันที่ไม่มีแผนจาก Backend ต้องว่าง ไม่ลากสถานะแดงจากวันก่อนหน้า
// ============================================================

type InspectionShift = 1 | 2;
type InspectionCellStatus =
  | "completed"
  | "checkin"
  | "scheduled"
  | "missed"
  | "overdue"
  | null;

function getISODate(year: number, month: number, day: number): string {
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function getTodayISO(): string {
  const today = new Date();
  return getISODate(today.getFullYear(), today.getMonth() + 1, today.getDate());
}

function getActiveRulePeriod(
  item: InspectionSummaryRow,
  dateISO: string,
): InspectionSummaryRulePeriod | null {
  // Rule Set อาจมีช่วง effective ทับซ้อนกัน: เลือกที่เริ่มมีผลล่าสุด
  // หากวันนั้นไม่มีข้อมูล Rule Set เก่า ให้คงแผน Legacy ที่ Backend ยืนยัน
  const matching = (item.rulePeriods ?? []).filter(
    (period) => period.effective_from <= dateISO &&
      (period.effective_to == null || dateISO <= period.effective_to),
  );
  if (matching.length === 0) return null;
  return matching.reduce((latest, period) => {
    if (period.effective_from !== latest.effective_from) {
      return period.effective_from > latest.effective_from ? period : latest;
    }
    if (period.version_no !== latest.version_no) {
      return period.version_no > latest.version_no ? period : latest;
    }
    return period.rule_set_id > latest.rule_set_id ? period : latest;
  });
}

function getModeForPlannedDate(
  item: InspectionSummaryRow,
  dateISO: string,
  scheduledEvents: InspectionSummaryEvent[],
): string | null {
  const period = getActiveRulePeriod(item, dateISO);
  if (period) return period.inspection_mode.trim().toUpperCase();

  // ก่อนช่วง Rule Set ใหม่: ไม่เอา inspection_mode ล่าสุดไปใช้ย้อนหลัง
  const historicalMode = scheduledEvents.find((event) => event.inspection_mode)?.inspection_mode;
  if (historicalMode) return historicalMode.trim().toUpperCase();

  // กรณีข้อมูล Legacy ที่ไม่มีประวัติ Rule Set ใด ๆ
  return item.rulePeriods?.length ? null : item.inspectionMode?.trim().toUpperCase() ?? null;
}

// แสดงโหมด SPLIT_MONTH ตามคำอธิบายจริงของระบบ:
// - SPLIT_MONTH: กำหนดผลัดได้ แต่ไม่กำหนดวันตรวจ (เลือกวันในช่วงได้)
// - SPLIT_MONTH_WEEKDAY: ผูกผลัดกับวันตรวจตามแผนจริง
// ห้ามเดาวัน/ผลัดจาก actual_date หรือผล Check-in; ใช้ planned Assignment เท่านั้น
function getSplitMonthScheduledWeekdays(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  fromDay: number,
  toDay: number,
): string[] {
  const thaiWeekdays = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];
  const monthEnd = new Date(year, month, 0).getDate();
  const lines: string[] = [];
  for (const [halfStart, halfEnd, halfLabel] of [
    [1, 15, "1–15"],
    [16, monthEnd, "16–สิ้นเดือน"],
  ] as const) {
    for (const shiftId of [1, 2] as const) {
      const weekdays = new Set<number>();
      for (const event of item.events ?? []) {
        if (event.status === "cancelled" || event.shift_id !== shiftId) continue;
        const day = Number(event.planned_date.slice(8, 10));
        if (day < Math.max(halfStart, fromDay) || day > Math.min(halfEnd, toDay)) continue;
        if (event.planned_date.slice(0, 7) !== getISODate(year, month, 1).slice(0, 7)) continue;
        const activePeriod = getActiveRulePeriod(item, event.planned_date);
        if (activePeriod && event.schedule_rule_set_id != null &&
            event.schedule_rule_set_id !== activePeriod.rule_set_id) continue;
        if (event.inspection_mode && event.inspection_mode.trim().toUpperCase() !== "SPLIT_MONTH_WEEKDAY") continue;
        if (getModeForPlannedDate(item, event.planned_date, [event]) !== "SPLIT_MONTH_WEEKDAY") continue;
        // พิจารณาเฉพาะ Assignment ที่มีแผนจริง ไม่ใช้วันที่ Check-in จริง
        const aggregate = item.days?.find((entry) => entry.day === day);
        if (aggregate && (shiftId === 1 ? aggregate.planned_day : aggregate.planned_night) <= 0) continue;
        weekdays.add(new Date(`${event.planned_date}T12:00:00`).getDay());
      }
      if (weekdays.size) {
        const days = [...weekdays].sort((a, b) => (a + 6) % 7 - (b + 6) % 7);
        lines.push(`${shiftId === 1 ? "กลางวัน" : "กลางคืน"} (${halfLabel}) : ${days.map((d) => thaiWeekdays[d]).join("/")}`);
      }
    }
  }
  return lines;
}

// Use the planned D/N shifts for this inspection mode and its effective date range.
// Do not infer the shift from actual check-in or reuse a replaced Rule Set.
function getPlannedFrequencyShifts(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  mode: string,
  fromDay: number,
  toDay: number,
): Set<InspectionShift> {
  const shifts = new Set<InspectionShift>();
  const monthEnd = new Date(year, month, 0).getDate();

  for (let day = Math.max(1, fromDay); day <= Math.min(toDay, monthEnd); day += 1) {
    const dateISO = getISODate(year, month, day);
    const activeRule = getActiveRulePeriod(item, dateISO);
    const plannedEvents = (item.events ?? []).filter((event) =>
      event.status !== "cancelled" && event.planned_date === dateISO &&
      (activeRule == null || event.schedule_rule_set_id == null ||
        event.schedule_rule_set_id === activeRule.rule_set_id),
    );
    if (getModeForPlannedDate(item, dateISO, plannedEvents) !== mode) continue;

    const aggregate = item.days?.find((entry) => entry.day === day);
    for (const shift of [1, 2] as const) {
      const hasPlan = aggregate
        ? (shift === 1 ? aggregate.planned_day : aggregate.planned_night) > 0
        : plannedEvents.some((event) => event.shift_id === shift);
      if (hasPlan) shifts.add(shift);
    }
  }
  return shifts;
}

function getFrequencyShiftDescription(shifts: Set<InspectionShift>): string | null {
  if (shifts.has(1) && shifts.has(2)) {
    return "ตรวจกลางวันหรือกลางคืน / ตรวจวันไหนก็ได้";
  }
  if (shifts.has(1)) return "ตรวจเฉพาะกลางวัน / ตรวจวันไหนก็ได้";
  if (shifts.has(2)) return "ตรวจเฉพาะกลางคืน / ตรวจวันไหนก็ได้";
  return null; // No confirmed plan: do not label as D/N by assumption.
}

// Remove any previous description immediately under the heading, whether the
// Backend provided one line or two, so only one description is displayed.
function readExistingFrequencyShiftDescription(
  lines: string[],
  headingIndex: number,
): { lastIndex: number; description: string | null } {
  const descriptions = new Set([
    "ตรวจกลางวันหรือกลางคืน / ตรวจวันไหนก็ได้",
    "ตรวจเฉพาะกลางวัน / ตรวจวันไหนก็ได้",
    "ตรวจเฉพาะกลางคืน / ตรวจวันไหนก็ได้",
    "กำหนดผลัด / ไม่กำหนดวันตรวจ",
  ]);
  const firstParts = new Set([
    "ตรวจกลางวันหรือกลางคืน",
    "ตรวจเฉพาะกลางวัน",
    "ตรวจเฉพาะกลางคืน",
  ]);
  let lastIndex = headingIndex;
  let description: string | null = null;
  while (lastIndex + 1 < lines.length) {
    const next = lines[lastIndex + 1].trim();
    const following = lines[lastIndex + 2]?.trim() ?? "";
    if (descriptions.has(next)) {
      description ??= next;
      lastIndex += 1;
    } else if (firstParts.has(next) && following === "/ ตรวจวันไหนก็ได้") {
      description ??= `${next} / ตรวจวันไหนก็ได้`;
      lastIndex += 2;
    } else if (next === "กำหนดผลัด" && following === "/ ไม่กำหนดวันตรวจ") {
      description ??= "กำหนดผลัด / ไม่กำหนดวันตรวจ";
      lastIndex += 2;
    } else {
      break;
    }
  }
  return { lastIndex, description };
}

// EXACT_7 / EXACT_15 / EXACT_MONTHLY: display the weekdays of confirmed planned
// Assignments in the matching Rule Set period, not actual check-in dates.
function getExactPlannedWeekdayLines(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  fromDay: number,
  toDay: number,
  mode: "EXACT_7" | "EXACT_15" | "EXACT_MONTHLY",
): string[] {
  const thaiWeekdays = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];
  const weekdayByShift: Record<InspectionShift, Set<number>> = {
    1: new Set<number>(),
    2: new Set<number>(),
  };
  const monthEnd = new Date(year, month, 0).getDate();

  for (let day = Math.max(1, fromDay); day <= Math.min(toDay, monthEnd); day += 1) {
    const dateISO = getISODate(year, month, day);
    const activeRule = getActiveRulePeriod(item, dateISO);
    const plannedEvents = (item.events ?? []).filter((event) =>
      event.status !== "cancelled" && event.planned_date === dateISO &&
      (activeRule == null || event.schedule_rule_set_id == null ||
        event.schedule_rule_set_id === activeRule.rule_set_id),
    );
    if (getModeForPlannedDate(item, dateISO, plannedEvents) !== mode) continue;

    const aggregate = item.days?.find((entry) => entry.day === day);
    const weekday = new Date(`${dateISO}T12:00:00`).getDay();
    for (const shift of [1, 2] as const) {
      const confirmedByAssignment = plannedEvents.some((event) => event.shift_id === shift);
      const hasOtherAssignment = (item.events ?? []).some((event) =>
        event.status !== "cancelled" && event.planned_date === dateISO && event.shift_id === shift,
      );
      // Use Backend's cut-off aggregate only when no Assignment for that shift
      // is available to check the matching Rule Set directly.
      const confirmedByAggregate = !hasOtherAssignment &&
        ((shift === 1 ? aggregate?.planned_day : aggregate?.planned_night) ?? 0) > 0;
      if (confirmedByAssignment || confirmedByAggregate) weekdayByShift[shift].add(weekday);
    }
  }

  return ([1, 2] as const).flatMap((shift) => {
    const weekdays = [...weekdayByShift[shift]]
      .sort((a, b) => (a + 6) % 7 - (b + 6) % 7)
      .map((day) => thaiWeekdays[day]);
    return weekdays.length
      ? [`${shift === 1 ? "กลางวัน" : "กลางคืน"} : ${weekdays.join("/")}`]
      : [];
  });
}

// Render frequency history for ALL 11 inspection modes from the Rule Set that
// was effective on each calendar day. A new mode is not required: changing D/N
// or planned weekdays within the same mode is also a Rule Set revision.
// This formatter affects text only; the colored daily cells use other functions.
const HISTORY_FREQUENCY_TITLES: Record<string, string> = {
  DAILY: "ตรวจทุกวัน",
  WEEKLY: "1 สัปดาห์",
  FLEXIBLE_7: "ภายในช่วง 7 วัน",
  FLEXIBLE_15: "ภายในช่วง 15 วัน",
  FLEXIBLE_MONTHLY: "ภายใน 1-สิ้นเดือน",
  FLEXIBLE_N: "กำหนดได้เอง",
  SPLIT_MONTH: "1–15 และ 16–สิ้นเดือน",
  SPLIT_MONTH_WEEKDAY: "1–15 และ 16–สิ้นเดือน ตามวันที่กำหนด",
  EXACT_7: "วันที่เริ่มนับไป 7 วัน",
  EXACT_15: "วันที่เริ่มนับไป 15 วัน",
  EXACT_MONTHLY: "วันที่เริ่มจนถึงสิ้นเดือน",
};

type FrequencyHistorySegment = {
  ruleSetId: number;
  mode: string;
  fromDay: number;
  toDay: number;
};

type FrequencyHistorySourceChunk = {
  mode: string;
  fromDay: number | null;
  toDay: number | null;
  marker: "current" | "old" | null;
  details: string[];
};

function getFrequencyHistorySourceChunks(frequency: string): FrequencyHistorySourceChunk[] {
  // The Backend can supply old/new weekday lines even if historical planned
  // Assignments are no longer included. Match by both mode and date interval;
  // never take the previous Rule Set's weekdays for the current Rule Set.
  const normalize = (value: string) => value.replace(/[–—]/g, "-").replace(/\s+/g, "");
  const modes = Object.entries(HISTORY_FREQUENCY_TITLES)
    .sort((a, b) => normalize(b[1]).length - normalize(a[1]).length);
  const chunks: FrequencyHistorySourceChunk[] = [];
  for (const originalLine of frequency.split("\n")) {
    const line = originalLine.trim();
    if (!line) continue;
    const normalized = normalize(line);
    const matched = modes.find(([, title]) => {
      const normalizedTitle = normalize(title);
      const rest = normalized.slice(normalizedTitle.length);
      return normalized.startsWith(normalizedTitle) && (rest === "" || rest.startsWith("("));
    });
    if (matched) {
      const range = line.match(/\((\d{1,2})\s*[-–]\s*(\d{1,2})\)/);
      chunks.push({
        mode: matched[0],
        fromDay: range ? Number(range[1]) : null,
        toDay: range ? Number(range[2]) : null,
        marker: /\(ปัจจุบัน\)/.test(line) ? "current" :
          /\(รอบก่อน(?:\s+\d+)?\)/.test(line) ? "old" : null,
        details: [],
      });
    } else if (chunks.length > 0 &&
      (/^กลาง(?:วัน|คืน)\s*(?:\([^)]*\))?\s*[:：]/.test(line) ||
       /^ตรวจ(?:เฉพาะกลางวัน|เฉพาะกลางคืน|กลางวันหรือกลางคืน)/.test(line) ||
       /^\/\s*ตรวจวันไหนก็ได้/.test(line) ||
       /^กำหนดผลัด(?:และวันตรวจ|\s*\/\s*ไม่กำหนดวันตรวจ)?$/.test(line) ||
       /^\/\s*ไม่กำหนดวันตรวจ/.test(line))) {
      chunks[chunks.length - 1].details.push(line);
    }
  }
  return chunks;
}

function getRuleSetHistoryDisplayFrequency(
  item: InspectionSummaryRow,
  year: number,
  month: number,
): string | null {
  const monthEnd = new Date(year, month, 0).getDate();
  const segments: FrequencyHistorySegment[] = [];
  let hadKnownRule = false;

  for (let day = 1; day <= monthEnd; day += 1) {
    const active = getActiveRulePeriod(item, getISODate(year, month, day));
    if (!active) {
      // No evidence before the first Rule Set: leave the old Backend text.
      // A gap in the middle of known rules is not a valid history segment.
      if (hadKnownRule) return null;
      continue;
    }
    hadKnownRule = true;
    const mode = active.inspection_mode.trim().toUpperCase();
    if (!HISTORY_FREQUENCY_TITLES[mode]) return null;
    const previous = segments[segments.length - 1];
    if (previous && previous.ruleSetId === active.rule_set_id &&
        previous.toDay === day - 1) {
      previous.toDay = day;
    } else {
      segments.push({ ruleSetId: active.rule_set_id, mode, fromDay: day, toDay: day });
    }
  }

  // No Rule Set revision in the displayed month: preserve the existing
  // single-mode formatting, including its mode-specific descriptions.
  if (segments.length < 2) return null;

  const sourceChunks = getFrequencyHistorySourceChunks(item.frequency);
  const thaiWeekdays = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];

  const detailLines = (segment: FrequencyHistorySegment, index: number): string[] => {
    const start = getISODate(year, month, segment.fromDay);
    const end = getISODate(year, month, segment.toDay);
    const confirmedEvents = (item.events ?? []).filter((event) => {
      if (event.status === "cancelled" || (event.shift_id !== 1 && event.shift_id !== 2) ||
          event.planned_date < start || event.planned_date > end) return false;
      if (getActiveRulePeriod(item, event.planned_date)?.rule_set_id !== segment.ruleSetId) return false;
      if (event.schedule_rule_set_id != null && event.schedule_rule_set_id !== segment.ruleSetId) return false;
      if (event.inspection_mode && event.inspection_mode.trim().toUpperCase() !== segment.mode) return false;
      const day = Number(event.planned_date.slice(8, 10));
      const aggregate = item.days?.find((entry) => entry.day === day);
      return !aggregate ||
        (event.shift_id === 1 ? aggregate.planned_day : aggregate.planned_night) > 0;
    });

    const matchingByRange = sourceChunks.filter((chunk) => chunk.mode === segment.mode &&
      chunk.fromDay === segment.fromDay && chunk.toDay === segment.toDay);
    const marker = index === segments.length - 1 ? "current" : index === 0 ? "old" : null;
    const matchingByMarker = marker ? sourceChunks.filter((chunk) =>
      chunk.mode === segment.mode && chunk.marker === marker) : [];
    const sameModeSegments = segments.filter((entry) => entry.mode === segment.mode);
    const sameModeChunks = sourceChunks.filter((chunk) => chunk.mode === segment.mode);
    const fallback = matchingByRange.length === 1 ? matchingByRange[0].details :
      matchingByMarker.length === 1 ? matchingByMarker[0].details :
        sameModeSegments.length === 1 && sameModeChunks.length === 1
          ? sameModeChunks[0].details : [];

    if (segment.mode === "DAILY" || segment.mode === "FLEXIBLE_N") return [];

    if (segment.mode === "WEEKLY" || segment.mode.startsWith("EXACT_")) {
      return ([1, 2] as const).flatMap((shift) => {
        const weekdays = [...new Set(confirmedEvents.filter((event) => event.shift_id === shift)
          .map((event) => new Date(`${event.planned_date}T12:00:00`).getDay()))]
          .sort((a, b) => (a + 6) % 7 - (b + 6) % 7)
          .map((weekday) => thaiWeekdays[weekday]);
        if (weekdays.length) {
          return [`${shift === 1 ? "กลางวัน" : "กลางคืน"} : ${weekdays.join("/")}`];
        }
        const prefix = shift === 1 ? /^กลางวัน\s*[:：]/ : /^กลางคืน\s*[:：]/;
        const supplied = fallback.find((line) => prefix.test(line));
        return supplied ? [supplied] : [];
      });
    }

    if (segment.mode === "SPLIT_MONTH_WEEKDAY") {
      const lines = ["กำหนดผลัดและวันตรวจ"];
      for (const [halfStart, halfEnd, halfName] of [
        [1, 15, "1–15"], [16, monthEnd, "16–สิ้นเดือน"],
      ] as const) {
        // A previous Rule Set may have ended before the second half of the month.
        // Its historical fallback must not add shifts outside its effective days.
        if (halfEnd < segment.fromDay || halfStart > segment.toDay) continue;
        for (const shift of [1, 2] as const) {
          const weekdays = [...new Set(confirmedEvents.filter((event) =>
            event.shift_id === shift &&
            Number(event.planned_date.slice(8, 10)) >= halfStart &&
            Number(event.planned_date.slice(8, 10)) <= halfEnd,
          ).map((event) => new Date(`${event.planned_date}T12:00:00`).getDay()))]
            .sort((a, b) => (a + 6) % 7 - (b + 6) % 7)
            .map((weekday) => thaiWeekdays[weekday]);
          const prefix = shift === 1
            ? new RegExp(`^กลางวัน\\s*\\(${halfName === "1–15" ? "1\\s*[-–]\\s*15" : "16\\s*[-–]\\s*สิ้นเดือน"}\\)\\s*[:：]`)
            : new RegExp(`^กลางคืน\\s*\\(${halfName === "1–15" ? "1\\s*[-–]\\s*15" : "16\\s*[-–]\\s*สิ้นเดือน"}\\)\\s*[:：]`);
          const supplied = fallback.find((line) => prefix.test(line));
          if (weekdays.length) {
            lines.push(`${shift === 1 ? "กลางวัน" : "กลางคืน"} (${halfName}) : ${weekdays.join("/")}`);
          } else if (supplied) {
            lines.push(supplied);
          }
        }
      }
      if (lines.length === 1) lines.push("ยังไม่มีข้อมูลวันและผลัดที่ยืนยันจากแผน");
      return lines;
    }

    // FLEXIBLE_7 / FLEXIBLE_15 / FLEXIBLE_MONTHLY / SPLIT_MONTH:
    // Keep the old free-day description semantics, but select shifts only
    // from the effective date range of this exact Rule Set version.
    const shifts = getPlannedFrequencyShifts(
      item, year, month, segment.mode, segment.fromDay, segment.toDay,
    );
    const confirmed = getFrequencyShiftDescription(shifts);
    const legacyShiftDescription = fallback.find((line) =>
      /^ตรวจ(?:เฉพาะกลางวัน|เฉพาะกลางคืน|กลางวันหรือกลางคืน)/.test(line));
    const legacyGenericDescription = fallback.find((line) =>
      /^กำหนดผลัด(?:\s*\/\s*ไม่กำหนดวันตรวจ)?$/.test(line));
    const restoredDescription = legacyShiftDescription &&
      !legacyShiftDescription.includes("/ ตรวจวันไหนก็ได้") &&
      fallback.some((line) => /^\/\s*ตรวจวันไหนก็ได้/.test(line))
      ? `${legacyShiftDescription} / ตรวจวันไหนก็ได้`
      : legacyShiftDescription;
    const description = confirmed ?? restoredDescription ?? legacyGenericDescription ??
      ((segment.mode === "FLEXIBLE_15" || segment.mode === "FLEXIBLE_MONTHLY" ||
        segment.mode === "SPLIT_MONTH") ? "กำหนดผลัด / ไม่กำหนดวันตรวจ" : null);
    return description ? [description] : [];
  };

  // Newest first, earliest last; middle versions show both date boundaries.
  return [...segments].reverse().map((segment, reverseIndex) => {
    const index = segments.length - reverseIndex - 1;
    const title = segment.mode === "SPLIT_MONTH_WEEKDAY"
      ? "1–15 และ 16–สิ้นเดือน" : HISTORY_FREQUENCY_TITLES[segment.mode];
    const from = thaiDate(getISODate(year, month, segment.fromDay));
    const to = thaiDate(getISODate(year, month, segment.toDay));
    const heading = reverseIndex === 0
      ? `${title} (ข้อมูลตั้งแต่ ${from})`
      : reverseIndex === segments.length - 1
        ? `${title} (ข้อมูลถึง ${to})`
        : `${title} (ข้อมูลตั้งแต่ ${from} ถึง ${to})`;
    return [heading, ...detailLines(segment, index)].join("\n");
  }).join("\n");
}

function getDisplayFrequency(
  item: InspectionSummaryRow,
  year: number,
  month: number,
): string {
  const history = getRuleSetHistoryDisplayFrequency(item, year, month);
  if (history !== null) return history;

  const original = item.frequency;
  const lines = original.split("\n");
  const result: string[] = [];
  const monthEnd = new Date(year, month, 0).getDate();

  for (let i = 0; i < lines.length; i += 1) {
    const trimmed = lines[i].trim();

    // EXACT_MONTHLY: show D/N weekday(s) from planned dates within this Rule Set.
    const exactMonthlyMatch = trimmed.match(
      /^วันที่เริ่มจนถึงสิ้นเดือน(?:\s*\((\d{1,2})\s*[-–]\s*(\d{1,2})\))?(?:\s*\((?:รอบก่อน(?:\s+\d+)?|ปัจจุบัน)\))?$/,
    );
    if (exactMonthlyMatch) {
      const fromDay = exactMonthlyMatch[1] ? Number(exactMonthlyMatch[1]) : 1;
      const toDay = exactMonthlyMatch[2] ? Number(exactMonthlyMatch[2]) : monthEnd;
      const weekdayLines = getExactPlannedWeekdayLines(
        item, year, month, fromDay, toDay, "EXACT_MONTHLY",
      );
      result.push(lines[i]);

      // Replace existing weekday lines if there are planned dates to confirm them.
      // Keep Backend text when this report cannot confirm any planned weekday.
      const existing: string[] = [];
      while (i + 1 < lines.length && /^กลาง(?:วัน|คืน)\s*[:：]/.test(lines[i + 1].trim())) {
        existing.push(lines[++i]);
      }
      result.push(...(weekdayLines.length ? weekdayLines : existing));
      continue;
    }

    // FLEXIBLE_7 / FLEXIBLE_15 / FLEXIBLE_MONTHLY / EXACT_7 / EXACT_15:
    // Preserve the title, Rule Set date interval, and history label.
    const flexibleOrExact = trimmed.match(
      /^(ภายในช่วง\s*(7|15)\s*วัน|วันที่เริ่มนับไป\s*(7|15)\s*วัน|ภายใน\s*1\s*[-–]\s*สิ้นเดือน)(?:\s*\((\d{1,2})\s*[-–]\s*(\d{1,2})\))?(?:\s*\((?:รอบก่อน(?:\s+\d+)?|ปัจจุบัน)\))?$/,
    );
    if (flexibleOrExact) {
      const mode = flexibleOrExact[2]
        ? `FLEXIBLE_${flexibleOrExact[2]}`
        : flexibleOrExact[3]
          ? `EXACT_${flexibleOrExact[3]}`
          : "FLEXIBLE_MONTHLY";
      const fromDay = flexibleOrExact[4] ? Number(flexibleOrExact[4]) : 1;
      const toDay = flexibleOrExact[5] ? Number(flexibleOrExact[5]) : monthEnd;

      // EXACT_7 / EXACT_15: weekdays are fixed by the actual planned Assignments.
      // Remove the old free-day description; never infer weekdays from Check-in.
      if (mode === "EXACT_7" || mode === "EXACT_15") {
        result.push(lines[i]);
        const weekdayLines = getExactPlannedWeekdayLines(
          item, year, month, fromDay, toDay, mode,
        );
        const existingDescription = readExistingFrequencyShiftDescription(lines, i);
        i = existingDescription.lastIndex;
        const existingWeekdays: string[] = [];
        while (i + 1 < lines.length && /^กลาง(?:วัน|คืน)\s*[:：]/.test(lines[i + 1].trim())) {
          existingWeekdays.push(lines[++i]);
        }
        result.push(...(weekdayLines.length > 0 ? weekdayLines : existingWeekdays));
        continue;
      }

      const plannedShifts = getPlannedFrequencyShifts(item, year, month, mode, fromDay, toDay);
      const existing = readExistingFrequencyShiftDescription(lines, i);
      const description = getFrequencyShiftDescription(plannedShifts) ??
        existing.description ??
        (mode === "FLEXIBLE_15" || mode === "FLEXIBLE_MONTHLY"
          ? "กำหนดผลัด / ไม่กำหนดวันตรวจ" : null);

      result.push(lines[i]);
      if (description) result.push(description);
      i = existing.lastIndex;
      continue;
    }

    // SPLIT_MONTH: free weekdays, but the D/N shift comes from the confirmed plan.
    // SPLIT_MONTH_WEEKDAY is unchanged and still displays its planned weekdays.
    const match = trimmed.match(/^1\s*[-–]\s*15\s*และ\s*16\s*[-–]\s*สิ้นเดือน(\s+ตามวันที่กำหนด)?(\s*\(\d{1,2}\s*[-–]\s*\d{1,2}\))?(\s*\((?:รอบก่อน(?:\s+\d+)?|ปัจจุบัน)\))?$/);
    if (!match) {
      result.push(lines[i]);
      continue;
    }

    const fixedWeekdays = Boolean(match[1]);
    const range = match[2] ?? "";
    const historyLabel = match[3] ?? "";
    const dateRange = range.match(/\((\d{1,2})\s*[-–]\s*(\d{1,2})\)/);
    const fromDay = dateRange ? Number(dateRange[1]) : 1;
    const toDay = dateRange ? Number(dateRange[2]) : monthEnd;
    result.push(`1–15 และ 16–สิ้นเดือน${range}${historyLabel}`);

    if (!fixedWeekdays) {
      const plannedShifts = getPlannedFrequencyShifts(
        item, year, month, "SPLIT_MONTH", fromDay, toDay,
      );
      const existing = readExistingFrequencyShiftDescription(lines, i);
      const description = getFrequencyShiftDescription(plannedShifts) ??
        existing.description ?? "กำหนดผลัด / ไม่กำหนดวันตรวจ";
      result.push(description);
      i = existing.lastIndex;
      continue;
    }

    result.push("กำหนดผลัดและวันตรวจ");
    // Existing SPLIT_MONTH_WEEKDAY logic: keep the Backend's planned weekdays.
    const supplied: string[] = [];
    while (i + 1 < lines.length &&
      /^กลาง(?:วัน|คืน)\s*\((?:1\s*[-–]\s*15|16\s*[-–]\s*สิ้นเดือน)\)\s*[:：]/.test(lines[i + 1].trim())) {
      supplied.push(lines[++i]);
    }
    // Do not mix the historical Rule Set with the current one.
    const planned = historyLabel ? [] : getSplitMonthScheduledWeekdays(item, year, month, fromDay, toDay);
    const suppliedKeys = new Set(supplied.map((line) => line.split(":")[0].trim()));
    const supplementary = planned.filter((line) => !suppliedKeys.has(line.split(":")[0].trim()));
    if (supplied.length > 0 || supplementary.length > 0) {
      result.push(...supplied, ...supplementary);
    } else {
      result.push("ยังไม่มีข้อมูลวันและผลัดที่ยืนยันจากแผน");
    }
  }

  return result.join("\n");
}

function getEventShift(event: InspectionSummaryEvent): number {
  // การตรวจทางโทรศัพท์ใช้ผลัดตามแผน ตรงกับ Backend
  if (event.completed_by_call) return event.shift_id;
  // ผลตรวจใช้กะจริงเมื่อมีค่า ตรงกับ Backend ที่รวม completed_day/completed_night
  return event.actual_shift_id === 1 || event.actual_shift_id === 2
    ? event.actual_shift_id
    : event.shift_id;
}

function hasCompletedCall(
  events: InspectionSummaryEvent[],
  shift: InspectionShift,
): boolean {
  return events.some((event) =>
    event.status !== "cancelled" && event.shift_id === shift &&
    event.counted_as_completed && event.completed_by_call,
  );
}

function hasCheckin(event: InspectionSummaryEvent): boolean {
  return Boolean(event.started_at || event.time_record_id != null);
}

// WEEKLY: วิเคราะห์สถานะทั้ง D และ N ในรอบ 1–7, 8–14, 15–21, 22–28,
// และรอบเศษ 29–สิ้นเดือน โดยใช้เฉพาะ Assignment ที่มีแผนจริงใน Rule Set
// หน่วยงานที่มี N ตรวจครบในสัปดาห์ จะไม่ทำให้ D ที่ขาดสัปดาห์นั้นเป็นแดงเข้ม
// ขาดทั้ง D และ N: ยังเป็นแดงอ่อนระหว่างรอวันตรวจ; เมื่อปิดรอบและไม่มี
// การตรวจครบ จึงเป็นแดงเข้มทั้งสองช่องที่มีแผน (วันอื่นต้องว่างตามเดิม)
type WeeklyShiftEvidence = {
  planned: boolean;
  completed: boolean;
  checkin: boolean;
  missed: boolean;
  pending: boolean;
};

type WeeklyWindowEvidence = {
  shifts: Record<InspectionShift, WeeklyShiftEvidence>;
  hasCompleted: boolean;
  hasPending: boolean;
  hasPlan: boolean;
};

function getWeeklyWindowEvidence(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  fromDay: number,
  toDay: number,
  todayISO: string,
  events: InspectionSummaryEvent[],
  ruleSetId: number | null,
): WeeklyWindowEvidence {
  const shifts: Record<InspectionShift, WeeklyShiftEvidence> = {
    1: { planned: false, completed: false, checkin: false, missed: false, pending: false },
    2: { planned: false, completed: false, checkin: false, missed: false, pending: false },
  };
  const monthEnd = new Date(year, month, 0).getDate();

  for (let day = fromDay; day <= Math.min(toDay, monthEnd); day += 1) {
    const dateISO = getISODate(year, month, day);
    const currentRule = getActiveRulePeriod(item, dateISO);
    // ไม่รวม Rule Set คนละรุ่นที่บังเอิญอยู่ในสัปดาห์เดียวกัน
    if (ruleSetId !== null && currentRule?.rule_set_id !== ruleSetId) continue;

    const aggregate = item.days?.find((entry) => entry.day === day);
    for (const shift of [1, 2] as const) {
      // แยกข้อมูลของ Rule Set ให้ถูกต้องเมื่อแก้ผลัด/วันตรวจกลางสัปดาห์
      const plannedEvents = events.filter(
        (event) => event.planned_date === dateISO && event.shift_id === shift &&
          (ruleSetId == null || event.schedule_rule_set_id == null ||
            event.schedule_rule_set_id === ruleSetId),
      );
      const plannedCount = shift === 1 ? aggregate?.planned_day : aggregate?.planned_night;
      const hasPlan = plannedCount !== undefined ? plannedCount > 0 : plannedEvents.length > 0;
      if (!hasPlan || getModeForPlannedDate(item, dateISO, plannedEvents) !== "WEEKLY") {
        continue;
      }

      const state = shifts[shift];
      state.planned = true;
      const resultEvents = events.filter(
        (event) => event.planned_date === dateISO && getEventShift(event) === shift &&
          (ruleSetId == null || event.schedule_rule_set_id == null ||
            event.schedule_rule_set_id === ruleSetId),
      );
      const completedCount = shift === 1 ? aggregate?.completed_day : aggregate?.completed_night;
      if ((completedCount ?? 0) > 0 || resultEvents.some((event) => event.counted_as_completed)) {
        state.completed = true;
      } else if (resultEvents.some(hasCheckin) || plannedEvents.some(hasCheckin)) {
        state.checkin = true;
      } else if (dateISO > todayISO) {
        state.pending = true;
      } else {
        state.missed = true;
      }
    }
  }

  return {
    shifts,
    hasCompleted: shifts[1].completed || shifts[2].completed,
    hasPending: shifts[1].pending || shifts[2].pending || shifts[1].checkin || shifts[2].checkin,
    hasPlan: shifts[1].planned || shifts[2].planned,
  };
}

// หน่วยงานที่มีแผนเฉพาะกะเดียว คงกติกาเดิม: ขาดรอบแรกแดงอ่อน
// ขาดต่อเนื่องรอบถัดไปแดงเข้ม และรีเซ็ตเมื่อกะนั้นตรวจครบ
function getWeeklySingleShiftMissedStatus(
  item: InspectionSummaryRow,
  selectedDate: string,
  shift: InspectionShift,
  year: number,
  month: number,
  todayISO: string,
  events: InspectionSummaryEvent[],
  ruleSetId: number | null,
): "missed" | "overdue" {
  let consecutive = 0;
  const monthEnd = new Date(year, month, 0).getDate();
  for (let day = 1; day <= monthEnd; day += 1) {
    const dateISO = getISODate(year, month, day);
    if (dateISO > selectedDate) break;
    const period = getActiveRulePeriod(item, dateISO);
    if (ruleSetId !== null && period?.rule_set_id !== ruleSetId) continue;
    const state = getWeeklyWindowEvidence(
      item, year, month, day, day, todayISO, events, ruleSetId,
    ).shifts[shift];
    if (!state.planned) continue;
    if (state.completed) consecutive = 0;
    else if (state.missed) consecutive += 1;
  }
  return consecutive > 1 ? "overdue" : "missed";
}

function getWeeklyMissedStatus(
  item: InspectionSummaryRow,
  selectedDate: string,
  shift: InspectionShift,
  year: number,
  month: number,
  todayISO: string,
  events: InspectionSummaryEvent[],
): "missed" | "overdue" {
  const selectedDay = Number(selectedDate.slice(8, 10));
  const monthEnd = new Date(year, month, 0).getDate();
  const fromDay = Math.floor((selectedDay - 1) / 7) * 7 + 1;
  const toDay = Math.min(fromDay + 6, monthEnd);
  const ruleSetId = getActiveRulePeriod(item, selectedDate)?.rule_set_id ?? null;
  const week = getWeeklyWindowEvidence(
    item, year, month, fromDay, toDay, todayISO, events, ruleSetId,
  );

  // วันที่ 29–31 เป็นเพียงเศษของช่วง 22–28 ไม่ใช่ WEEKLY รอบที่ 5
  // เมื่อช่วง 22–28 ตรวจสำเร็จแล้ว (เขียวเข้ม) หรือยังมี Check-in ค้าง
  // ห้ามยกระดับการขาดตรวจในเศษเดือนเป็นแดงเข้มโดยลำพัง
  if (fromDay === 29 && monthEnd > 28) {
    const priorWeek = getWeeklyWindowEvidence(
      item, year, month, 22, 28, todayISO, events, ruleSetId,
    );
    if (!priorWeek.hasPlan || priorWeek.hasCompleted || priorWeek.hasPending) {
      return "missed";
    }
  }

  // ยังต้องรักษากติกา WEEKLY ที่มีเพียงกะ D หรือ N อย่างเดียว
  // เช่น หน่วยงานที่ตรวจกลางวันทุกสัปดาห์และไม่มีแผนกลางคืน
  const monthlyEvidence = getWeeklyWindowEvidence(
    item, year, month, 1, monthEnd, todayISO, events, ruleSetId,
  );
  if (!monthlyEvidence.shifts[1].planned || !monthlyEvidence.shifts[2].planned) {
    return getWeeklySingleShiftMissedStatus(
      item, selectedDate, shift, year, month, todayISO, events, ruleSetId,
    );
  }

  // วันที่ 29–31 เป็นรอบเศษ: ถ้ารอบ 22–28 ขาดทั้ง D/N และไม่มี
  // ผลตรวจสำเร็จหรือ Check-in ค้างในรอบเศษ ให้เปลี่ยนช่องที่ขาดในรอบเศษ
  // เป็นแดงเข้มด้วยทันทีที่ทุก Assignment ของรอบเศษถึงวันที่กำหนดแล้ว
  // เช่น มีรอบเดียววันที่ 29: วันที่ 26 ยังแดงอ่อน, วันที่ 29 ไม่ตรวจ = แดงเข้ม
  if (fromDay === 29 && monthEnd > 28 && week.shifts[shift].missed &&
      !week.hasCompleted && !week.hasPending) {
    const priorWeek = getWeeklyWindowEvidence(
      item, year, month, 22, 28, todayISO, events, ruleSetId,
    );
    const priorBothMissed = priorWeek.shifts[1].planned && priorWeek.shifts[2].planned &&
      priorWeek.shifts[1].missed && priorWeek.shifts[2].missed &&
      !priorWeek.hasCompleted && !priorWeek.hasPending;
    if (priorBothMissed) return "overdue";
  }

  // การขาดของกะเดียวไม่ทำให้เป็นแดงเข้ม หากอีกกะตรวจครบในรอบเดียวกัน
  // ถ้า Check-in ค้างหรือยังมีวันที่ตรวจในอนาคต ต้องรอผลก่อน
  const bothMissed = week.shifts[1].planned && week.shifts[2].planned &&
    week.shifts[1].missed && week.shifts[2].missed &&
    !week.hasCompleted && !week.hasPending;
  if (!bothMissed || !week.shifts[shift].missed) return "missed";
  if (todayISO <= getISODate(year, month, toDay)) return "missed";

  // ช่วง 22–28 ต้องเช็ก Assignment ที่มีอยู่จริงในเศษ 29–31 ก่อน
  // หากยังมีรอบรอตรวจ ต้องไม่ตัดสินแดงเข้มก่อนถึงรอบนั้น
  // และหากมีผลเขียวเข้มในช่วงเศษ ให้คงแดงอ่อนของสัปดาห์ก่อน
  if (fromDay === 22 && monthEnd > 28) {
    const tail = getWeeklyWindowEvidence(
      item, year, month, 29, monthEnd, todayISO, events, ruleSetId,
    );
    if (tail.hasPlan && (tail.hasCompleted || tail.hasPending)) {
      // รอเฉพาะวันที่มีแผนจริง (29/30/31) ไม่รอให้สิ้นเดือนโดยไม่มีรอบ
      return "missed";
    }
  }

  return "overdue";
}

// WEEKLY: เดือนหนึ่งมี 4 ช่วงหลัก (1–7, 8–14, 15–21, 22–28)
// เมื่อช่วงที่มีแผนจริงไม่มีผลตรวจสำเร็จเลยทั้ง D/N และไม่มี Check-in ค้าง
// ให้ระบายสีแดงเข้มทั้งช่วง โดยคงเส้นแบ่งวันที่และแสดง D/N เฉพาะวันมีแผน
// เศษวันที่ 29–31 ไม่ใช่สัปดาห์ที่ 5: ใช้ตรวจปิดช่วง 22–28 เท่านั้น
// ถ้ามีรอบ 29–31 ต้องรอรอบสุดท้ายก่อน; หากไม่ตรวจ ขยายแถบถึงวันที่มีแผนสุดท้าย
// ห้ามขยายแถบผ่าน Rule Set อื่นที่เริ่มมีผลระหว่างช่วงนั้น
type WeeklyOverdueBand = { fromDay: number; toDay: number };

function getWeeklyOverdueBands(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  todayISO: string,
): WeeklyOverdueBand[] {
  const monthEnd = new Date(year, month, 0).getDate();
  const events = (item.events ?? []).filter((event) => event.status !== "cancelled");
  const bands: WeeklyOverdueBand[] = [];

  function hasSameRuleSet(fromDay: number, toDay: number): boolean {
    const first = getActiveRulePeriod(item, getISODate(year, month, fromDay));
    for (let day = fromDay + 1; day <= toDay; day += 1) {
      const current = getActiveRulePeriod(item, getISODate(year, month, day));
      if ((first?.rule_set_id ?? null) !== (current?.rule_set_id ?? null)) return false;
    }
    return true;
  }

  function hasMissedAllPlanned(week: WeeklyWindowEvidence): boolean {
    return week.hasPlan &&
      (week.shifts[1].missed || week.shifts[2].missed) &&
      !week.hasCompleted && !week.hasPending;
  }

  for (const fromDay of [1, 8, 15, 22]) {
    if (fromDay > monthEnd) break;
    const toDay = Math.min(fromDay + 6, monthEnd);
    if (!hasSameRuleSet(fromDay, toDay)) {
      // WEEKLY -> WEEKLY เปลี่ยน Rule Set ภายในสัปดาห์: ห้ามข้ามทั้งช่วง
      // แยกช่วงตามกฎที่มีผลจริง และตัดสินหลังสิ้นสุดสัปดาห์เดิมเท่านั้น
      if (todayISO <= getISODate(year, month, toDay)) continue;

      const segments: Array<{ fromDay: number; toDay: number; ruleSetId: number }> = [];
      for (let day = fromDay; day <= toDay; day += 1) {
        const dateISO = getISODate(year, month, day);
        const activeRule = getActiveRulePeriod(item, dateISO);
        // หากวันใดไม่มี Rule Set หรือเป็นโหมดอื่น ต้องไม่ระบายสีข้ามไป
        if (!activeRule || activeRule.inspection_mode.trim().toUpperCase() !== "WEEKLY") continue;
        const previous = segments[segments.length - 1];
        if (previous && previous.ruleSetId === activeRule.rule_set_id &&
            previous.toDay === day - 1) {
          previous.toDay = day;
        } else {
          segments.push({ fromDay: day, toDay: day, ruleSetId: activeRule.rule_set_id });
        }
      }

      for (const segment of segments) {
        const evidence = getWeeklyWindowEvidence(
          item, year, month, segment.fromDay, segment.toDay,
          todayISO, events, segment.ruleSetId,
        );
        if (!hasMissedAllPlanned(evidence)) continue;

        // กฎเดิมที่จบก่อนวันที่ 28 ไม่ขยายแถบไปทับกฎใหม่
        if (fromDay < 22 || monthEnd <= 28 || segment.toDay < 28) {
          bands.push({ fromDay: segment.fromDay, toDay: segment.toDay });
          continue;
        }

        // ช่วง 22–28: รอบเศษ 29–สิ้นเดือนเป็นส่วนปิดรอบเฉพาะกฎเดียวกัน
        if (!hasSameRuleSet(segment.fromDay, monthEnd)) {
          bands.push({ fromDay: segment.fromDay, toDay: segment.toDay });
          continue;
        }
        const tail = getWeeklyWindowEvidence(
          item, year, month, 29, monthEnd, todayISO, events, segment.ruleSetId,
        );
        if (!tail.hasPlan) {
          bands.push({ fromDay: segment.fromDay, toDay: segment.toDay });
          continue;
        }
        if (tail.hasCompleted || tail.hasPending ||
            (!tail.shifts[1].missed && !tail.shifts[2].missed)) continue;

        let lastPlannedDay = 28;
        for (let day = 29; day <= monthEnd; day += 1) {
          const dayEvidence = getWeeklyWindowEvidence(
            item, year, month, day, day, todayISO, events, segment.ruleSetId,
          );
          if (dayEvidence.hasPlan) lastPlannedDay = day;
        }
        if (todayISO >= getISODate(year, month, lastPlannedDay)) {
          bands.push({ fromDay: segment.fromDay, toDay: lastPlannedDay });
        }
      }
      continue;
    }

    const ruleSetId = getActiveRulePeriod(item, getISODate(year, month, fromDay))?.rule_set_id ?? null;
    const week = getWeeklyWindowEvidence(
      item, year, month, fromDay, toDay, todayISO, events, ruleSetId,
    );
    if (!hasMissedAllPlanned(week)) continue;

    // ช่วง 1–7, 8–14, 15–21 จะเป็นแดงเข้มหลังผ่านวันปิดช่วงเท่านั้น
    if (fromDay < 22) {
      if (todayISO > getISODate(year, month, toDay)) {
        bands.push({ fromDay, toDay });
      }
      continue;
    }

    // รอบที่ 4: ตรวจแผนจริงในวันที่ 29–31 ก่อน ไม่สร้างสัปดาห์ที่ 5
    if (monthEnd <= 28) {
      if (todayISO > getISODate(year, month, toDay)) bands.push({ fromDay, toDay });
      continue;
    }
    // หาก Rule Set เปลี่ยนในวันที่ 29–สิ้นเดือน ให้ประเมินเฉพาะเศษของ
    // Rule Set เดิม ไม่ทิ้งผลขาดตรวจของช่วง 22–28 ทั้งช่วง
    const tail = getWeeklyWindowEvidence(
      item, year, month, 29, monthEnd, todayISO, events, ruleSetId,
    );
    if (!tail.hasPlan) {
      if (todayISO > getISODate(year, month, 28)) {
        bands.push({ fromDay, toDay: 28 });
      }
      continue;
    }
    if (tail.hasCompleted || tail.hasPending) continue;
    if (!tail.shifts[1].missed && !tail.shifts[2].missed) continue;

    let lastPlannedDay = 28;
    for (let day = 29; day <= monthEnd; day += 1) {
      const evidence = getWeeklyWindowEvidence(
        item, year, month, day, day, todayISO, events, ruleSetId,
      );
      if (evidence.hasPlan) lastPlannedDay = day;
    }
    // หากรอบสุดท้ายเป็นวันที่ 29 จะตัดสินเมื่อถึงวันที่ 29 ได้
    if (todayISO >= getISODate(year, month, lastPlannedDay)) {
      bands.push({ fromDay, toDay: lastPlannedDay });
    }
  }
  return bands;
}

// EXACT_7 / EXACT_15 / EXACT_MONTHLY: ใช้ช่วงเริ่ม/สิ้นสุดจาก Rule Run จริง
// ไม่ตั้งต้นเป็น 1–7 หรือ 1–15 เอง เพราะวันที่อ้างอิงอาจเป็นวันใดก็ได้
// หากไม่มีข้อมูล Rule Run ครบ จะไม่อนุมานช่วงแดงเข้มขึ้นมาเอง
const EXACT_INSPECTION_MODES = new Set(["EXACT_7", "EXACT_15", "EXACT_MONTHLY"]);

type ExactRuleRunEvidence = {
  startDate: string;
  endDate: string;
  mode: string;
  ruleSetId: number | null;
  events: InspectionSummaryEvent[];
  hasEntered: boolean;
};

function getExactRuleRunEvidence(
  item: InspectionSummaryRow,
  year: number,
  month: number,
): ExactRuleRunEvidence[] {
  const monthStart = getISODate(year, month, 1);
  const monthEnd = getISODate(year, month, new Date(year, month, 0).getDate());
  const runs = new Map<string, ExactRuleRunEvidence>();

  for (const event of item.events ?? []) {
    if (event.status === "cancelled" || !event.rule_run_start_date || !event.rule_run_end_date) continue;
    if (event.rule_run_end_date < event.rule_run_start_date) continue;
    if (event.planned_date < monthStart || event.planned_date > monthEnd) continue;

    const activeRule = getActiveRulePeriod(item, event.planned_date);
    // Assignment จาก Rule Set ที่ถูกแทนที่ห้ามนำมาระบายสีของ Rule Set ใหม่
    if (activeRule && event.schedule_rule_set_id != null &&
        event.schedule_rule_set_id !== activeRule.rule_set_id) continue;

    const mode = getModeForPlannedDate(item, event.planned_date, [event]);
    if (mode == null || !EXACT_INSPECTION_MODES.has(mode)) continue;

    const plannedDay = Number(event.planned_date.slice(8, 10));
    const aggregate = item.days?.find((entry) => entry.day === plannedDay);
    if (aggregate && (event.shift_id === 1 ? aggregate.planned_day : aggregate.planned_night) <= 0) {
      continue;
    }

    const ruleSetId = activeRule?.rule_set_id ?? event.schedule_rule_set_id ?? null;
    // กลุ่มตามช่วงวัน + Rule Set เพื่อรวม D/N ในรอบเดียวกัน แม้มี run_id ต่างกัน
    const runKey = `${mode}:${event.rule_run_start_date}:${event.rule_run_end_date}:rule:${ruleSetId ?? "legacy"}`;

    let run = runs.get(runKey);
    if (run == null) {
      run = {
        startDate: event.rule_run_start_date,
        endDate: event.rule_run_end_date,
        mode,
        ruleSetId,
        events: [],
        hasEntered: false,
      };
      runs.set(runKey, run);
    }
    // ข้อมูลวันที่ไม่ตรงกันใน Rule Run เดียวกันไม่ควรถูกนำมารวมเป็นช่วงสมมติ
    if (run.startDate !== event.rule_run_start_date || run.endDate !== event.rule_run_end_date) {
      runs.delete(runKey);
      continue;
    }
    run.events.push(event);
    if (hasCheckin(event) || event.counted_as_completed) {
      run.hasEntered = true;
    }
  }

  return [...runs.values()].filter((run) => run.events.length > 0);
}

function getExactOverdueBands(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  todayISO: string,
): WeeklyOverdueBand[] {
  const monthStart = getISODate(year, month, 1);
  const monthEnd = getISODate(year, month, new Date(year, month, 0).getDate());
  const bands: WeeklyOverdueBand[] = [];

  for (const run of getExactRuleRunEvidence(item, year, month)) {
    // EXACT_MONTHLY starts again from the month's own reference date.
    // Its date range is handled separately using the effective planned days.
    if (run.mode === "EXACT_MONTHLY") continue;
    // สีแดงเต็มช่วงใช้เฉพาะรอบที่สิ้นสุดแล้ว และไม่มีแม้แต่ Check-in
    if (run.hasEntered || todayISO <= run.endDate) continue;
    // ต้องเห็นข้อมูลครบทั้งรอบในรายงานเดือนนี้ก่อน จึงสรุปว่าขาดตรวจทั้งรอบได้
    if (run.startDate < monthStart || run.endDate > monthEnd) continue;
    const durationDays = Math.round((Date.parse(`${run.endDate}T00:00:00Z`) -
      Date.parse(`${run.startDate}T00:00:00Z`)) / 86400000) + 1;
    // ถ้า Backend ส่งขอบเขตการ Generate ทั้งเดือนแทนขอบเขตรอบ 7/15 วัน
    // อย่าระบายแดงทั้งเดือนผิด ๆ โดยอ้างว่าเป็น EXACT_7 หรือ EXACT_15
    if (!Number.isFinite(durationDays) || durationDays < 1 ||
        (run.mode === "EXACT_7" && durationDays > 7) ||
        (run.mode === "EXACT_15" && durationDays > 15)) continue;

    let sameEffectiveRule = true;
    for (let day = Number(run.startDate.slice(8, 10));
      day <= Number(run.endDate.slice(8, 10)); day += 1) {
      const dateISO = getISODate(year, month, day);
      const period = getActiveRulePeriod(item, dateISO);
      // ห้ามลากสีแดงข้ามวันเปลี่ยน Rule Set หรือช่วงที่ไม่มีหลักฐานกฎเดิม
      if (period) {
        if (period.inspection_mode.trim().toUpperCase() !== run.mode ||
            (run.ruleSetId != null && period.rule_set_id !== run.ruleSetId)) {
          sameEffectiveRule = false;
          break;
        }
      } else if ((item.rulePeriods?.length ?? 0) > 0) {
        sameEffectiveRule = false;
        break;
      }
    }
    if (!sameEffectiveRule) continue;

    bands.push({
      fromDay: Number(run.startDate.slice(8, 10)),
      toDay: Number(run.endDate.slice(8, 10)),
    });
  }

  return [...bands, ...getExactMonthlyOverdueBands(item, year, month, todayISO)];
}

// EXACT_MONTHLY is assessed across the whole effective calendar month.
// A reference/Assignment day (for example the 28th) is not the start of
// the red band. When the month ends with no entry, paint from the beginning
// of the effective monthly Rule Set period through month end.
// Never paint across a different Rule Set's effective dates.
function getExactMonthlyOverdueBands(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  todayISO: string,
): WeeklyOverdueBand[] {
  const monthLastDay = new Date(year, month, 0).getDate();
  if (todayISO <= getISODate(year, month, monthLastDay)) return [];

  type MonthlyPeriod = {
    ruleSetId: number | null;
    fromDay: number;
    toDay: number;
    firstPlannedDay: number | null;
    hasEntered: boolean;
  };
  const bands: WeeklyOverdueBand[] = [];
  let period: MonthlyPeriod | null = null;

  const finishPeriod = () => {
    if (period && period.toDay === monthLastDay &&
        period.firstPlannedDay != null && !period.hasEntered) {
      bands.push({ fromDay: period.fromDay, toDay: monthLastDay });
    }
    period = null;
  };

  for (let day = 1; day <= monthLastDay; day += 1) {
    const plannedDate = getISODate(year, month, day);
    const activeRule = getActiveRulePeriod(item, plannedDate);
    const plannedEvents = (item.events ?? []).filter((event) =>
      event.status !== "cancelled" && event.planned_date === plannedDate &&
      (activeRule == null || event.schedule_rule_set_id == null ||
        event.schedule_rule_set_id === activeRule.rule_set_id),
    );
    const mode = getModeForPlannedDate(item, plannedDate, plannedEvents);
    if (mode !== "EXACT_MONTHLY") {
      finishPeriod();
      continue;
    }

    const ruleSetId = activeRule?.rule_set_id ?? null;
    if (period && (period.ruleSetId !== ruleSetId || period.toDay !== day - 1)) {
      finishPeriod();
    }
    if (!period) {
      period = {
        ruleSetId,
        fromDay: day,
        toDay: day,
        firstPlannedDay: null,
        hasEntered: false,
      };
    }
    period.toDay = day;

    const aggregate = item.days?.find((entry) => entry.day === day);
    const hasPlan = aggregate != null
      ? aggregate.planned_day > 0 || aggregate.planned_night > 0
      : plannedEvents.length > 0;
    if (hasPlan && period.firstPlannedDay == null) period.firstPlannedDay = day;

    if (plannedEvents.some((event) => hasCheckin(event) || event.counted_as_completed) ||
        (aggregate?.completed_day ?? 0) > 0 || (aggregate?.completed_night ?? 0) > 0) {
      period.hasEntered = true;
    }
  }
  finishPeriod();
  return bands;
}

// SPLIT_MONTH: แยกสองช่วง 1–15 และ 16–สิ้นเดือนตาม Rule Set ที่มีผลจริง
// ถ้ามีการเข้าตรวจอย่างน้อยหนึ่งผลัดแล้ว ไม่ระบายแดงทั้งช่วงต่อเนื่อง
// หากอีกผลัดยังไม่เข้าตรวจ แสดงสีแดงอ่อนครึ่งช่องเฉพาะวันที่ผลัดแรกเข้าตรวจ
// ถ้าไม่มีผลัดใดเข้าตรวจ ให้คงการแจ้งเตือนขาดตรวจตามกำหนดรอบเดิม
function getSplitMonthCellStatus(
  item: InspectionSummaryRow,
  selectedDate: string,
  shift: InspectionShift,
  year: number,
  month: number,
  todayISO: string,
  events: InspectionSummaryEvent[],
): InspectionCellStatus {
  const selectedDay = Number(selectedDate.slice(8, 10));
  const monthEnd = new Date(year, month, 0).getDate();
  const firstDay = selectedDay <= 15 ? 1 : 16;
  const lastDay = selectedDay <= 15 ? Math.min(15, monthEnd) : monthEnd;
  const activeRule = getActiveRulePeriod(item, selectedDate);

  // แยกช่วงที่ Rule Set แต่ละรุ่นมีผล เพื่อไม่ดึงผลตรวจจากแผนเก่า
  const periodStart = getISODate(year, month, firstDay);
  const periodEnd = getISODate(year, month, lastDay);
  const effectiveStart = activeRule && activeRule.effective_from > periodStart
    ? activeRule.effective_from : periodStart;
  const effectiveEnd = activeRule?.effective_to && activeRule.effective_to < periodEnd
    ? activeRule.effective_to : periodEnd;

  const hasEffectivePlan: Record<InspectionShift, boolean> = { 1: false, 2: false };
  const firstEnteredDate: Partial<Record<InspectionShift, string>> = {};

  for (let plannedDay = firstDay; plannedDay <= lastDay; plannedDay += 1) {
    const dateISO = getISODate(year, month, plannedDay);
    if (dateISO < effectiveStart || dateISO > effectiveEnd) continue;

    const periodRule = getActiveRulePeriod(item, dateISO);
    if (periodRule?.rule_set_id !== activeRule?.rule_set_id) continue;

    const aggregate = item.days?.find((entry) => entry.day === plannedDay);
    for (const plannedShift of [1, 2] as const) {
      const scheduledEvents = events.filter(
        (event) => event.planned_date === dateISO && event.shift_id === plannedShift,
      );
      const plannedCount = plannedShift === 1 ? aggregate?.planned_day : aggregate?.planned_night;
      const hasPlanOnDate = plannedCount !== undefined
        ? plannedCount > 0 : scheduledEvents.length > 0;
      if (!hasPlanOnDate || getModeForPlannedDate(item, dateISO, scheduledEvents) !== "SPLIT_MONTH") {
        continue;
      }

      hasEffectivePlan[plannedShift] = true;
      const resultEvents = events.filter(
        (event) => event.planned_date === dateISO && getEventShift(event) === plannedShift,
      );
      const completedCount = plannedShift === 1
        ? aggregate?.completed_day : aggregate?.completed_night;
      const hasEntered = (completedCount ?? 0) > 0 ||
        resultEvents.some((event) => event.counted_as_completed || hasCheckin(event));
      if (hasEntered && firstEnteredDate[plannedShift] === undefined) {
        firstEnteredDate[plannedShift] = dateISO;
      }
    }
  }

  if (!hasEffectivePlan[shift]) return null;
  if (firstEnteredDate[shift] !== undefined) return null;

  const otherShift: InspectionShift = shift === 1 ? 2 : 1;
  if (firstEnteredDate[otherShift] !== undefined) {
    // สีแดงอ่อนเฉพาะครึ่งช่องใต้/เหนือผลัดที่ตรวจจริง โดยไม่มี D/N
    // สีเขียวของผลัดที่ตรวจจริงถูกจัดการใน getShiftCellStatus() ตามเดิม
    return selectedDate === firstEnteredDate[otherShift] ? "missed" : null;
  }

  // ทั้งสองผลัดยังไม่มีหลักฐานเข้าตรวจ: คงกติกาเดิม
  if (todayISO < effectiveStart) return "scheduled";
  if (todayISO > effectiveEnd) return "overdue";
  return "missed";
}

// FLEXIBLE_MONTHLY: ตรวจเมื่อใดก็ได้ภายใน 1–สิ้นเดือนตามผลัดที่กำหนด
// มี Check-in หรือผลตรวจครบแล้ว: สีเขียวอยู่เฉพาะวันที่มีหลักฐาน วันอื่นว่าง
// ยังไม่มีการเข้า: แดงอ่อนทั้งช่วงจนก่อนวันสุดท้าย; ถึงสิ้นเดือนแล้วไม่ตรวจ
// เปลี่ยนเป็นแดงเข้มทั้งช่วง โดยไม่มี D/N บนพื้นหลังแดง
// ยึด Assignment/Rule Set ที่มีผล ไม่ขยายแผนย้อนหลังไปกฎรุ่นอื่น
function getFlexibleMonthlyCellStatus(
  item: InspectionSummaryRow,
  selectedDate: string,
  shift: InspectionShift,
  year: number,
  month: number,
  todayISO: string,
  events: InspectionSummaryEvent[],
): InspectionCellStatus {
  const monthEnd = new Date(year, month, 0).getDate();
  const monthStartISO = getISODate(year, month, 1);
  const monthEndISO = getISODate(year, month, monthEnd);
  const activeRule = getActiveRulePeriod(item, selectedDate);
  const effectiveStart = activeRule && activeRule.effective_from > monthStartISO
    ? activeRule.effective_from : monthStartISO;
  const effectiveEnd = activeRule?.effective_to && activeRule.effective_to < monthEndISO
    ? activeRule.effective_to : monthEndISO;

  let hasEffectivePlan = false;
  const firstEnteredDate: Partial<Record<InspectionShift, string>> = {};

  for (let plannedDay = 1; plannedDay <= monthEnd; plannedDay += 1) {
    const dateISO = getISODate(year, month, plannedDay);
    if (dateISO < effectiveStart || dateISO > effectiveEnd) continue;
    const periodRule = getActiveRulePeriod(item, dateISO);
    if (periodRule?.rule_set_id !== activeRule?.rule_set_id) continue;

    const aggregate = item.days?.find((entry) => entry.day === plannedDay);
    // FLEXIBLE_MONTHLY เท่านั้น: ตรวจผลการเข้าตรวจของทั้ง D และ N ภายในรอบรายเดือนเดียวกัน
    // แต่ยังยืนยันว่าเซลล์ผลัดที่กำลังแสดงมีแผนจริง และไม่ดึง Rule Set คนละรุ่น
    for (const plannedShift of [1, 2] as const) {
      const scheduledEvents = events.filter(
        (event) => event.planned_date === dateISO && event.shift_id === plannedShift &&
          (activeRule == null || event.schedule_rule_set_id == null ||
            event.schedule_rule_set_id === activeRule.rule_set_id),
      );
      if (getModeForPlannedDate(item, dateISO, scheduledEvents) !== "FLEXIBLE_MONTHLY") {
        continue;
      }
      const plannedCount = plannedShift === 1 ? aggregate?.planned_day : aggregate?.planned_night;
      const hasPlanOnDate = plannedCount !== undefined
        ? plannedCount > 0 : scheduledEvents.length > 0;
      if (!hasPlanOnDate) continue;
      if (plannedShift === shift) hasEffectivePlan = true;

      const resultEvents = events.filter(
        (event) => event.planned_date === dateISO && getEventShift(event) === plannedShift &&
          (activeRule == null || event.schedule_rule_set_id == null ||
            event.schedule_rule_set_id === activeRule.rule_set_id),
      );
      const completedCount = plannedShift === 1
        ? aggregate?.completed_day : aggregate?.completed_night;
      if ((completedCount ?? 0) > 0 ||
          resultEvents.some((event) => event.counted_as_completed || hasCheckin(event)) ||
          scheduledEvents.some(hasCheckin)) {
        if (firstEnteredDate[plannedShift] === undefined) firstEnteredDate[plannedShift] = dateISO;
      }
    }
  }

  if (!hasEffectivePlan) return null;
  // หากผลัดนี้เข้าตรวจแล้ว: เขียวเฉพาะวันมีหลักฐาน และวันอื่นว่าง
  if (firstEnteredDate[shift] !== undefined) return null;

  // ผลัดอื่นเข้าตรวจแล้ว: แสดงแดงอ่อนแบบไม่มี D/N เฉพาะครึ่งช่องของวันนั้น
  // เพื่อบอกว่าผลัดนี้ยังไม่เข้า; วันอื่นว่าง (ไม่ลากแถบแดงทั้งเดือน)
  const otherShift: InspectionShift = shift === 1 ? 2 : 1;
  if (firstEnteredDate[otherShift] !== undefined) {
    return selectedDate === firstEnteredDate[otherShift] ? "missed" : null;
  }

  // ถ้ายังไม่มีผลัดใดเข้า ให้คำนวณแดงอ่อน/แดงเข้มตามกำหนดรอบรายเดือน
  // ไม่แตะ SPLIT_MONTH ที่ยังแยกวันที่ 1–15 และ 16–สิ้นเดือน
  if (todayISO < effectiveStart) return "scheduled";
  if (todayISO >= effectiveEnd) return "overdue";
  return "missed";
}

// FLEXIBLE_15: หนึ่งเดือนมี 2 ช่วง (1–15 และ 16–สิ้นเดือน)
// ตรวจทั้ง D/N ภายในครึ่งเดือนและ Rule Set เดียวกัน เหมือน SPLIT_MONTH
// ผลัดที่เข้าตรวจแล้ว: แสดงเขียวเฉพาะวันที่มีผล วันอื่นว่าง
// อีกผลัดที่ยังไม่เข้า: แดงอ่อนเฉพาะวันที่ผลัดแรกเข้าตรวจ
// ไม่มีผลัดใดเข้า: แดงอ่อนก่อนครบกำหนด และแดงเข้มตลอดช่วงที่มีแผนเมื่อถึงกำหนด
function getFlexible15CellStatus(
  item: InspectionSummaryRow,
  selectedDate: string,
  shift: InspectionShift,
  year: number,
  month: number,
  todayISO: string,
  events: InspectionSummaryEvent[],
): InspectionCellStatus {
  const monthEnd = new Date(year, month, 0).getDate();
  const day = Number(selectedDate.slice(8, 10));
  const firstDay = day <= 15 ? 1 : 16;
  const lastDay = day <= 15 ? 15 : monthEnd;
  const firstDateISO = getISODate(year, month, firstDay);
  const deadlineISO = getISODate(year, month, lastDay);
  const activeRule = getActiveRulePeriod(item, selectedDate);
  const effectiveStart = activeRule && activeRule.effective_from > firstDateISO
    ? activeRule.effective_from : firstDateISO;
  const effectiveEnd = activeRule?.effective_to && activeRule.effective_to < deadlineISO
    ? activeRule.effective_to : deadlineISO;

  const hasEffectivePlan: Record<InspectionShift, boolean> = { 1: false, 2: false };
  const firstEnteredDate: Partial<Record<InspectionShift, string>> = {};

  for (let plannedDay = firstDay; plannedDay <= lastDay; plannedDay += 1) {
    const dateISO = getISODate(year, month, plannedDay);
    if (dateISO < effectiveStart || dateISO > effectiveEnd) continue;
    const rule = getActiveRulePeriod(item, dateISO);
    if ((rule?.rule_set_id ?? null) !== (activeRule?.rule_set_id ?? null)) continue;

    const aggregate = item.days?.find((entry) => entry.day === plannedDay);
    for (const plannedShift of [1, 2] as const) {
      const scheduledEvents = events.filter(
        (event) => event.planned_date === dateISO && event.shift_id === plannedShift &&
          (activeRule == null || event.schedule_rule_set_id == null ||
            event.schedule_rule_set_id === activeRule.rule_set_id),
      );
      if (getModeForPlannedDate(item, dateISO, scheduledEvents) !== "FLEXIBLE_15") continue;
      const plannedCount = plannedShift === 1 ? aggregate?.planned_day : aggregate?.planned_night;
      const hasPlanOnDate = plannedCount !== undefined
        ? plannedCount > 0 : scheduledEvents.length > 0;
      if (!hasPlanOnDate) continue;
      hasEffectivePlan[plannedShift] = true;

      const resultEvents = events.filter(
        (event) => event.planned_date === dateISO && getEventShift(event) === plannedShift &&
          (activeRule == null || event.schedule_rule_set_id == null ||
            event.schedule_rule_set_id === activeRule.rule_set_id),
      );
      const completedCount = plannedShift === 1 ? aggregate?.completed_day : aggregate?.completed_night;
      if (firstEnteredDate[plannedShift] === undefined &&
          ((completedCount ?? 0) > 0 ||
            resultEvents.some((event) => event.counted_as_completed || hasCheckin(event)))) {
        firstEnteredDate[plannedShift] = dateISO;
      }
    }
  }

  if (!hasEffectivePlan[shift] || firstEnteredDate[shift] !== undefined) return null;

  const otherShift: InspectionShift = shift === 1 ? 2 : 1;
  if (firstEnteredDate[otherShift] !== undefined) {
    return selectedDate === firstEnteredDate[otherShift] ? "missed" : null;
  }

  // ช่วงที่ถูกแทนที่ด้วย Rule Set ใหม่ก่อนครบกำหนด ห้ามสรุปแดงเข้มย้อนหลัง
  if (todayISO >= deadlineISO && effectiveEnd === deadlineISO) {
    return "overdue";
  }
  return "missed";
}

function getShiftCellStatus(
  item: InspectionSummaryRow,
  day: number,
  shift: InspectionShift,
  year: number,
  month: number,
  todayISO: string,
): InspectionCellStatus {
  const selectedDate = getISODate(year, month, day);
  const events = (item.events ?? []).filter(
    (event) => event.status !== "cancelled",
  );
  // ผลตรวจยึด Assignment.work_date (planned_date) เหมือน Backend/PDF
  // actual_date และ started_at ยังคงเป็นวัน/เวลาที่ตรวจจริงในข้อมูลต้นทาง
  const resultEvents = events.filter(
    (event) => event.planned_date === selectedDate && getEventShift(event) === shift,
  );
  const aggregate = item.days?.find((entry) => entry.day === day);

  // ใช้ผลรวมจาก Backend เป็นหลัก เพื่อให้สี D/N ตรงกับยอด completed_*
  if (
    ((shift === 1 ? aggregate?.completed_day : aggregate?.completed_night) ?? 0) > 0 ||
    resultEvents.some((event) => event.counted_as_completed)
  ) {
    return "completed";
  }
  if (resultEvents.some(hasCheckin)) return "checkin";

  // แผนยังต้องใช้กะของ Assignment ไม่ใช่กะจริงที่บันทึกตอนเข้าตรวจ
  const scheduledEvents = events.filter(
    (event) => event.planned_date === selectedDate && event.shift_id === shift,
  );
  // days[].planned_* มาจาก Backend Cut-off แล้ว จึงเป็นแผนที่มีผลจริงในวันนั้น
  // ห้ามใช้ events.length/requiredTotal เพื่อขยายแผนเก่าไปยังวันที่ไม่ได้ตรวจ
  const plannedCount = shift === 1 ? aggregate?.planned_day : aggregate?.planned_night;
  const hasEffectivePlan = plannedCount !== undefined
    ? plannedCount > 0
    : scheduledEvents.length > 0; // รองรับ legacy static rows ที่ไม่มี days[]

  if (!hasEffectivePlan) return null; // วันไม่มีแผนเป็นพื้นขาวและไม่มี D/N

  const mode = getModeForPlannedDate(item, selectedDate, scheduledEvents);
  if (mode === "SPLIT_MONTH") {
    return getSplitMonthCellStatus(item, selectedDate, shift, year, month, todayISO, events);
  }
  if (mode === "FLEXIBLE_15") {
    return getFlexible15CellStatus(item, selectedDate, shift, year, month, todayISO, events);
  }
  if (mode === "FLEXIBLE_MONTHLY") {
    return getFlexibleMonthlyCellStatus(item, selectedDate, shift, year, month, todayISO, events);
  }

  if (selectedDate > todayISO) return "scheduled"; // สีเทา D/N สีดำ

  // กรณีเริ่มตรวจตาม Assignment แล้ว แต่ตรวจจริงในวันอื่น:
  // อย่าตัดสินว่าวันตามแผนนั้นขาดตรวจซ้ำ
  if (scheduledEvents.some(hasCheckin)) return null;

  if (mode === "WEEKLY") {
    // สีขึ้นกับการขาดตรวจต่อเนื่องของกะนี้เท่านั้น ไม่ใช่อายุรอบ 7 วัน
    // นับเฉพาะ planned_date ที่มีแผนจริงจาก Backend/Rule Set
    return getWeeklyMissedStatus(item, selectedDate, shift, year, month, todayISO, events);
  }

  // EXACT ใช้การประเมินทั้ง Rule Run จาก getExactOverdueBands() แทนการ
  // ตัดสินแดงเข้มราย Assignment เพราะผลัดอื่นในรอบเดียวกันอาจเข้าตรวจแล้ว
  if (mode && EXACT_INSPECTION_MODES.has(mode)) return "missed";

  // รูปแบบอื่นที่มี Rule Run จะถือว่าขาดรอบหลังสิ้นสุดช่วงจริงเท่านั้น
  if (mode && mode !== "DAILY") {
    const ruleRunEndDates = scheduledEvents
      .map((event) => event.rule_run_end_date)
      .filter((value): value is string => value != null);
    if (ruleRunEndDates.length > 0 && ruleRunEndDates.every((end) => end < todayISO)) {
      return "overdue";
    }
  }
  return "missed";
}

// Combined report only: a completed other visit OR a check-in can hide
// red warnings within the same effective inspection cycle. This is presentation
// only; never change planned completion, green/gray marks or report totals.
function hasOtherEntryInCycle(
  item: InspectionSummaryRow,
  year: number,
  month: number,
  fromDate: string,
  toDate: string,
  referenceDate: string,
  todayISO: string,
  requiredShift?: InspectionShift,
): boolean {
  const ruleId = getActiveRulePeriod(item, referenceDate)?.rule_set_id ?? null;
  const events = (item.events ?? []).filter((event) => event.status !== "cancelled");
  const mode = getModeForPlannedDate(item, referenceDate,
    events.filter((event) => event.planned_date === referenceDate));
  const monthEnd = new Date(year, month, 0).getDate();
  if (!mode || fromDate > toDate || fromDate < getISODate(year, month, 1) ||
      toDate > getISODate(year, month, monthEnd) ||
      referenceDate < fromDate || referenceDate > toDate) return false;

  const allowed = new Set<InspectionShift>();
  const days: InspectionSummaryDay[] = [];
  for (let day = 1; day <= monthEnd; day += 1) {
    const dateISO = getISODate(year, month, day);
    if (dateISO < fromDate || dateISO > toDate) continue;
    if ((getActiveRulePeriod(item, dateISO)?.rule_set_id ?? null) !== ruleId) continue;
    const plannedEvents = events.filter((event) => event.planned_date === dateISO &&
      (ruleId == null || event.schedule_rule_set_id == null || event.schedule_rule_set_id === ruleId));
    if (getModeForPlannedDate(item, dateISO, plannedEvents) !== mode) continue;
    const entry = item.days?.find((value) => value.day === day);
    // Allowed shifts come from confirmed plans anywhere in this cycle, even
    // when the actual other visit occurs before its scheduled assignment.
    for (const shift of [1, 2] as const) {
      const plannedCount = shift === 1 ? entry?.planned_day : entry?.planned_night;
      if (plannedCount !== undefined ? plannedCount > 0 :
          plannedEvents.some((event) => event.shift_id === shift)) allowed.add(shift);
    }
    if (entry && dateISO <= todayISO) days.push(entry);
  }
  return days.some((entry) =>
    (allowed.has(1) && (requiredShift == null || requiredShift === 1) &&
      ((entry.other_day_completed ?? 0) > 0 || (entry.other_day_checkin ?? 0) > 0)) ||
    (allowed.has(2) && (requiredShift == null || requiredShift === 2) &&
      ((entry.other_night_completed ?? 0) > 0 || (entry.other_night_checkin ?? 0) > 0)),
  );
}

function suppressOverdueBandWithOther(
  item: InspectionSummaryRow,
  band: WeeklyOverdueBand,
  year: number,
  month: number,
  todayISO: string,
): boolean {
  const start = getISODate(year, month, band.fromDay);
  const mode = getModeForPlannedDate(item, start,
    (item.events ?? []).filter((event) => event.status !== "cancelled" && event.planned_date === start));
  // Match the fourth WEEKLY cycle, including its month-end remainder.
  const endDay = mode === "WEEKLY" && band.fromDay >= 22 && band.toDay >= 28
    ? new Date(year, month, 0).getDate() : band.toDay;
  const end = getISODate(year, month, endDay);
  return hasOtherEntryInCycle(item, year, month, start, end, start, todayISO);
}

// Only red states can be hidden. DAILY requires the same day AND shift;
// other modes accept either shift actually planned in that effective cycle.
function getCombinedRedStatus(
  item: InspectionSummaryRow,
  day: number,
  shift: InspectionShift,
  status: InspectionCellStatus,
  year: number,
  month: number,
  todayISO: string,
): InspectionCellStatus {
  if (status !== "missed" && status !== "overdue") return status;
  const selectedDate = getISODate(year, month, day);
  const monthEnd = new Date(year, month, 0).getDate();
  const activeRule = getActiveRulePeriod(item, selectedDate);
  const events = (item.events ?? []).filter((event) => event.status !== "cancelled" &&
    event.planned_date === selectedDate && event.shift_id === shift &&
    (activeRule == null || event.schedule_rule_set_id == null ||
      event.schedule_rule_set_id === activeRule.rule_set_id));
  const mode = getModeForPlannedDate(item, selectedDate, events);
  const hasVisit = (from: string, to: string, requiredShift?: InspectionShift) =>
    hasOtherEntryInCycle(item, year, month, from, to, selectedDate, todayISO, requiredShift);
  const hasCalendarVisit = (from: number, to: number, requiredShift?: InspectionShift) =>
    hasVisit(getISODate(year, month, from), getISODate(year, month, to), requiredShift);

  if (mode === "DAILY") {
    return hasCalendarVisit(day, day, shift) ? null : status;
  }
  if (mode === "WEEKLY") {
    const from = Math.min(Math.floor((day - 1) / 7) * 7 + 1, 22);
    const to = from === 22 ? monthEnd : Math.min(from + 6, monthEnd);
    return hasCalendarVisit(from, to) ? null : status;
  }
  if (mode === "SPLIT_MONTH" || mode === "SPLIT_MONTH_WEEKDAY" || mode === "FLEXIBLE_15") {
    const from = day <= 15 ? 1 : 16;
    const to = day <= 15 ? Math.min(15, monthEnd) : monthEnd;
    return hasCalendarVisit(from, to) ? null : status;
  }
  if (mode === "FLEXIBLE_MONTHLY" || mode === "EXACT_MONTHLY") {
    return hasCalendarVisit(1, monthEnd) ? null : status;
  }

  // Only use confirmed Rule Run dates, including still-open runs. With missing
  // or cross-month boundaries, keep the warning rather than guess the cycle.
  if (mode !== "FLEXIBLE_7" && mode !== "FLEXIBLE_N" &&
      mode !== "EXACT_7" && mode !== "EXACT_15") return status;
  if (events.length > 0 && events.every((event) => {
    const from = event.rule_run_start_date;
    const to = event.rule_run_end_date;
    return from != null && to != null && from <= selectedDate && selectedDate <= to &&
      hasVisit(from, to);
  })) return null;
  return status;
}

// งานติดตาม / มอบหมาย: Backend นับรายการตรวจจริง แยกตามผลัดและสถานะ
// R เริ่มที่ R1 และแยกตรวจครบ / ยังไม่ครบ เพื่อไม่ให้สีเขียวเข้มกลบรายการค้าง
// แสดงผลทับเฉพาะช่องรายวัน ไม่เปลี่ยน Logic ตามแผนหรือยอดตรวจตามแผน
type InspectionShiftMark = {
  shift: "D" | "N";
  status: InspectionCellStatus;
  completedByCall: boolean;
  label: string;
  visitCount: number;
};

function getOtherShiftMarks(
  shift: "D" | "N",
  plannedStatus: InspectionCellStatus,
  plannedCompletedByCall: boolean,
  completed: number,
  checkin: number,
): InspectionShiftMark[] {
  if (completed === 0 && checkin === 0) {
    return [{ shift, status: plannedStatus, completedByCall: plannedCompletedByCall, label: shift, visitCount: 0 }];
  }

  const marks: InspectionShiftMark[] = [];
  const plannedCompleted = plannedStatus === "completed";
  if (plannedCompleted || completed > 0) {
    marks.push({
      shift,
      status: "completed",
      completedByCall: plannedCompleted && plannedCompletedByCall,
      label: plannedCompleted
        ? (completed > 0 ? `${shift}+R${completed}` : shift)
        : `${shift}(R${completed})`,
      visitCount: completed,
    });
  }
  if (checkin > 0) {
    marks.push({
      shift,
      status: "checkin",
      completedByCall: false,
      label: plannedStatus === "checkin" ? `${shift}+R${checkin}` : `${shift}(R${checkin})`,
      visitCount: checkin,
    });
  }
  return marks;
}

function getShiftCellLabel(status: InspectionCellStatus, completedByCall = false): string {
  if (status === "completed") return completedByCall ? "ตรวจแล้ว (โทร)" : "ตรวจครบ Check-in/Check-out";
  if (status === "checkin") return "Check-in แล้ว แต่ยังไม่ครบ Check-out";
  if (status === "scheduled") return "มีแผนตรวจ แต่ยังไม่ถึงวันที่กำหนด";
  if (status === "missed") return "ถึงกำหนดตรวจแล้ว ยังไม่ได้เข้าตรวจ";
  if (status === "overdue") return "ขาดตรวจต่อเนื่อง (WEEKLY) หรือเลยกำหนดรอบตรวจ";
  return "ไม่มีแผนหรือสถานะแสดง";
}

// ใช้รหัสพนักงานจากข้อมูล Login เดิมเป็น requested_by / updated_by เท่านั้น
// การยืนยันตัวตนและสิทธิ์ของ Export Job เป็นหน้าที่ของ Backend
function getExportEmployeeCode(): string {
  try {
    const raw = localStorage.getItem("auth_employee");
    if (raw) {
      const employee = JSON.parse(raw) as { employee_code?: unknown } | null;
      if (typeof employee?.employee_code === "string" && employee.employee_code.trim()) {
        return employee.employee_code.trim();
      }
    }
  } catch {
    // รองรับ session เดิมที่เก็บรหัสพนักงานแยกไว้
  }
  return localStorage.getItem("emp_code")?.trim() ?? "";
}

function isPendingExport(job: InspectionSummaryExportResponse | null): boolean {
  return job?.job_status === "queued" || job?.job_status === "processing";
}

function exportErrorMessage(reason: unknown, fallback: string): string {
  return reason instanceof Error ? reason.message : fallback;
}

export default function InspectionSummary({ onBack, rows }: Props) {
  const [draftFilters, setDraftFilters] = useState<ReportFilters>(getDefaultFilters);
  // null = ยังไม่กดค้นหา จึงยังไม่ดึงหรือแสดงข้อมูลรายงาน
  const [appliedFilters, setAppliedFilters] = useState<ReportFilters | null>(null);

  const [options, setOptions] = useState<InspectionSummaryFilterOptions>(EMPTY_OPTIONS);
  const [report, setReport] = useState<InspectionSummaryResponse | null>(null);
  const [editingSite, setEditingSite] = useState<CheckpointMapLocation | null>(null);
  const [loading, setLoading] = useState(false);

  function canEditSite(item: InspectionSummaryRow): boolean {
    return rows === undefined && Boolean(getExportEmployeeCode()) &&
      [item.locationId, item.departmentId, item.divisionId, item.routeId]
        .every((id) => typeof id === "number" && Number.isSafeInteger(id) && id > 0);
  }

  function openSiteDetails(item: InspectionSummaryRow) {
    if (!canEditSite(item)) return;
    setEditingSite({
      contractCode: item.code,
      locationName: item.siteName,
      latitude: null,
      longitude: null,
      locationDetail: item.specialAgreement ?? null,
      supervisor: item.supervisor ?? null,
      telephone: item.telephone ?? null,
      liabilityAmount: item.liabilityAmount ?? null,
      updateContext: {
        locationId: item.locationId!,
        departmentId: item.departmentId!,
        divisionId: item.divisionId!,
        routeId: item.routeId!,
      },
    });
  }

  async function handleUpdateSiteDetails(payload: CheckpointMapDetailsUpdatePayload): Promise<void> {
    const employeeCode = getExportEmployeeCode();
    const context = editingSite?.updateContext;
    if (!employeeCode || !context || context.locationId !== payload.locationId ||
        context.departmentId !== payload.departmentId || context.divisionId !== payload.divisionId ||
        context.routeId !== payload.routeId) {
      throw new Error("ไม่พบข้อมูลผู้ใช้งานหรือหน่วยงานที่ต้องการแก้ไข");
    }
    const result = await inspectionSummaryService.updateSiteDetails({
      employee_code: employeeCode,
      location_id: payload.locationId,
      department_id: payload.departmentId,
      division_id: payload.divisionId,
      route_id: payload.routeId,
      location_detail: payload.locationDetail,
      supervisor: payload.supervisor,
      telephone: payload.telephone,
      liability_amount: payload.liabilityAmount,
    });
    if (result.location_id !== context.locationId || result.department_id !== context.departmentId ||
        result.division_id !== context.divisionId || result.route_id !== context.routeId ||
        ![result.location_detail, result.supervisor, result.telephone, result.liability_amount]
          .every((value) => value === null || typeof value === "string")) {
      throw new Error("ข้อมูลตอบกลับไม่ตรงกับหน่วยงาน กรุณาค้นหารายงานใหม่");
    }
    if (!mountedRef.current) return;
    setReport((previous) => previous ? {
      ...previous,
      rows: previous.rows.map((item) => item.location_id === result.location_id ? {
        ...item,
        location_detail: result.location_detail,
        supervisor: result.supervisor,
        telephone: result.telephone,
        liability_amount: result.liability_amount,
      } : item),
    } : previous);
    setEditingSite((previous) => previous ? {
      ...previous,
      locationDetail: result.location_detail,
      supervisor: result.supervisor,
      telephone: result.telephone,
      liabilityAmount: result.liability_amount,
    } : previous);
  }
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [exportJob, setExportJob] = useState<InspectionSummaryExportResponse | null>(null);
  const [exportAction, setExportAction] = useState<"create" | "download" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [pollPaused, setPollPaused] = useState(false);
  const exportActionRef = useRef(false);
  const mountedRef = useRef(false);
  const attemptedDownloadRef = useRef<number | null>(null);
  const pendingExport = isPendingExport(exportJob);
  const pendingExportId = pendingExport ? exportJob?.report_export_job_id : undefined;
  const exportBusy = exportAction !== null || pendingExport;

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  // Poll ทีละ request ไม่ยิงซ้อน และหยุดเมื่อออกจากหน้า/Job สิ้นสุด
  useEffect(() => {
    if (pendingExportId === undefined || exportAction !== null || pollPaused) return;
    let alive = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const job = await inspectionSummaryService.getExportStatus(pendingExportId!);
        if (!alive || exportActionRef.current) return;
        setExportJob(job);
        setExportError(null);
        if (isPendingExport(job)) timer = window.setTimeout(() => { void poll(); }, 1500);
      } catch (reason: unknown) {
        if (!alive || exportActionRef.current) return;
        setExportError(exportErrorMessage(reason, "ตรวจสอบสถานะ PDF ไม่สำเร็จ"));
        setPollPaused(true);
      }
    }
    void poll();
    return () => {
      alive = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [pendingExportId, exportAction, pollPaused]);

  // ดาวน์โหลดเพียงครั้งเดียวอัตโนมัติเมื่อ Worker สร้างไฟล์เสร็จ
  useEffect(() => {
    if (exportJob?.job_status !== "completed" || exportAction !== null ||
        exportActionRef.current || attemptedDownloadRef.current === exportJob.report_export_job_id) return;
    const job = exportJob;
    attemptedDownloadRef.current = job.report_export_job_id;
    exportActionRef.current = true;
    setExportAction("download");
    setExportError(null);
    void (async () => {
      try {
        const blob = await inspectionSummaryService.downloadExport(job.report_export_job_id);
        if (!mountedRef.current) return;
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = job.download_filename || "MO-AO-F008.pdf";
        document.body.appendChild(link);
        try {
          link.click();
        } finally {
          link.remove();
          window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        }
      } catch (reason: unknown) {
        if (mountedRef.current) {
          setExportError(exportErrorMessage(reason, "ดาวน์โหลด PDF ไม่สำเร็จ กรุณาสร้างไฟล์ใหม่"));
        }
      } finally {
        exportActionRef.current = false;
        if (mountedRef.current) setExportAction(null);
      }
    })();
  }, [exportJob, exportAction]);
  const currentFilters = appliedFilters ?? draftFilters;
  const showPlanned = currentFilters.includePlanned;
  const showOther = currentFilters.includeOther;
  const month = Number(currentFilters.month);
  const year = Number(currentFilters.year);
  const daysInMonth = useMemo(() => getDaysInMonth(year, month), [year, month]);
  const monthTitle = `${MONTH_NAMES[month - 1]} ${year}`;
  const todayISO = getTodayISO();

  useEffect(() => {
    if (rows !== undefined) return;
    let alive = true;
    void inspectionSummaryService.getFilterOptions()
      .then((result) => { if (alive) setOptions(result); })
      .catch((reason: unknown) => {
        if (alive) setError(reason instanceof Error ? reason.message : "โหลดตัวกรองไม่สำเร็จ");
      });
    return () => { alive = false; };
  }, [rows]);

  useEffect(() => {
    // โหลดเฉพาะหลังผู้ใช้กดค้นหา ไม่เรียก monthly ตอนเปิดหน้า
    if (rows !== undefined || appliedFilters === null) return;
    let alive = true;
    setLoading(true);
    setError(null);
    void inspectionSummaryService.getMonthlyReport({
      month: Number(appliedFilters.month),
      year: Number(appliedFilters.year) - 543, // พ.ศ. -> ค.ศ.
      department_id: appliedFilters.field && appliedFilters.field !== "all"
        ? Number(appliedFilters.field) : undefined,
      division_id: appliedFilters.division && appliedFilters.division !== "all"
        ? Number(appliedFilters.division) : undefined,
      route_id: appliedFilters.route && appliedFilters.route !== "all"
        ? Number(appliedFilters.route) : undefined,
      contract_code: appliedFilters.unitCode.trim() || undefined,
      include_other: appliedFilters.includeOther,
      page,
      page_size: 30,
    })
      .then((result) => { if (alive) setReport(result); })
      .catch((reason: unknown) => {
        if (alive) {
          setReport(null);
          setError(reason instanceof Error ? reason.message : "โหลดรายงานไม่สำเร็จ");
        }
      })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [appliedFilters, page, rows]);

  // ตัวกรอง: ภาค -> เขต แล้วเลือกเส้นทางหรือหน่วยงานได้ทันที
  // ค่า "all" ไม่ใช่การเลือกภาค/เขต/เส้นทางแบบเจาะจง
  const hasSelectedField = Boolean(draftFilters.field && draftFilters.field !== "all");
  const hasSelectedDivision = hasSelectedField && Boolean(draftFilters.division && draftFilters.division !== "all");

  // ต้องเลือกภาคก่อนจึงสร้างตัวเลือกเขต (ไม่ render ตัวเลือกที่ยังใช้ไม่ได้)
  const departmentOptions = uniqueBy(options.departments, (option) => option.id);
  const filteredDivisions = !hasSelectedField ? [] : uniqueBy(
    options.divisions.filter(
      (option) => option.department_id === Number(draftFilters.field),
    ),
    (option) => option.id,
  );

  // route_id อาจซ้ำข้ามภาค/เขต จึงกรองความสัมพันธ์ก่อน แล้วค่อยตัดตัวเลือกซ้ำ
  const filteredRoutes = !hasSelectedDivision ? [] : uniqueBy(
    options.routes.filter(
      (option) => option.department_id === Number(draftFilters.field)
        && option.division_id === Number(draftFilters.division),
    ),
    (option) => option.id,
  );

  // Dropdown ส่ง contract_code เป็น value จึงแสดงหนึ่งตัวเลือกต่อรหัสในเขตที่เลือก
  const filteredUnits = !hasSelectedDivision ? [] : uniqueBy(
    (options.units ?? []).filter(
      (option) => option.department_id === Number(draftFilters.field)
        && option.division_id === Number(draftFilters.division)
        && (!draftFilters.route || draftFilters.route === "all"
          || option.route_id === Number(draftFilters.route)),
    ),
    (option) => option.contract_code,
  );
  const displayedRows = appliedFilters === null
    ? []
    : (rows ?? report?.rows.map(mapApiRow) ?? []);
  const isStatic = rows !== undefined;
  const total = appliedFilters === null
    ? 0
    : (isStatic ? displayedRows.length : (report?.total ?? 0));
  const totalPages = isStatic ? 1 : Math.max(1, report?.total_pages ?? 1);

  async function handleExportPdf() {
    if (exportActionRef.current || exportBusy || loading || error || isStatic ||
        !appliedFilters || !report || total <= 0) return;
    const requestedBy = getExportEmployeeCode();
    if (!requestedBy) {
      setExportError("ไม่พบรหัสพนักงาน กรุณาเข้าสู่ระบบใหม่");
      return;
    }
    // ใช้เงื่อนไขที่ค้นหาจริง ไม่ใช้ draftFilters และไม่จำกัด page/page_size
    const filters = {
      month: Number(appliedFilters.month),
      year: Number(appliedFilters.year) - 543,
      department_id: Number(appliedFilters.field),
      division_id: Number(appliedFilters.division),
      route_id: appliedFilters.route && appliedFilters.route !== "all"
        ? Number(appliedFilters.route) : null,
      contract_code: appliedFilters.unitCode.trim() || null,
      include_planned: appliedFilters.includePlanned,
      include_other: appliedFilters.includeOther,
    };
    exportActionRef.current = true;
    setExportAction("create");
    setExportError(null);
    setPollPaused(false);
    setExportJob(null);
    attemptedDownloadRef.current = null;
    try {
      const job = await inspectionSummaryService.createExport({
        filters, requested_by: requestedBy,
      });
      if (mountedRef.current) setExportJob(job);
    } catch (reason: unknown) {
      if (mountedRef.current) setExportError(exportErrorMessage(reason, "สร้าง PDF Job ไม่สำเร็จ"));
    } finally {
      exportActionRef.current = false;
      if (mountedRef.current) setExportAction(null);
    }
  }

  // แสดงความคืบหน้าที่ปุ่ม PDF เหมือน PatrolReport เดิม
  const exportButtonText = exportAction === "download" ? "กำลังดาวน์โหลด PDF..." :
    pendingExport && pollPaused ? "รอตรวจสอบสถานะ PDF..." :
    exportJob?.job_status === "processing" && exportJob.progress_total > 0
      ? `กำลังสร้าง ${exportJob.progress_current}/${exportJob.progress_total}` :
    exportBusy ? "กำลังสร้าง PDF..." : "ดาวน์โหลด PDF";

  const exportStatusError = exportJob?.job_status === "failed"
    ? (exportJob.error_message || "สร้าง PDF ไม่สำเร็จ")
    : exportJob?.job_status === "cancelled" ? "ยกเลิกการสร้าง PDF แล้ว"
    : exportJob?.job_status === "expired" ? "ไฟล์ PDF หมดอายุ กรุณาสร้างใหม่" : null;

  function updateFilter(key: keyof ReportFilters, value: string) {
    setDraftFilters((previous) => {
      if (key === "field") return { ...previous, field: value, division: "", route: "", unitCode: "" };
      if (key === "division") return { ...previous, division: value, route: "", unitCode: "" };
      if (key === "route") return { ...previous, route: value, unitCode: "" };
      return { ...previous, [key]: value };
    });
  }

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (exportBusy || loading || (!draftFilters.includePlanned && !draftFilters.includeOther)) return;
    setPage(1);

    // ต้องเลือกภาคและเขตก่อน จึงอนุญาตให้เรียก API รายงาน
    // หากยังเลือกไม่ครบ ให้กลับสู่หน้าว่างตามตัวอย่างรายงานเดิม
    if (!hasSelectedDivision) {
      setAppliedFilters(null);
      setReport(null);
      setError(null);
      setLoading(false);
      return;
    }

    if (rows === undefined) setLoading(true);
    setReport(null);
    setAppliedFilters({ ...draftFilters });
  }

  function handleReset() {
    if (exportBusy || loading) return;
    setDraftFilters(getDefaultFilters());
    setPage(1);
    setAppliedFilters(null);
    setReport(null);
    setError(null);
    setLoading(false);
  }

  return (
    <main className={styles.page}>
      <LoadingModal isOpen={loading} message="กำลังโหลดข้อมูล..." />
      <div className={styles.container}>
        <header className={styles.pageHeader}>
          <div className={styles.headingContent}>
            <h1 className={styles.pageTitle}>
              ใบแสดงสถิติการตรวจจุดและควบคุมคุณภาพ
            </h1>
            <p className={styles.subtitle}>
              MO-AO-F008 | รายงานสถิติการตรวจจุดรักษาการณ์รายเดือน
            </p>
          </div>
          <button
            type="button"
            className={styles.backButton}
            onClick={onBack}
            disabled={!onBack}
            title={onBack ? "กลับหน้าก่อนหน้า" : "รอเชื่อมต่อ Route ใน App.tsx"}
          >
            <FontAwesomeIcon icon={faArrowLeft} />
            <span>กลับ</span>
          </button>
        </header>

        <section className={styles.card} aria-labelledby="inspection-filters-title">
          <h2 id="inspection-filters-title" className={styles.cardTitle}>
            ตัวกรองรายงาน
          </h2>
          <form onSubmit={handleSearch}>
            <div className={styles.reportTypeRow}>
              <label className={styles.reportTypeOption}>
                <input
                  type="checkbox"
                  checked={draftFilters.includePlanned}
                  onChange={(event) =>
                    setDraftFilters((previous) => ({
                      ...previous,
                      includePlanned: event.target.checked,
                    }))
                  }
                />
                <span>ตามแผน</span>
              </label>

              <label className={styles.reportTypeOption}>
                <input
                  type="checkbox"
                  checked={draftFilters.includeOther}
                  onChange={(event) =>
                    setDraftFilters((previous) => ({
                      ...previous,
                      includeOther: event.target.checked,
                    }))
                  }
                />
                <span>งานอื่น ๆ (ติดตาม / มอบหมาย)</span>
              </label>
            </div>
            <div className={styles.filterGrid}>
              <label className={styles.filterField}>
                <span>ภาค</span>
                <select
                  value={draftFilters.field}
                  onChange={(event: ChangeEvent<HTMLSelectElement>) => updateFilter("field", event.target.value)}
                >
                  <option value="">โปรดเลือก</option>
                  {departmentOptions.map((option) => (
                    <option key={`department-${option.id}`} value={String(option.id)}>{option.name}</option>
                  ))}
                </select>
              </label>
              <label className={styles.filterField}>
                <span>เขต</span>
                <select
                  value={draftFilters.division}
                  disabled={!hasSelectedField}
                  onChange={(event: ChangeEvent<HTMLSelectElement>) => updateFilter("division", event.target.value)}
                >
                  <option value="">โปรดเลือก</option>
                  <option value="all">ทั้งหมด</option>
                  {filteredDivisions.map((option) => (
                    <option key={`division-${draftFilters.field}-${option.id}`} value={String(option.id)}>{option.name}</option>
                  ))}
                </select>
              </label>
              <label className={styles.filterField}>
                <span>เส้นทาง</span>
                <select
                  value={draftFilters.route}
                  disabled={!hasSelectedDivision}
                  onChange={(event: ChangeEvent<HTMLSelectElement>) => updateFilter("route", event.target.value)}
                >
                  <option value="">โปรดเลือก</option>
                  <option value="all">ทั้งหมด</option>
                  {filteredRoutes.map((option) => (
                    <option key={`route-${draftFilters.field}-${draftFilters.division}-${option.id}`} value={String(option.id)}>{option.name}</option>
                  ))}
                </select>
              </label>
              <label className={styles.filterField}>
                <span>รหัสหน่วยงาน</span>
                <select
                  value={draftFilters.unitCode}
                  disabled={!hasSelectedDivision}
                  onChange={(event: ChangeEvent<HTMLSelectElement>) => updateFilter("unitCode", event.target.value)}
                >
                  <option value="">ทั้งหมด</option>
                  {filteredUnits.map((option) => (
                    <option
                      key={`unit-${draftFilters.field}-${draftFilters.division}-${option.contract_code}`}
                      value={option.contract_code}
                    >
                      {option.contract_code} - {option.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className={styles.filterField}>
                <span>เดือน</span>
                <select
                  value={draftFilters.month}
                  onChange={(event: ChangeEvent<HTMLSelectElement>) => updateFilter("month", event.target.value)}
                >
                  {MONTH_NAMES.map((name, index) => (
                    <option key={name} value={String(index + 1)}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <label className={styles.filterField}>
                <span>ปี พ.ศ.</span>
                <select
                  value={draftFilters.year}
                  onChange={(event: ChangeEvent<HTMLSelectElement>) => updateFilter("year", event.target.value)}
                >
                  {Array.from(
                    { length: Math.max(2570, new Date().getFullYear() + 544) - 2568 + 1 },
                    (_, index) => 2568 + index,
                  ).map((year) => (
                    <option key={year} value={String(year)}>{year}</option>
                  ))}
                </select>
              </label>
            </div>
            <div className={styles.filterActions}>
              <button type="submit" className={styles.searchButton} disabled={exportBusy || loading || (!draftFilters.includePlanned && !draftFilters.includeOther)}>
                <FontAwesomeIcon icon={faMagnifyingGlass} /> ค้นหา
              </button>
              <button type="button" className={styles.resetButton} onClick={handleReset} disabled={exportBusy || loading}>
                <FontAwesomeIcon icon={faRotateLeft} /> ล้างค่า
              </button>
            </div>
          </form>
        </section>

        {error && <p role="alert" className={styles.loadError}>{error}</p>}

        <section className={styles.card} aria-labelledby="inspection-table-title">
          <div className={styles.tableToolbar}>
            <div>
              <h2 id="inspection-table-title" className={styles.cardTitle}>
                ตารางสถิติการตรวจจุดรักษาการณ์
              </h2>
              <p className={styles.tableDescription}>
                {appliedFilters === null ? (
                  "กรุณาเลือกเงื่อนไขแล้วกดค้นหา"
                ) : (
                  <>
                    {options.departments.find((v) => String(v.id) === appliedFilters.field)?.name || "ทุกภาค"} |{" "}
                    {options.divisions.find((v) => String(v.id) === appliedFilters.division)?.name || "ทุกเขต"} |{" "}
                    {options.routes.find((v) => String(v.id) === appliedFilters.route)?.name || "ทุกเส้นทาง"} |{" "}
                    {monthTitle}
                  </>
                )}
              </p>
            </div>
            <button
              type="button"
              className={styles.pdfButton}
              disabled={exportBusy || loading || Boolean(error) || isStatic || !appliedFilters || !report || total <= 0}
              onClick={() => { void handleExportPdf(); }}
              title="ส่งออกข้อมูลทั้งหมดตามเงื่อนไขที่ค้นหา"
            >
              <FontAwesomeIcon icon={faFilePdf} /> <span aria-live="polite">{exportButtonText}</span>
            </button>
          </div>
          {(exportStatusError || exportError || (pendingExport && pollPaused)) && (
            <div className={styles.previewNotice} style={{ marginBottom: 12 }}>
              {exportStatusError && <p role="alert" className={styles.loadError}>{exportStatusError}</p>}
              {exportError && <p role="alert" className={styles.loadError}>{exportError}</p>}
              {pendingExport && pollPaused && (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                  <button type="button" className={styles.searchButton}
                    disabled={exportAction !== null} onClick={() => { setExportError(null); setPollPaused(false); }}>
                    ตรวจสอบสถานะอีกครั้ง
                  </button>
                </div>
              )}
            </div>
          )}

          <div
            className={styles.tableScroll}
            role="region"
            aria-label="ตารางสถิติการตรวจจุด วันที่ 1 ถึง 31 สามารถเลื่อนแนวนอนได้"
            tabIndex={0}
          >
            <table className={styles.inspectionTable}>
              <colgroup>
                <col className={styles.colOrder} />
                <col className={styles.colCode} />
                <col className={styles.colSite} />
                <col className={styles.colFrequency} />
                <col className={styles.colRequired} />
                <col className={styles.colRequired} />
                {DAYS.map((day) => <col key={day} className={styles.colDay} />)}
                <col className={styles.colTotal} />
              </colgroup>
              <thead>
                <tr className={styles.headerFirstRow}>
                  <th scope="col" rowSpan={2} className={`${styles.stickyOrder} ${styles.stickyHead}`}>
                    ลำดับ
                  </th>
                  <th scope="col" rowSpan={2} className={`${styles.stickyCode} ${styles.stickyHead}`}>
                    <span>รหัส</span>
                    <span className={styles.codeHeaderSub}>ประเภท</span>
                  </th>
                  <th scope="col" rowSpan={2} className={`${styles.stickySite} ${styles.stickyHead}`}>
                    จุดรักษาการณ์
                  </th>
                  <th scope="col" rowSpan={2} style={{ whiteSpace: "nowrap" }}>ความถี่การตรวจ</th>
                  <th scope="colgroup" colSpan={2}>จุดต้องตรวจ<br />(เป้าหมายการตรวจ)</th>
                  <th scope="colgroup" colSpan={31} className={styles.monthHeader}>
                    ประจำเดือน {monthTitle}
                  </th>
                  <th scope="col" rowSpan={2}>รวม</th>
                </tr>
                <tr className={styles.headerSecondRow}>
                  <th scope="col">วัน<br />(D)</th>
                  <th scope="col">คืน<br />(N)</th>
                  {DAYS.map((day) => {
                    const validDay = day <= daysInMonth;
                    const weekday = validDay ? getWeekday(year, month, day) : null;
                    return (
                      <th
                        scope="col"
                        key={day}
                        className={`${styles.dateHeading} ${weekday === 0 || weekday === 6 ? styles.sunday : ""} ${!validDay ? styles.invalidDay : ""}`}
                      >
                        <span>{day}</span>
                        <small>{weekday === null ? "-" : WEEKDAY_NAMES[weekday]}</small>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {displayedRows.map((item, index) => {
                  const hasNoPlannedInspection =
                    String(item.requiredDay).trim() !== "" &&
                    String(item.requiredNight).trim() !== "" &&
                    Number(item.requiredDay) === 0 && Number(item.requiredNight) === 0;
                  const combineOther = showPlanned && showOther;
                  const keepOverdueBand = (band: WeeklyOverdueBand) => !combineOther ||
                    !suppressOverdueBandWithOther(item, band, year - 543, month, todayISO);
                  const weeklyOverdueBands = getWeeklyOverdueBands(
                    item, year - 543, month, todayISO,
                  ).filter(keepOverdueBand);
                  const exactOverdueBands = getExactOverdueBands(
                    item, year - 543, month, todayISO,
                  ).filter(keepOverdueBand);
                  // Count planned in-progress cells once per shift/day only when selected.
                  // Other inspections count each visit, including repeated employees.
                  let inProgressShiftCount = 0;
                  const otherInspectionTotal = showOther
                    ? (item.days ?? []).reduce((total, entry) => {
                        if (entry.day < 1 || entry.day > daysInMonth) return total;
                        return total + (entry.other_day_completed ?? 0) +
                          (entry.other_night_completed ?? 0) +
                          (entry.other_day_checkin ?? 0) +
                          (entry.other_night_checkin ?? 0);
                      }, 0)
                    : 0;
                  return (
                  <Fragment key={item.id}>
                    <tr className={styles.mainRow}>
                      <td rowSpan={4} className={`${styles.stickyOrder} ${styles.numberCell}`}>
                        {index + 1}
                      </td>
                      <td rowSpan={4} className={styles.stickyCode}>
                        <span className={styles.code}>{item.code}</span>
                        <span className={styles.category}>{item.category}</span>
                      </td>
                      <td rowSpan={4} className={styles.stickySite}>
                        <div className={styles.siteName}>{item.siteName}</div>
                        <div className={styles.siteDetail}>ผู้ควบคุม : {item.supervisor || "-"}</div>
                        <div className={styles.siteDetail}>โทร : {item.telephone || "-"}</div>
                        <div className={styles.siteDetail}>วันเริ่ม : {item.startDate || "-"}</div>
                        {canEditSite(item) && (
                          <button
                            type="button"
                            className={styles.editSiteButton}
                            onClick={() => openSiteDetails(item)}
                            aria-label={`แก้ไขข้อมูล ${item.siteName}`}
                          >
                            <FontAwesomeIcon icon={faPenToSquare} /> แก้ไขข้อมูล
                          </button>
                        )}
                      </td>
                      <td
                        rowSpan={4}
                        className={styles.centerCell}
                        style={{ whiteSpace: "pre-line" }}
                      >
                        {hasNoPlannedInspection ? (
                          <span className={styles.pendingInspectionFrequency}>
                            รอยืนยันรูปแบบการตรวจ
                          </span>
                        ) : (
                          getDisplayFrequency(item, year - 543, month).replaceAll(" / ", "\n/ ")
                        )}
                        {(item.requiresCall || item.hasCallRecord) ? "\nบันทึกการโทร" : null}
                      </td>
                      <td rowSpan={4} className={styles.centerCell}>{item.requiredDay}</td>
                      <td rowSpan={4} className={styles.centerCell}>{item.requiredNight}</td>
                      {DAYS.map((day) => {
                        const entry = item.days?.[day - 1];
                        const dayISO = getISODate(year - 543, month, day);
                        const dayStatus = day <= daysInMonth
                          ? getShiftCellStatus(item, day, 1, year - 543, month, todayISO)
                          : null;
                        const nightStatus = day <= daysInMonth
                          ? getShiftCellStatus(item, day, 2, year - 543, month, todayISO)
                          : null;
                        if (showPlanned && dayStatus === "checkin") inProgressShiftCount += 1;
                        if (showPlanned && nightStatus === "checkin") inProgressShiftCount += 1;
                        // SPLIT_MONTH, FLEXIBLE_15 และ FLEXIBLE_MONTHLY เลือกวันตรวจได้:
                        // แสดงสีแดงเป็นพื้นหลังไม่มี D/N; ตัว D/N คงไว้เฉพาะวันที่เข้าตรวจ
                        const dayPlannedEvents = (item.events ?? []).filter(
                          (event) => event.status !== "cancelled" && event.planned_date === dayISO,
                        );
                        const cellMode = day <= daysInMonth
                          ? getModeForPlannedDate(item, dayISO, dayPlannedEvents)
                          : null;
                        const isFreeDateRangeDay = cellMode === "SPLIT_MONTH" ||
                          cellMode === "FLEXIBLE_15" || cellMode === "FLEXIBLE_MONTHLY";
                        // WEEKLY: ระบายแดงเข้มทุกช่วงที่ขาดตรวจทั้งสัปดาห์
                        // (รวมรอบเศษ 29–31 เข้ากับช่วง 22–28) มีเส้นแบ่งวันที่เหมือนเดิม
                        // แต่ยังแสดง D/N เฉพาะวันที่มีแผนจริงเท่านั้น
                        const isWeeklyOverdueBandDay = weeklyOverdueBands.some(
                          ({ fromDay, toDay }) => day >= fromDay && day <= toDay,
                        );
                        const isExactOverdueBandDay = exactOverdueBands.some(
                          ({ fromDay, toDay }) => day >= fromDay && day <= toDay,
                        );
                        const isOverdueBandDay = isWeeklyOverdueBandDay || isExactOverdueBandDay;
                        const combinedDayStatus = combineOther
                          ? getCombinedRedStatus(item, day, 1, dayStatus, year - 543, month, todayISO)
                          : dayStatus;
                        const combinedNightStatus = combineOther
                          ? getCombinedRedStatus(item, day, 2, nightStatus, year - 543, month, todayISO)
                          : nightStatus;
                        const displayDayStatus =
                          isOverdueBandDay && combinedDayStatus === "missed" ? "overdue" : combinedDayStatus;
                        const displayNightStatus =
                          isOverdueBandDay && combinedNightStatus === "missed" ? "overdue" : combinedNightStatus;
                        const dayCompletedByCall = displayDayStatus === "completed" &&
                          hasCompletedCall(dayPlannedEvents, 1);
                        const nightCompletedByCall = displayNightStatus === "completed" &&
                          hasCompletedCall(dayPlannedEvents, 2);
                        const otherDayCompleted = showOther && day <= daysInMonth ? entry?.other_day_completed ?? 0 : 0;
                        const otherNightCompleted = showOther && day <= daysInMonth ? entry?.other_night_completed ?? 0 : 0;
                        const otherDayCheckin = showOther && day <= daysInMonth ? entry?.other_day_checkin ?? 0 : 0;
                        const otherNightCheckin = showOther && day <= daysInMonth ? entry?.other_night_checkin ?? 0 : 0;
                        const statuses = [
                          ...getOtherShiftMarks("D", showPlanned ? displayDayStatus : null,
                            showPlanned && dayCompletedByCall, otherDayCompleted, otherDayCheckin),
                          ...getOtherShiftMarks("N", showPlanned ? displayNightStatus : null,
                            showPlanned && nightCompletedByCall, otherNightCompleted, otherNightCheckin),
                        ].filter((mark) => mark.status !== null);
                        // SPLIT_MONTH / FLEXIBLE_15 / FLEXIBLE_MONTHLY: หากวันเดียวกันมีผลตรวจเขียวในกะหนึ่ง
                        // แสดง D และ N ทั้งคู่แบบเศษส่วน แม้อีกกะจะเป็นแดงอ่อน
                        // ถ้ายังไม่มีการเข้าตรวจเลย คงพื้นหลังแดงโดยไม่มีข้อความ D/N
                        const showOtherShiftWithEntered =
                          (cellMode === "SPLIT_MONTH" || cellMode === "FLEXIBLE_15" ||
                            cellMode === "FLEXIBLE_MONTHLY") &&
                          new Set(statuses.map((mark) => mark.shift)).size === 2 && statuses.some((mark) =>
                            mark.status === "completed" || mark.status === "checkin",
                          );
                        const documents = item.events
                          ?.filter((event) => event.planned_date === dayISO && event.has_planned_report)
                          .map((event) => event.document_no || `#${event.work_report_id}`)
                          .join(", ");
                        const plannedDetail = showPlanned
                          ? `; แผน กลางวัน ${entry?.planned_day ?? 0} คืน ${entry?.planned_night ?? 0}; ตรวจสำเร็จ กลางวัน ${entry?.completed_day ?? 0} คืน ${entry?.completed_night ?? 0}; D ${getShiftCellLabel(displayDayStatus, dayCompletedByCall)}; N ${getShiftCellLabel(displayNightStatus, nightCompletedByCall)}${documents ? `; รายงานตามแผน ${documents}` : ""}`
                          : "";
                        const otherDetail = showOther
                          ? `; ติดตาม / มอบหมาย D ${otherDayCompleted + otherDayCheckin} ครั้ง (ตรวจครบ ${otherDayCompleted}, ยังไม่ครบ ${otherDayCheckin}); N ${otherNightCompleted + otherNightCheckin} ครั้ง (ตรวจครบ ${otherNightCompleted}, ยังไม่ครบ ${otherNightCheckin})`
                          : "";
                        const detail = `วันที่ ${day}${plannedDetail}${otherDetail}`;
                        return (
                          <td key={day}
                            className={`${styles.dayCell} ${day > daysInMonth ? styles.disabledDayCell : ""}`}
                            style={showPlanned && isOverdueBandDay
                              ? { backgroundColor: "#de3d42" } : undefined}
                            aria-label={day > daysInMonth ? `วันที่ ${day} ไม่มีในเดือนนี้` : detail}
                            title={day > daysInMonth ? "" : detail}
                          >
                            {day <= daysInMonth && statuses.length > 0 ? (
                              <div
                                className={styles.shiftMarks}
                                style={statuses.length > 1 ? { flexDirection: "column" } : undefined}
                              >
                                {statuses.map(({ shift, status, completedByCall, label, visitCount }, index) => (
                                  <Fragment key={`${shift}-${index}`}>
                                    {/* แยก D/N ด้วยเส้นเดิม; ภายในผลัดเดียวกันแยกสีตามสถานะ */}
                                    {index > 0 && statuses[index - 1].shift !== shift && (
                                      <span
                                        aria-hidden="true"
                                        style={{
                                          display: "block",
                                          flex: "0 0 1px",
                                          width: "100%",
                                          backgroundColor: "#111827",
                                        }}
                                      />
                                    )}
                                    <span
                                      className={`${styles.shiftMark} ${
                                        status === "completed" ? styles.shiftCompleted :
                                        status === "checkin" ? styles.shiftCheckin :
                                        status === "overdue" ? styles.shiftOverdue :
                                        status === "missed" ? styles.shiftMissed : ""
                                      }${completedByCall ? ` ${styles.shiftCallMark}` : ""}`}
                                      style={{
                                        ...(status === "scheduled" ? {
                                          backgroundColor: "#E5E7EB",
                                          color: "#111827",
                                        } : {}),
                                        ...(statuses.length > 1 ? {
                                          width: "100%",
                                          minHeight: 0,
                                          padding: 0,
                                          fontSize: 9,
                                        } : {}),
                                        ...(visitCount > 0 ? {
                                          fontSize: 9,
                                          padding: 0,
                                          whiteSpace: "nowrap",
                                          overflowWrap: "normal",
                                        } : {}),
                                      }}
                                    >
                                      {isFreeDateRangeDay && (status === "missed" || status === "overdue") &&
                                        !showOtherShiftWithEntered ? null : label}
                                      {completedByCall && <span className={styles.shiftCallLabel}>(โทร)</span>}
                                    </span>
                                  </Fragment>
                                ))}
                              </div>
                            ) : null}
                          </td>
                        );
                      })}
                      <td className={styles.totalCell} title="รวมตรวจสำเร็จ (เขียวเข้ม) และกำลังตรวจ (เขียวอ่อน) ตามประเภทรายงานที่เลือก">
                        {showPlanned && item.completedTotal == null
                          ? "-"
                          : (showPlanned ? (item.completedTotal ?? 0) + inProgressShiftCount : 0) + otherInspectionTotal}
                      </td>
                    </tr>
                    <tr className={styles.noteRow}>
                      <td colSpan={32} className={styles.agreementCell}>
                        <span>ข้อตกลงพิเศษ : </span>{item.specialAgreement || "-"}
                      </td>
                    </tr>
                    <tr className={styles.noteRow}>
                      <td colSpan={32} className={styles.liabilityCell}>
                        วงเงินรับผิดชอบ : {item.liabilityAmount || "-"}
                      </td>
                    </tr>
                    {/* Absorb extra height from the merged information cells, not the calendar. */}
                    <tr className={styles.calendarSpacerRow} aria-hidden="true">
                      <td colSpan={32} />
                    </tr>
                  </Fragment>
                  );
                })}
                {displayedRows.length === 0 && (
                  <tr>
                    {appliedFilters === null ? (
                      <td colSpan={38} className={styles.emptyPromptCell}>
                        <div className={styles.emptyState} role="status">
                          <div className={styles.emptyIconWrap} aria-hidden="true">
                            <div className={styles.emptyIconCircle}>
                              <svg
                                className={styles.emptyDocumentIcon}
                                viewBox="0 0 64 64"
                                fill="none"
                                xmlns="http://www.w3.org/2000/svg"
                              >
                                <path d="M20 10H37L46 19V51C46 53.2 44.2 55 42 55H20C17.8 55 16 53.2 16 51V14C16 11.8 17.8 10 20 10Z" stroke="currentColor" strokeWidth="4" strokeLinejoin="round" />
                                <path d="M36 10V20H46" stroke="currentColor" strokeWidth="4" strokeLinejoin="round" />
                                <circle cx="30" cy="35" r="6" stroke="currentColor" strokeWidth="3.5" />
                                <path d="M34.5 39.5L40 45" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" />
                              </svg>
                            </div>
                          </div>
                          <h3 className={styles.emptyTitle}>โปรดเลือก ภาค เขต</h3>
                          <div className={styles.emptyDivider} />
                          <p className={styles.emptyHint}>
                            <span className={styles.emptyHintIcon} aria-hidden="true">i</span>
                            เลือก ภาค และ เขต แล้วกดค้นหา
                          </p>
                        </div>
                      </td>
                    ) : (
                      <td colSpan={38} className={styles.emptyCell}>
                        {loading ? "กำลังโหลดข้อมูลรายงาน..." : "ไม่พบรายการจุดรักษาการณ์"}
                      </td>
                    )}
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {appliedFilters !== null && <div className={styles.tableFooter}>
            <span>แสดง {displayedRows.length} จาก {total} รายการ</span>
            <div className={styles.pagination}>
              <button type="button" className={styles.pageNavButton}
                disabled={isStatic || page <= 1 || loading}
                onClick={() => setPage((current) => Math.max(1, current - 1))}>
                ก่อนหน้า
              </button>
              <span className={styles.pageIndicator}>หน้า {page} / {totalPages}</span>
              <button type="button" className={styles.pageNavButton}
                disabled={isStatic || page >= totalPages || loading}
                onClick={() => setPage((current) => Math.min(totalPages, current + 1))}>
                ถัดไป
              </button>
            </div>
          </div>}
          {/* คำอธิบายรหัส D/N และสีสถานะ โดยใช้ CSS เดียวกับช่องในตาราง */}
          <div className={styles.previewNotice} role="group" aria-label="คำอธิบายรหัสกะและสีสถานะการตรวจ">
            <div style={{ marginBottom: 8, color: "#1F2937", fontWeight: 700 }}>
              รหัสกะ: D = กลางวัน | N = กลางคืน
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "10px 18px", alignItems: "center" }}>
              {([
                { status: "completed", color: "เขียวเข้ม", label: "ตรวจเรียบร้อย เข้างาน-ออกงาน" },
                { status: "completedCall", color: "เขียวเข้ม", label: "ตรวจแล้ว (โทร)" },
                { status: "checkin", color: "เขียวอ่อน", label: "เข้างาน แล้ว ยังไม่ ออกงาน (ผู้บังคับบัญชาตรวจสอบเหตุผลที่ไม่ลงเวลา)" },
                { status: "missed", color: "แดงอ่อน", label: "รอบแรกที่ขาด ยังไม่ตรวจตามแผน" },
                { status: "overdue", color: "แดงเข้ม", label: "ขาดตรวจต่อเนื่อง เลยกำหนดตามรอบ" },
                { status: "scheduled", color: "เทา", label: "มีแผน แต่ยังไม่ถึงวันตรวจ" },
              ] as const).map(({ status, color, label }) => (
                <span key={status} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  {(["D", "N"] as const).map((shift) => (
                    <span
                      key={shift}
                      className={`${styles.shiftMark} ${
                        status === "completed" || status === "completedCall" ? styles.shiftCompleted :
                        status === "checkin" ? styles.shiftCheckin :
                        status === "missed" ? styles.shiftMissed :
                        status === "overdue" ? styles.shiftOverdue : ""
                      }${status === "completedCall" ? ` ${styles.shiftCallMark}` : ""}`}
                      style={{
                        display: "inline-flex",
                        justifyContent: "center",
                        alignItems: "center",
                        minWidth: 22,
                        minHeight: 20,
                        ...(status === "scheduled" ? { backgroundColor: "#E5E7EB", color: "#111827" } : {}),
                      }}
                    >
                      {shift}
                      {status === "completedCall" && <span className={styles.shiftCallLabel}>(โทร)</span>}
                    </span>
                  ))}
                  <span style={{ color: "#000000" }}>{color} = {label}</span>
                </span>
              ))}
              {showOther && (
                <>
                  {([
                    { marks: ["D+R1", "N+R1"], status: "completed", label: "ตรวจตามแผนสำเร็จและงานติดตาม / มอบหมายตรวจครบ 1 ครั้ง" },
                    { marks: ["D+R1", "N+R1"], status: "checkin", label: "ตรวจตามแผนและงานติดตาม / มอบหมายเข้าตรวจแล้วแต่ยังไม่ออก 1 ครั้ง" },
                    { marks: ["D(R1)", "N(R1)"], status: "completed", label: "งานติดตาม / มอบหมาย ตรวจเข้า-ออกครบ 1 ครั้ง โดยไม่มีผลตรวจตามแผนสำเร็จที่แสดง" },
                    { marks: ["D(R1)", "N(R1)"], status: "checkin", label: "งานติดตาม / มอบหมาย เข้าตรวจแล้วแต่ยังไม่ออก 1 ครั้ง" },
                  ] as const).map(({ marks, status, label }) => (
                    <span key={`${marks[0]}-${status}`} style={{ display: "inline-flex", alignItems: "center", gap: 6, maxWidth: "100%", color: "#000000" }}>
                      {marks.map((mark) => (
                        <span
                          key={mark}
                          className={`${styles.shiftMark} ${status === "completed" ? styles.shiftCompleted : styles.shiftCheckin}`}
                          style={{ flex: "0 0 auto", minWidth: 44, minHeight: 20, padding: "2px 5px", whiteSpace: "nowrap" }}
                        >
                          {mark}
                        </span>
                      ))}
                      <span>{label}</span>
                    </span>
                  ))}
                  <span style={{ color: "#000000" }}>R = จำนวนครั้งที่ตรวจติดตาม / มอบหมาย (รวมคนเดิมตรวจซ้ำ เริ่มที่ R1) นับในคอลัมน์รวมตามตัวกรองที่เลือก</span>
                </>
              )}
            </div>
            <div style={{ marginTop: 8, color: "#000000" }}>
              {showOther ? "ไม่มีผลตรวจที่เลือกแสดงและไม่มีแผนที่เลือกแสดง = ช่องว่าง" : "ไม่มีแผน = ช่องว่าง"}
            </div>
          </div>
        </section>
      </div>
      <CheckpointMapModal
        mode="details"
        open={editingSite !== null}
        location={editingSite}
        canEditDetails={Boolean(getExportEmployeeCode())}
        onUpdateDetails={handleUpdateSiteDetails}
        onClose={() => setEditingSite(null)}
      />
    </main>
  );
}
