// src/services/workReport.service.ts

import { api } from "../lib/api";
import type {
  GuardDutyShift,
  OnPlanReportDraft,
} from "../pages/Attendance/RecorPlan/RecorPlan";
import type {
  WorkReportAction,
  WorkReportCreate,
  WorkReportDetailAction,
  WorkReportDetailCreate,
  WorkReportDetailListParams,
  WorkReportDetailResponse,
  WorkReportDetailUpdate,
  WorkReportItemAction,
  WorkReportItemCreate,
  WorkReportItemListParams,
  WorkReportItemResponse,
  WorkReportItemTypeListParams,
  WorkReportItemTypeResponse,
  WorkReportItemUpdate,
  WorkReportListParams,
  WorkReportPurposeListParams,
  WorkReportPurposeResponse,
  WorkReportResponse,
  WorkReportUpdate,
} from "../types/workReport";

const PURPOSE_BASE_PATH = "/work-report-purposes";
const ITEM_TYPE_BASE_PATH = "/work-report-item-types";
const PERSONNEL_POSITION_BASE_PATH = "/work-report-personnel-positions";
const WORK_REPORT_BASE_PATH = "/work-reports";
const WORK_REPORT_ITEM_BASE_PATH = "/work-report-items";
const WORK_REPORT_DETAIL_BASE_PATH = "/work-report-details";

export type WorkReportPersonnelPositionResponse = {
  personnel_position_id: number;
  position_name: string;
  sequence_no: number;
  is_active: boolean;
  mark_flag: boolean;
  created_at: string;
  updated_at: string;
  created_by: string;
  updated_by: string | null;
};

export type WorkReportPersonnelPositionListParams = {
  skip?: number;
  limit?: number;
  position_name?: string;
  is_active?: boolean;
  include_deleted?: boolean;
};

export type WorkReportItemImageResponse = {
  time_record_image_id: number;
  time_record_id: number;
  work_report_item_id: number | null;
  image_type: string;
  sequence_no: number;
  image_path: string;
  created_at: string;
  created_by: string;
};

export type SaveWorkReportItemImagesPayload = {
  image_base64_values: string[];
  updated_by: string;

  /**
   * ต้องเรียงตำแหน่งตรงกับ image_base64_values
   * - number = รูปเดิมที่ยังคงอยู่
   * - null = รูปใหม่ / รูปที่แทนรูปเดิม
   */
  image_ids?: Array<number | null>;

  /**
   * รูปเดิมที่ผู้ใช้ลบหรือเปลี่ยนออก
   */
  deleted_image_ids?: number[];
};

/** ข้อมูลสร้างหัวรายงานตามแผน โดยไม่ส่ง purpose_selections ของรายงานนอกแผน */
export type PlannedWorkReportCreate = {
  time_record_id: number;
  guard_shift_id: number;
};

/**
 * Backend ใช้ WorkReportResponse เป็น response_model ของรายงานตามแผน
 * บางรุ่นอาจยังไม่ส่ง report_type / guard_shift_id ใน Response
 */
export type PlannedWorkReportResponse = WorkReportResponse & {
  report_type?: "planned";
  guard_shift_id?: number | null;
};

export type PlannedWorkReportDraftSave = Omit<OnPlanReportDraft, "guardDutyShift"> & {
  guardDutyShift: GuardDutyShift;
  updated_by: string;
};

/** PATCH ส่งเฉพาะหัวข้อที่แก้: แต่ละหัวข้อ/จุดที่ส่งมาเป็นรายการทั้งหมดของส่วนนั้น */
export type PlannedWorkReportDraftPatch = {
  guardDutyShift: GuardDutyShift;
  updated_by: string;
  headcounts?: OnPlanReportDraft["headcounts"];
  headcountNote?: string;
  sections?: Partial<OnPlanReportDraft["sections"]>;
  siteDetails?: OnPlanReportDraft["siteDetails"];
  siteAccessPermissions?: Record<
    string,
    NonNullable<OnPlanReportDraft["siteAccessPermissions"]>[string] | null
  >;
};

export type PlannedGuardShiftChange = {
  expected_guard_duty_shift: GuardDutyShift;
  guard_duty_shift: GuardDutyShift;
  updated_by: string;
};

export const workReportService = {
  /**
   * Master Data: วัตถุประสงค์การเข้าหน่วยงาน
   * GET /api/work-report-purposes/
   */
  getWorkReportPurposes(
    params: WorkReportPurposeListParams = {
      is_active: true,
      include_deleted: false,
    },
  ) {
    return api.get<WorkReportPurposeResponse[]>(
      `${PURPOSE_BASE_PATH}/`,
      params,
    );
  },

  /**
   * Master Data: ประเภทสิ่งที่ดำเนินการ
   * GET /api/work-report-item-types/
   */
  getWorkReportItemTypes(
    params: WorkReportItemTypeListParams = {
      is_active: true,
      include_deleted: false,
    },
  ) {
    return api.get<WorkReportItemTypeResponse[]>(
      `${ITEM_TYPE_BASE_PATH}/`,
      params,
    );
  },

  /**
   * Master Data: ตำแหน่งกำลังพลสำหรับหัวข้อ 1 ของรายงานตามแผน
   * GET /api/work-report-personnel-positions/
   */
  getWorkReportPersonnelPositions(
    params: WorkReportPersonnelPositionListParams = {},
  ) {
    return api.get<WorkReportPersonnelPositionResponse[]>(
      `${PERSONNEL_POSITION_BASE_PATH}/`,
      {
        skip: 0,
        limit: 100,
        is_active: true,
        include_deleted: false,
        ...params,
      },
    );
  },

  /**
   * สร้างรายงานประจำ time_record
   * POST /api/work-reports/
   */
  createWorkReport(payload: WorkReportCreate) {
    return api.post<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/`,
      payload,
    );
  },

  /**
   * สร้าง work_report เปล่าพร้อม document_no ถ้ายังไม่มี
   * ถ้ามีอยู่แล้วจะคืนรายการเดิม
   *
   * POST /api/work-reports/time-record/{time_record_id}/ensure
   * ใช้กับรายงานนอกแผนเท่านั้น
   */
  ensureWorkReportByTimeRecordId(timeRecordId: number) {
    return api.post<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/time-record/${timeRecordId}/ensure`,
    );
  },

  /**
   * สร้างหัวรายงานตามแผน และให้ Backend ออก document_no
   * POST /api/work-reports/planned
   *
   * เรียกหลัง Lookup A/B/C สำเร็จและรู้ guard_shift_id จริงแล้วเท่านั้น
   * ห้ามใช้ time_record.shift_id ของสายตรวจแทน guard_shift_id
   * Backend บังคับ time_record_id ไม่ซ้ำ; หากมีรายงานแล้วจะตอบ 409
   * การสร้างนี้ยังไม่บันทึกรายการหัวข้อ 1-7
   */
  createPlannedWorkReport(payload: PlannedWorkReportCreate) {
    return api.post<PlannedWorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/planned`,
      payload,
    );
  },

  /**
   * อ่านหัวรายงานตามแผนผ่าน time_record_id
   * GET /api/work-reports/planned/time-record/{time_record_id}
   * 404 หมายถึงยังไม่มีหัวรายงานตามแผน (ไม่สร้างอัตโนมัติ)
   */
  getPlannedWorkReportByTimeRecordId(
    timeRecordId: number,
    includeDeleted = false,
  ) {
    return api.get<PlannedWorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/planned/time-record/${timeRecordId}`,
      { include_deleted: includeDeleted },
    );
  },

  /** บันทึกหัวข้อ 1–7 ของรายงานตามแผนในรายการลงเวลาเดิม */
  savePlannedReportDraft(
    timeRecordId: number,
    payload: PlannedWorkReportDraftSave,
  ) {
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id ที่ถูกต้องสำหรับบันทึกรายงานตามแผน");
    }
    return api.put<PlannedWorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/planned/time-record/${timeRecordId}/draft`,
      payload,
    );
  },

  /** บันทึกเฉพาะส่วนที่ส่งมา โดยไม่เปลี่ยนหัวข้อหรือจุดอื่น */
  patchPlannedReportDraft(
    timeRecordId: number,
    payload: PlannedWorkReportDraftPatch,
  ) {
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id ที่ถูกต้องสำหรับบันทึกรายงานตามแผน");
    }
    return api.patch<PlannedWorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/planned/time-record/${timeRecordId}/draft`,
      payload,
    );
  },

  /** ยืนยันแก้ผลัดของรายงานเดิม โดยคงเลขเอกสารและรายการเดิม */
  changePlannedReportGuardShift(
    timeRecordId: number,
    payload: PlannedGuardShiftChange,
  ) {
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id ที่ถูกต้องสำหรับแก้ผลัด รปภ.");
    }
    return api.patch<PlannedWorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/planned/time-record/${timeRecordId}/guard-shift`,
      payload,
    );
  },

  /**
   * ค้นหารายงานด้วย time_record_id
   * GET /api/work-reports/time-record/{time_record_id}
   */
  getWorkReportByTimeRecordId(timeRecordId: number) {
    return api.get<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/time-record/${timeRecordId}`,
    );
  },

  getWorkReportById(workReportId: number) {
    return api.get<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/${workReportId}`,
    );
  },

  getWorkReports(params?: WorkReportListParams) {
    return api.get<WorkReportResponse[]>(
      `${WORK_REPORT_BASE_PATH}/`,
      params,
    );
  },

  updateWorkReport(workReportId: number, payload: WorkReportUpdate) {
    return api.patch<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/${workReportId}`,
      payload,
    );
  },

  /**
   * ยกเลิกบันทึกรายงานโดยไม่ลบรายละเอียดเดิม
   *
   * Backend จะเปลี่ยน:
   * - is_active = false
   * - mark_flag = false
   * - report_status = "cancelled"
   *
   * PATCH /api/work-reports/{work_report_id}/cancel
   */
  cancelWorkReport(
    workReportId: number,
    payload: WorkReportAction,
  ) {
    return api.patch<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/${workReportId}/cancel`,
      payload,
    );
  },

  /**
   * บันทึกภาพลายเซ็นของรายงาน
   * POST /api/work-reports/{work_report_id}/signature
   */
  saveWorkReportSignature(
    workReportId: number,
    payload: {
      signature_base64: string;
      updated_by: string;
    },
  ) {
    return api.post<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/${workReportId}/signature`,
      payload,
    );
  },

  /**
   * ล้างข้อมูลบันทึกรายงานของ work_report นี้
   *
   * Backend จะ:
   * - ไม่ลบ time_record
   * - คง work_report_id / time_record_id เดิม
   * - ล้าง additional_note
   * - soft delete work_report_item ที่เกี่ยวข้อง
   * - soft delete work_report_detail ที่เกี่ยวข้อง
   *
   * DELETE /api/work-reports/{work_report_id}
   */
  deleteWorkReport(workReportId: number, payload: WorkReportAction) {
    return api.deleteBody<WorkReportResponse>(
      `${WORK_REPORT_BASE_PATH}/${workReportId}`,
      payload,
    );
  },

  /**
   * สร้างรายการสิ่งที่ดำเนินการ
   * POST /api/work-report-items/
   */
  createWorkReportItem(payload: WorkReportItemCreate) {
    return api.post<WorkReportItemResponse>(
      `${WORK_REPORT_ITEM_BASE_PATH}/`,
      payload,
    );
  },

  getWorkReportItems(params?: WorkReportItemListParams) {
    return api.get<WorkReportItemResponse[]>(
      `${WORK_REPORT_ITEM_BASE_PATH}/`,
      params,
    );
  },

  getWorkReportItemById(workReportItemId: number) {
    return api.get<WorkReportItemResponse>(
      `${WORK_REPORT_ITEM_BASE_PATH}/${workReportItemId}`,
    );
  },

  updateWorkReportItem(
    workReportItemId: number,
    payload: WorkReportItemUpdate,
  ) {
    return api.patch<WorkReportItemResponse>(
      `${WORK_REPORT_ITEM_BASE_PATH}/${workReportItemId}`,
      payload,
    );
  },

  /**
   * โหลดรูปของรายการข้อ 2.x
   * GET /api/work-report-items/{work_report_item_id}/images
   */
  getWorkReportItemImages(workReportItemId: number) {
    return api.get<WorkReportItemImageResponse[]>(
      `${WORK_REPORT_ITEM_BASE_PATH}/${workReportItemId}/images`,
    );
  },

  /**
   * บันทึก/แก้ไขรูปของรายการข้อ 2.x
   * รองรับสูงสุด 5 รูป
   *
   * POST /api/work-report-items/{work_report_item_id}/images
   */
  saveWorkReportItemImages(
    workReportItemId: number,
    payload: SaveWorkReportItemImagesPayload,
  ) {
    return api.post<WorkReportItemImageResponse[]>(
      `${WORK_REPORT_ITEM_BASE_PATH}/${workReportItemId}/images`,
      {
        image_base64_values: payload.image_base64_values,
        image_ids: payload.image_ids,
        deleted_image_ids: payload.deleted_image_ids,
        updated_by: payload.updated_by,
      },
    );
  },

  /**
   * ลบรายการสิ่งที่ดำเนินการแบบ soft delete
   * DELETE /api/work-report-items/{work_report_item_id}
   */
  deleteWorkReportItem(
    workReportItemId: number,
    payload: WorkReportItemAction,
  ) {
    return api.deleteBody<WorkReportItemResponse>(
      `${WORK_REPORT_ITEM_BASE_PATH}/${workReportItemId}`,
      payload,
    );
  },

  deactivateWorkReportItem(
    workReportItemId: number,
    payload: WorkReportItemAction,
  ) {
    return api.patch<WorkReportItemResponse>(
      `${WORK_REPORT_ITEM_BASE_PATH}/${workReportItemId}/deactivate`,
      payload,
    );
  },

  /**
   * ============================================================
   * Work report detail
   * ข้อ 3 และข้อ 4
   * ============================================================
   */

  /**
   * สร้างรายละเอียดข้อ 3.x / 4.x
   * POST /api/work-report-details/
   */
  createWorkReportDetail(payload: WorkReportDetailCreate) {
    return api.post<WorkReportDetailResponse>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/`,
      payload,
    );
  },

  /**
   * โหลดรายละเอียดข้อ 3 / 4
   * GET /api/work-report-details/
   */
  getWorkReportDetails(params?: WorkReportDetailListParams) {
    return api.get<WorkReportDetailResponse[]>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/`,
      params,
    );
  },

  /**
   * โหลดรายละเอียดตาม ID
   * GET /api/work-report-details/{work_report_detail_id}
   */
  getWorkReportDetailById(workReportDetailId: number) {
    return api.get<WorkReportDetailResponse>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/${workReportDetailId}`,
    );
  },

  /**
   * แก้ไขรายละเอียดข้อ 3.x / 4.x
   * PATCH /api/work-report-details/{work_report_detail_id}
   */
  updateWorkReportDetail(
    workReportDetailId: number,
    payload: WorkReportDetailUpdate,
  ) {
    return api.patch<WorkReportDetailResponse>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/${workReportDetailId}`,
      payload,
    );
  },

  /**
   * ลบรายละเอียดแบบ soft delete
   * DELETE /api/work-report-details/{work_report_detail_id}
   */
  deleteWorkReportDetail(
    workReportDetailId: number,
    payload: WorkReportDetailAction,
  ) {
    return api.deleteBody<WorkReportDetailResponse>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/${workReportDetailId}`,
      payload,
    );
  },

  deactivateWorkReportDetail(
    workReportDetailId: number,
    payload: WorkReportDetailAction,
  ) {
    return api.patch<WorkReportDetailResponse>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/${workReportDetailId}/deactivate`,
      payload,
    );
  },

  activateWorkReportDetail(
    workReportDetailId: number,
    payload: WorkReportDetailAction,
  ) {
    return api.patch<WorkReportDetailResponse>(
      `${WORK_REPORT_DETAIL_BASE_PATH}/${workReportDetailId}/activate`,
      payload,
    );
  },
};
