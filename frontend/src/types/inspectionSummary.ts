// src/types/inspectionSummary.ts
// MO-AO-F008 - Inspection Summary (Read-only)
// ชื่อฟิลด์ตรงกับ Backend: app.schemas.inspection_summary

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
// Assignment / Check-in / Check-out
// ============================================================

export type InspectionSummaryEvent = {
  assignment_id: number;
  planned_date: string; // YYYY-MM-DD (วันที่ตามแผน)
  actual_date: string | null; // YYYY-MM-DD (วันที่ตรวจจริง)

  // กะตามแผนอาจไม่ตรงกับกะที่ใช้เข้าตรวจจริง
  shift_id: number;
  actual_shift_id: number | null;

  status: string;
  started_at: string | null; // ISO datetime
  completed_at: string | null; // ISO datetime

  time_record_id: number | null;
  work_report_id: number | null;
  document_no: string | null;
  has_checkin_checkout: boolean;
  has_planned_report: boolean;
  counted_as_completed: boolean;
};

// ============================================================
// สรุปการตรวจรายวัน แยกกะกลางวัน/กลางคืน
// ============================================================

export type InspectionSummaryDay = {
  day: number; // 1-31
  planned_day: number;
  planned_night: number;
  completed_day: number;
  completed_night: number;
};

// ============================================================
// หน่วยงานและสถิติรายเดือน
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

  planned_day_total: number;
  planned_night_total: number;
  completed_day_total: number;
  completed_night_total: number;
  completed_total: number;

  days: InspectionSummaryDay[];
  events: InspectionSummaryEvent[];
};

// ============================================================
// GET /api/inspection-summary/monthly
// ============================================================

export type InspectionSummaryResponse = {
  month: number; // 1-12
  year: number; // ค.ศ.
  days_in_month: number;

  total: number;
  page: number;
  page_size: number;
  total_pages: number;

  rows: InspectionSummaryApiRow[];
};

// ============================================================
// Query Parameters
// ============================================================

export type InspectionSummaryParams = {
  month: number;
  year: number; // ค.ศ. (Frontend แปลงจาก พ.ศ. ก่อนส่ง)
  department_id?: number;
  division_id?: number;
  route_id?: number;
  contract_code?: string;
  page?: number;
  page_size?: number;
};
