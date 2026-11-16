// src/services/workReportPlannedHistory.service.ts
// ประวัติรายงาน "ตามแผน" สำหรับตารางส่วนที่ 2 ในหน้า Checkpoint

import { api } from "../lib/api";

const TIME_RECORD_BASE_PATH = "/time-records";
const PLANNED_REPORT_BASE_PATH = "/work-reports/planned";

// Endpoint list-items รองรับ skip/limit โดยไม่ต้องสร้าง API ใหม่
const PAGE_SIZE = 200;
const LOOKUP_BATCH_SIZE = 8;

export type GetPlannedReportHistoryParams = {
  employee_code: string;
  work_date: string; // YYYY-MM-DD (วันที่ที่เลือกในตารางประวัติ)
};

/** ใช้รูปแบบเดียวกับ PlannedReportHistoryItem ในหน้า Checkpoint ปัจจุบัน */
export type PlannedReportHistoryItem = {
  workReportId: number;
  timeRecordId: number;
  documentNo: string;
  locationName: string;
  checkin: string | null;
  checkout: string | null;
  status: "in_progress" | "completed" | "cancelled";
};

type TimeRecordListItem = {
  time_record_id: number;
  location_name?: string | null;
  checkin?: string | null;
  checkout?: string | null;
};

type PlannedWorkReportResponse = {
  work_report_id: number;
  time_record_id: number;
  document_no: string | null;
  report_type: string;
  report_status?: string | null;
  is_active?: boolean | null;
  mark_flag?: boolean | null;
};

type ApiErrorLike = {
  status?: number;
  statusCode?: number;
  message?: string;
  response?: {
    status?: number;
    data?: { detail?: string | { message?: string } };
  };
  data?: { detail?: string | { message?: string } };
};

function getErrorStatus(error: unknown): number | null {
  if (!error || typeof error !== "object") return null;
  const value = error as ApiErrorLike;
  return value.response?.status ?? value.status ?? value.statusCode ?? null;
}

function getErrorDetail(error: unknown): string {
  if (typeof error === "string") return error;
  if (!error || typeof error !== "object") return "";
  const value = error as ApiErrorLike;
  const detail = value.response?.data?.detail ?? value.data?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail.message === "string") return detail.message;
  return value.message ?? "";
}

/**
 * ไม่พบ "รายงาน" ของ time_record นี้ = ข้ามรายการได้
 * แต่ 404 จาก URL ที่ยังไม่ได้ติดตั้ง (detail: Not Found) ต้องแจ้ง Error
 * ไม่เช่นนั้นทั้งตารางจะดูเหมือนว่าไม่มีประวัติเลย
 */
function isPlannedReportNotFound(error: unknown): boolean {
  const status = getErrorStatus(error);
  // src/lib/api.ts throws Error(detail) without exposing HTTP status.
  // Never suppress a known non-404 error, even if its message is similar.
  if (status !== null && status !== 404) return false;

  const detail = getErrorDetail(error)
    .trim()
    .replace(/^HTTP\s*404(?:\s*[:\-]\s*|\s+)/i, "")
    .trim();

  // Match only the Backend's specific 'missing report' detail.
  // Generic 'Not Found' indicates a missing endpoint and must be shown.
  return /^(?:work\s+report\s+not\s+found|planned\s+work\s+report\s+not\s+found|ไม่พบ(?:ข้อมูล)?รายงาน(?:ตามแผน)?)$/i.test(detail);
}

function validateParams(params: GetPlannedReportHistoryParams): void {
  if (!params.employee_code?.trim()) {
    throw new Error("ไม่พบรหัสพนักงานสำหรับค้นหาประวัติรายงานตามแผน");
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(params.work_date)) {
    throw new Error("วันที่ค้นหาประวัติต้องอยู่ในรูปแบบ YYYY-MM-DD");
  }
}

function toPositiveId(value: unknown, label: string): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value <= 0) {
    throw new Error(`ข้อมูล ${label} จาก Backend ไม่ถูกต้อง`);
  }
  return value;
}

async function loadTimeRecords(
  params: GetPlannedReportHistoryParams,
): Promise<TimeRecordListItem[]> {
  const allRecords: TimeRecordListItem[] = [];
  let skip = 0;

  // โหลดครบทุกหน้าของวันที่เลือก เพื่อไม่ให้รายงานที่เกิน 200 รายการตกหล่น
  while (true) {
    const records = await api.get<TimeRecordListItem[]>(
      `${TIME_RECORD_BASE_PATH}/list-items`,
      {
        employee_code: params.employee_code.trim(),
        work_date: params.work_date,
        skip,
        limit: PAGE_SIZE,
      },
    );

    if (!Array.isArray(records)) {
      throw new Error("รูปแบบรายการลงเวลาจาก Backend ไม่ถูกต้อง");
    }
    allRecords.push(...records);
    if (records.length < PAGE_SIZE) return allRecords;
    skip += records.length;
  }
}

async function loadPlannedReportForRecord(
  record: TimeRecordListItem,
): Promise<PlannedReportHistoryItem | null> {
  const timeRecordId = toPositiveId(record.time_record_id, "time_record_id");
  let report: PlannedWorkReportResponse;

  try {
    report = await api.get<PlannedWorkReportResponse>(
      `${PLANNED_REPORT_BASE_PATH}/time-record/${timeRecordId}`,
      { include_deleted: true }, // รวมรายการที่ยกเลิก เพื่อแสดงสถานะเดิม
    );
  } catch (error) {
    if (isPlannedReportNotFound(error)) return null;
    throw error; // 401/403/409/500, Network Error และ 404 ของ route ที่ไม่มีจริง
  }

  if (!report || report.report_type !== "planned") {
    throw new Error("Backend ส่งรายงานที่ไม่ใช่ประเภทตามแผนกลับมา");
  }

  const workReportId = toPositiveId(report.work_report_id, "work_report_id");
  if (toPositiveId(report.time_record_id, "report.time_record_id") !== timeRecordId) {
    throw new Error("รายงานตามแผนไม่ตรงกับ time_record ที่ค้นหา");
  }

  const cancelled =
    report.report_status === "cancelled" ||
    report.mark_flag === true ||
    report.is_active === false;

  return {
    workReportId,
    timeRecordId,
    documentNo: report.document_no?.trim() || "-",
    locationName: record.location_name?.trim() || "-",
    checkin: record.checkin ?? null,
    checkout: record.checkout ?? null,
    status: cancelled
      ? "cancelled"
      : record.checkout
        ? "completed"
        : "in_progress",
  };
}

export const workReportPlannedHistoryService = {
  /**
   * ประวัติรายงานตามแผนของพนักงานในวันที่เลือก
   *
   * 1. GET /api/time-records/list-items?employee_code=...&work_date=...
   * 2. GET /api/work-reports/planned/time-record/{time_record_id}
   *    (เฉพาะ time_record ที่มีรายงานตามแผนเท่านั้นจึงแสดงในตาราง)
   *
   * ไม่เรียก GET /work-reports/ ของรายงานนอกแผน
   * ไม่ลบ/แก้ข้อมูล และไม่แปลง HTTP Error เป็น []
   *
   * หมายเหตุ: เป็นการเรียกหลาย Request แบบจำกัดครั้งละ 8 รายการ
   * จนกว่า Backend จะมี API รายการประวัติแบบรวมโดยเฉพาะ
   */
  async getHistory(
    params: GetPlannedReportHistoryParams,
  ): Promise<PlannedReportHistoryItem[]> {
    validateParams(params);
    const records = await loadTimeRecords(params);
    const result: PlannedReportHistoryItem[] = [];
    const seenIds = new Set<number>();

    for (let offset = 0; offset < records.length; offset += LOOKUP_BATCH_SIZE) {
      const batch = records.slice(offset, offset + LOOKUP_BATCH_SIZE).filter((row) => {
        const id = toPositiveId(row.time_record_id, "time_record_id");
        if (seenIds.has(id)) return false;
        seenIds.add(id);
        return true;
      });
      const found = await Promise.all(batch.map(loadPlannedReportForRecord));
      for (const item of found) {
        if (item) result.push(item);
      }
    }

    return result.sort((a, b) => b.timeRecordId - a.timeRecordId);
  },
};
