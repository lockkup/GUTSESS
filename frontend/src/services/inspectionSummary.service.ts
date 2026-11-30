// src/services/inspectionSummary.service.ts
// MO-AO-F008 - Inspection Summary (read-only)

import { api, type QueryParams } from "../lib/api";

const INSPECTION_SUMMARY_BASE_PATH = "/inspection-summary";

// ============================================================
// Filter Options
// ============================================================

export type InspectionSummaryFilterOption = {
  id: number;
  name: string;
  department_id: number | null;
  division_id: number | null;
};

export type InspectionSummaryUnitOption = {
  id: number;
  contract_code: string;
  name: string;
  department_id: number;
  division_id: number;
  route_id: number;
};

export type InspectionSummaryFilterOptions = {
  departments: InspectionSummaryFilterOption[];
  divisions: InspectionSummaryFilterOption[];
  routes: InspectionSummaryFilterOption[];
  units: InspectionSummaryUnitOption[];
};

// ============================================================
// Rule Set history - rules effective within the selected month
// ============================================================

export type InspectionSummaryRulePeriod = {
  rule_set_id: number;
  inspection_mode: string; // DAILY, WEEKLY, FLEXIBLE_7, etc.
  effective_from: string; // YYYY-MM-DD
  effective_to: string | null; // YYYY-MM-DD
  version_no: number;
};

// ============================================================
// Inspection Events / Daily Summary
// ============================================================

export type InspectionSummaryEvent = {
  assignment_id: number;
  planned_date: string; // YYYY-MM-DD
  actual_date: string | null; // YYYY-MM-DD

  // ผลัดตามแผนและผลัดที่เข้าตรวจจริง (อาจต่างกัน)
  shift_id: number;
  actual_shift_id: number | null;

  // Rule Set / Rule Run that actually generated this Assignment
  schedule_rule_set_id: number | null;
  schedule_rule_run_id: number | null;
  inspection_mode: string | null;
  rule_run_start_date: string | null; // YYYY-MM-DD
  rule_run_end_date: string | null; // YYYY-MM-DD

  status: string;
  started_at: string | null;
  completed_at: string | null;

  time_record_id: number | null;
  work_report_id: number | null;
  document_no: string | null;
  has_checkin_checkout: boolean;
  has_planned_report: boolean;
  counted_as_completed: boolean;
};

export type InspectionSummaryDay = {
  day: number;
  planned_day: number;
  planned_night: number;
  completed_day: number;
  completed_night: number;
};

// ============================================================
// Unit / Monthly Report
// ============================================================

export type InspectionSummaryApiRow = {
  route_site_location_id: number;
  location_id: number;
  contract_code: string | null;
  location_name: string;

  department_id: number;
  division_id: number;
  route_id: number;

  supervisor: string | null;
  telephone: string | null;
  liability_amount: string | null;
  location_detail: string | null;

  effective_from: string; // YYYY-MM-DD
  inspection_mode: string | null;
  frequency: string;
  frequency_source: string;
  rule_periods: InspectionSummaryRulePeriod[];

  planned_day_total: number;
  planned_night_total: number;
  completed_day_total: number;
  completed_night_total: number;
  completed_total: number;

  days: InspectionSummaryDay[];
  events: InspectionSummaryEvent[];
};

export type InspectionSummaryResponse = {
  month: number;
  year: number; // ค.ศ. (Gregorian)
  days_in_month: number;

  total: number;
  page: number;
  page_size: number;
  total_pages: number;

  rows: InspectionSummaryApiRow[];
};

export type InspectionSummaryParams = {
  month: number;
  year: number; // ต้องส่งเป็น ค.ศ. (หน้า UI แปลงจาก พ.ศ.)
  department_id?: number;
  division_id?: number;
  route_id?: number;
  contract_code?: string;
  page?: number;
  page_size?: number;
};

// ============================================================
// Inspection Summary Service
// ============================================================

export const inspectionSummaryService = {
  /**
   * โหลดตัวเลือกภาค / เขต / เส้นทาง / หน่วยงาน
   * GET /api/inspection-summary/filter-options
   */
  getFilterOptions() {
    return api.get<InspectionSummaryFilterOptions>(
      `${INSPECTION_SUMMARY_BASE_PATH}/filter-options`,
    );
  },

  /**
   * โหลดสถิติการตรวจรายเดือน พร้อมข้อมูลวันที่ 1-31
   * GET /api/inspection-summary/monthly
   *
   * WEEKLY หมายถึงตรวจตามวันประจำสัปดาห์ที่กำหนด ไม่ใช่ FLEXIBLE_7
   * จำนวนแผนและจำนวนตรวจจริงคำนวณโดย Backend
   */
  getMonthlyReport(params: InspectionSummaryParams) {
    const queryParams: QueryParams = {
      month: params.month,
      year: params.year,
      department_id: params.department_id,
      division_id: params.division_id,
      route_id: params.route_id,
      contract_code: params.contract_code?.trim() || undefined,
      page: params.page,
      page_size: params.page_size,
    };

    return api.get<InspectionSummaryResponse>(
      `${INSPECTION_SUMMARY_BASE_PATH}/monthly`,
      queryParams,
    );
  },
};
