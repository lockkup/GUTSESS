// src/types/workReportPlannedHistory.ts
// Types for planned work report history on the Checkpoint page.
// These types describe the existing read-only history service.
// Do not mix planned and unplanned report types.

/** Status displayed in Checkpoint's planned report history table. */
export type PlannedReportHistoryStatus =
  | "in_progress"
  | "completed"
  | "cancelled";

/** Parameters for workReportPlannedHistoryService.getHistory(). */
export type GetPlannedReportHistoryParams = {
  employee_code: string;
  work_date: string; // YYYY-MM-DD
};

/** One row in section 2: Planned report history on the Checkpoint page. */
export type PlannedReportHistoryItem = {
  workReportId: number;
  timeRecordId: number;
  documentNo: string;
  locationName: string;
  checkin: string | null;
  checkout: string | null;
  status: PlannedReportHistoryStatus;
};

/**
 * Existing GET /api/time-records/list-items response fields used by history.
 * The backend can return additional fields; only these are required here.
 */
export type PlannedHistoryTimeRecord = {
  time_record_id: number;
  location_name?: string | null;
  checkin?: string | null;
  checkout?: string | null;
};

/**
 * Existing GET /api/work-reports/planned/time-record/{time_record_id}
 * response fields used by history. The service validates report_type at runtime.
 */
export type PlannedHistoryWorkReport = {
  work_report_id: number;
  time_record_id: number;
  document_no: string | null;
  report_type: string;
  report_status?: string | null;
  is_active?: boolean | null;
  mark_flag?: boolean | null;
};
