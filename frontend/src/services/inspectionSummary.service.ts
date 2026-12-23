// src/services/inspectionSummary.service.ts
// MO-AO-F008 - Inspection Summary / PDF Export

import { api, API_ORIGIN, type QueryParams } from "../lib/api";

const INSPECTION_SUMMARY_BASE_PATH = "/inspection-summary";
const EXPORTS_PATH = `${INSPECTION_SUMMARY_BASE_PATH}/exports`;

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
  call_status: number | null;
  call_datetime: string | null;
  completed_by_call: boolean;
};

export type InspectionSummaryDay = {
  day: number;
  planned_day: number;
  planned_night: number;
  completed_day: number;
  completed_night: number;
  // จำนวนครั้งที่ตรวจติดตาม / มอบหมาย นับจาก time_record_id ไม่ซ้ำ
  // รวมการตรวจซ้ำของพนักงานคนเดิม แยกตามผลัดและสถานะ
  // R เริ่มที่ R1 โดยไม่ลบ 1 และไม่นับรวมในยอดตรวจตามแผน
  other_day_completed: number;
  other_night_completed: number;
  other_day_checkin: number;
  other_night_checkin: number;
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
  requires_call: boolean;
  has_call_record: boolean;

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
  include_other?: boolean;
};

// ============================================================
// Site Details Update
// ============================================================

export type InspectionSummarySiteDetailsUpdateRequest = {
  employee_code: string;
  location_id: number;
  department_id: number;
  division_id: number;
  route_id: number;
  location_detail: string | null;
  supervisor: string | null;
  telephone: string | null;
  liability_amount: string | null;
};

export type InspectionSummarySiteDetailsUpdateResponse = Omit<
  InspectionSummarySiteDetailsUpdateRequest,
  "employee_code"
> & {
  updated_at: string;
};

// ============================================================
// PDF Export Jobs
// ============================================================

export type InspectionSummaryExportJobStatus =
  | "queued"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled"
  | "expired";

export type InspectionSummaryExportFilters = {
  include_planned?: boolean;
  include_other?: boolean;
  month: number;
  year: number; // ค.ศ.
  department_id: number;
  division_id: number;
  route_id?: number | null;
  contract_code?: string | null;
};

export type InspectionSummaryExportCreate = {
  filters: InspectionSummaryExportFilters;
  include_images?: false;
  requested_by: string;
};

export type InspectionSummaryExportAction = {
  updated_by: string;
};

export type InspectionSummaryExportResponse = {
  report_export_job_id: number;
  report_type: "inspection_summary";
  queue_key?: string;
  filters_json: InspectionSummaryExportFilters;
  include_images: boolean;
  job_status: InspectionSummaryExportJobStatus;
  progress_current: number;
  progress_total: number;
  download_filename: string | null;
  file_size_bytes: number | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  expires_at: string | null;
  requested_by: string;
  updated_by: string | null;
  mark_flag: boolean;
  created_at: string;
  updated_at: string;
};

export type InspectionSummaryExportListParams = {
  skip?: number;
  limit?: number;
  requested_by?: string;
  job_status?: InspectionSummaryExportJobStatus;
  include_deleted?: boolean;
};

// ============================================================
// PDF Export transport (ใช้กลไกระบุผู้ใช้งานเดิมเฉพาะ Local DEV)
// ไม่แก้ api.ts และไม่ใช้รหัสพนักงานเป็น token ใน Production
// ============================================================

function getExportHeaders(accept = "application/json"): Headers {
  const headers = new Headers({ Accept: accept });
  const token = localStorage.getItem("auth_token") || localStorage.getItem("access_token");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  if (import.meta.env.DEV) {
    let employeeCode = "";
    try {
      const employee = JSON.parse(localStorage.getItem("auth_employee") || "null") as {
        employee_code?: unknown;
      } | null;
      if (typeof employee?.employee_code === "string") {
        employeeCode = employee.employee_code.trim();
      }
    } catch {
      // รองรับข้อมูล Login เดิม
    }
    employeeCode ||= localStorage.getItem("emp_code")?.trim() || "";
    if (!/^\d{6}$/.test(employeeCode)) {
      throw new Error("ไม่พบรหัสพนักงานจากข้อมูล Login");
    }
    headers.set("X-Employee-Code", employeeCode);
  }
  if (API_ORIGIN.includes(".loca.lt")) {
    headers.set("bypass-tunnel-reminder", "1");
  }
  return headers;
}

async function checkExportResponse(response: Response): Promise<void> {
  if (response.ok) return;
  const raw = await response.text();
  let message = raw;
  try {
    const data = JSON.parse(raw);
    message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail ?? data);
  } catch {
    // Response อาจไม่ใช่ JSON
  }
  throw new Error(message || `HTTP ${response.status}`);
}

async function exportRequest<T>(
  path: string,
  method: "GET" | "POST" | "PATCH",
  body?: unknown,
  params?: QueryParams,
): Promise<T> {
  const headers = getExportHeaders();
  const url = new URL(`${API_ORIGIN}${path}`);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const response = await fetch(url.toString(), {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  await checkExportResponse(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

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
      include_other: params.include_other ?? false,
    };

    return api.get<InspectionSummaryResponse>(
      `${INSPECTION_SUMMARY_BASE_PATH}/monthly`,
      queryParams,
    );
  },

  /** แก้ไขข้อมูลหน่วยงานผ่าน API เดิม โดยไม่แก้ไขพิกัด */
  updateSiteDetails(payload: InspectionSummarySiteDetailsUpdateRequest) {
    return api.post<InspectionSummarySiteDetailsUpdateResponse>(
      "/patrol-areas/update-details",
      payload,
    );
  },

  /** สร้าง PDF Job ทั้งรายงาน ไม่ส่ง page / page_size */
  createExport(payload: InspectionSummaryExportCreate) {
    return exportRequest<InspectionSummaryExportResponse>(EXPORTS_PATH, "POST", {
      filters: {
        include_planned: payload.filters.include_planned ?? true,
        include_other: payload.filters.include_other ?? false,
        month: payload.filters.month,
        year: payload.filters.year,
        department_id: payload.filters.department_id,
        division_id: payload.filters.division_id,
        route_id: payload.filters.route_id ?? null,
        contract_code: payload.filters.contract_code?.trim() || null,
      },
      include_images: false,
      requested_by: payload.requested_by,
    });
  },

  /** โหลดประวัติ PDF Job ของผู้ใช้ปัจจุบัน */
  getExports(params: InspectionSummaryExportListParams = {}) {
    const queryParams: QueryParams = {
      skip: params.skip,
      limit: params.limit,
      requested_by: params.requested_by,
      job_status: params.job_status,
      include_deleted: params.include_deleted,
    };

    return exportRequest<InspectionSummaryExportResponse[]>(EXPORTS_PATH, "GET", undefined, queryParams);
  },

  /** ตรวจสถานะและความคืบหน้าของ PDF Job */
  getExportStatus(exportJobId: number, includeDeleted = false) {
    return exportRequest<InspectionSummaryExportResponse>(
      `${EXPORTS_PATH}/${exportJobId}`,
      "GET",
      undefined,
      { include_deleted: includeDeleted },
    );
  },

  /**
   * ดาวน์โหลด PDF เป็น Blob เพื่อให้ UI จัดการชื่อไฟล์และการดาวน์โหลด
   * api.get() เดิมอ่าน response.text() จึงไม่ใช้กับ PDF binary
   */
  async downloadExport(exportJobId: number): Promise<Blob> {
    const response = await fetch(`${API_ORIGIN}${EXPORTS_PATH}/${exportJobId}/download`, {
      method: "GET",
      headers: getExportHeaders("application/pdf"),
    });
    await checkExportResponse(response);

    if (!response.headers.get("content-type")?.toLowerCase().includes("application/pdf")) {
      throw new Error("API ไม่ได้ส่งไฟล์ PDF กลับมา");
    }

    return response.blob();
  },

  /** ยกเลิก Job ที่อยู่ในสถานะ queued / processing */
  cancelExport(exportJobId: number, payload: InspectionSummaryExportAction) {
    return exportRequest<InspectionSummaryExportResponse>(
      `${EXPORTS_PATH}/${exportJobId}/cancel`,
      "PATCH",
      payload,
    );
  },

  /** สั่งสร้างใหม่จาก Job ที่ failed / expired */
  retryExport(exportJobId: number, payload: InspectionSummaryExportAction) {
    return exportRequest<InspectionSummaryExportResponse>(
      `${EXPORTS_PATH}/${exportJobId}/retry`,
      "POST",
      payload,
    );
  },

  /** ลบประวัติ Job แบบ soft delete (HTTP 204) */
  deleteExport(exportJobId: number, payload: InspectionSummaryExportAction) {
    return exportRequest<void>(`${EXPORTS_PATH}/${exportJobId}/delete`, "PATCH", payload);
  },
};
