// src/services/workReportPlannedLookup.service.ts

import { api } from "../lib/api";
import type {
  GetPlannedFormDataParams,
  PlannedFormDataResponse,
  PlannedHeadcountRow,
} from "../types/workReportPlannedLookup";

const BASE_PATH = "/work-reports/planned";

function buildFormDataQuery(params: GetPlannedFormDataParams): string {
  if (!Number.isSafeInteger(params.time_record_id) || params.time_record_id <= 0) {
    throw new Error("ไม่พบ time_record_id ที่ถูกต้องสำหรับโหลดรายงานตามแผน");
  }

  if (params.guard_duty_shift !== "day" && params.guard_duty_shift !== "night") {
    throw new Error("กรุณาเลือกผลัด รปภ. กลางวันหรือกลางคืน");
  }

  const query = new URLSearchParams();
  query.set("time_record_id", String(params.time_record_id));
  query.set("guard_duty_shift", params.guard_duty_shift);
  return query.toString();
}

function validateHeadcounts(
  value: unknown,
): asserts value is PlannedHeadcountRow[] {
  // Case C และรายงานที่ลบตำแหน่งทั้งหมด สามารถมีรายการกำลังพลว่างได้
  if (!Array.isArray(value)) {
    throw new Error("รูปแบบข้อมูลกำลังพลของหัวข้อ 1 จาก Backend ไม่ถูกต้อง");
  }

  for (const row of value) {
    if (!row || typeof row !== "object") {
      throw new Error("รูปแบบตำแหน่งกำลังพลจาก Backend ไม่ถูกต้อง");
    }

    const item = row as Partial<PlannedHeadcountRow>;
    if (typeof item.id !== "string" || !item.id.trim() ||
        typeof item.position !== "string" || !item.position.trim()) {
      throw new Error("ข้อมูลตำแหน่งกำลังพลจาก Backend ไม่ครบ");
    }

    if (!Number.isSafeInteger(item.total) || item.total! < 0 ||
        !Number.isSafeInteger(item.absent) || item.absent! < 0 ||
        item.absent! > item.total!) {
      throw new Error("จำนวนกำลังพลจาก Backend ไม่ถูกต้อง");
    }
  }
}

/**
 * Backend ต้องส่ง last_saved เสมอ:
 * - null = ยังไม่มีการบันทึกจริงของผลัด/จุดรักษาการณ์ที่เลือก
 * - object = วันเวลาและผู้บันทึกจริงจากฐานข้อมูล
 * ไม่ใช้ข้อมูลของผู้ที่กำลังเปิดฟอร์มแทน และไม่แปลง field ที่หายไปเป็น null
 * เพื่อรักษา A/B/C เดิม หาก API เวอร์ชันเก่ายังไม่ส่ง field นี้ จะไม่บล็อกการโหลดรายงาน
 */
function validateLastSaved(value: unknown): void {
  if (value === null) return;

  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("รูปแบบข้อมูลการบันทึกล่าสุดจาก Backend ไม่ถูกต้อง");
  }

  const item = value as Record<string, unknown>;
  if (
    typeof item.saved_at !== "string" ||
    !/^\d{4}-\d{2}-\d{2}T/.test(item.saved_at) ||
    !Number.isFinite(Date.parse(item.saved_at)) ||
    typeof item.saved_by_code !== "string" ||
    !item.saved_by_code.trim() ||
    (item.saved_by_name !== null &&
      item.saved_by_name !== undefined &&
      typeof item.saved_by_name !== "string")
  ) {
    throw new Error("ข้อมูลวันที่ เวลา หรือผู้บันทึกล่าสุดจาก Backend ไม่ถูกต้อง");
  }
}

export const workReportPlannedLookupService = {
  /** null means the report has only an unedited header; let the user choose. */
  async getSavedShift(timeRecordId: number): Promise<"day" | "night" | null> {
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id สำหรับตรวจผลัดที่บันทึก");
    }
    const result = await api.get<{ guard_duty_shift: "day" | "night" | null }>(
      `${BASE_PATH}/time-record/${timeRecordId}/saved-shift`,
    );
    if (!result || !Object.prototype.hasOwnProperty.call(result, "guard_duty_shift") ||
        (result.guard_duty_shift !== null &&
         result.guard_duty_shift !== "day" && result.guard_duty_shift !== "night")) {
      throw new Error("Backend ส่งผลัด รปภ. ที่บันทึกไว้ไม่ถูกต้อง");
    }
    return result.guard_duty_shift;
  },

  /**
   * โหลดรายงานตามแผนผ่าน Backend เพียง 1 request
   *
   * A: รายงานปัจจุบัน (หัวข้อ 1-7)
   * B: รายงานก่อนหน้าล่าสุดของหน่วยงานและผลัด รปภ. เดียวกัน (หัวข้อ 1-2)
   * C: ไม่มีรายงาน เริ่มรายการกำลังพลว่าง ให้ผู้ใช้เพิ่มตำแหน่งเอง
   *
   * guard_duty_shift คือผลัด รปภ. ที่ผู้ใช้เลือกใน RecorPlan
   * ไม่ใช่ time_record.shift_id ของสายตรวจ
   *
   * Endpoint หลังผ่าน api.ts:
   * GET /api/work-reports/planned/form-data
   *
   * ห้ามแปลง HTTP 404/409/500 หรือ Network Error ให้กลายเป็น case C
   */
  async getFormData(
    params: GetPlannedFormDataParams,
  ): Promise<PlannedFormDataResponse> {
    const query = buildFormDataQuery(params);
    const result = await api.get<PlannedFormDataResponse>(
      `${BASE_PATH}/form-data?${query}`,
    );

    if (!result || (result.case !== "A" && result.case !== "B" && result.case !== "C")) {
      throw new Error("รูปแบบข้อมูลรายงานตามแผนจาก Backend ไม่ถูกต้อง");
    }

    // ตรวจสอบฟิลด์ใหม่เฉพาะเมื่อ Backend ส่งมา เพื่อคง A/B/C รุ่นเดิม
    // หากไม่มีฟิลด์นี้ ให้ Frontend แสดงข้อความว่า Backend ยังไม่ส่งข้อมูล
    // ห้ามแปลงเป็น null เพราะ null หมายถึงตรวจแล้วว่าไม่มีการบันทึก
    if (Object.prototype.hasOwnProperty.call(result, "last_saved")) {
      validateLastSaved((result as unknown as { last_saved: unknown }).last_saved);
    }

    if (result.case === "C") {
      validateHeadcounts(result.headcounts);
      return result;
    }

    if (
      !result.report ||
      !result.report.sections ||
      !Array.isArray(result.report.sections["2"]) ||
      result.report.guardDutyShift !== params.guard_duty_shift
    ) {
      throw new Error("ข้อมูลรายงานตามแผนไม่ครบหรือผลัด รปภ. ไม่ตรงกับที่เลือก");
    }

    validateHeadcounts(result.report.headcounts);

    if (
      result.case === "A" &&
      (["3", "4", "5", "6", "7"] as const).some(
        (section) => !Array.isArray(result.report.sections[section]),
      )
    ) {
      throw new Error("ข้อมูลรายงานปัจจุบันหัวข้อ 3-7 ไม่ครบ");
    }

    return result;
  },
};
