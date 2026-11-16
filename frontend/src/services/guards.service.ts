
// src/services/guards.service.ts

import { api } from "../lib/api";
import type { GuardLookupResponse } from "@/types/guards";

const GUARDS_BASE_PATH = "/guards";

export const guardsService = {
  /**
   * ค้นหาพนักงานจากตาราง guards ที่มีอยู่เดิม
   * GET /api/guards/{guards_id}
   *
   * คืน null เฉพาะเมื่อ Backend ตอบว่าไม่พบข้อมูลพนักงาน
   * ไม่ซ่อนข้อผิดพลาดการเชื่อมต่อหรือสถานะอื่น
   */
  async getGuardById(guardsId: string): Promise<GuardLookupResponse | null> {
    const code = guardsId.trim();

    if (!code || code.length > 10) {
      throw new Error("กรุณาระบุรหัสพนักงานที่มีความยาว 1–10 ตัวอักษร");
    }

    let result: GuardLookupResponse;

    try {
      result = await api.get<GuardLookupResponse>(
        `${GUARDS_BASE_PATH}/${encodeURIComponent(code)}`,
      );
    } catch (error) {
      // src/lib/api.ts โยน Error(detail) ที่ได้รับจาก FastAPI
      if (
        error instanceof Error &&
        error.message.trim() === "ไม่พบข้อมูลพนักงาน"
      ) {
        return null;
      }
      throw error;
    }

    if (
      !result ||
      result.employee_code !== code ||
      typeof result.full_name !== "string" ||
      !result.full_name.trim() ||
      (result.name_prefix != null &&
        typeof result.name_prefix !== "string") ||
      (result.position_name != null &&
        typeof result.position_name !== "string")
    ) {
      throw new Error("ข้อมูลพนักงานที่ได้รับจาก Backend ไม่ถูกต้อง");
    }

    return result;
  },
};
