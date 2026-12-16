import { useCallback, useEffect, useRef, useState } from "react";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Dashboard from "./pages/Dashboard";
import Checkpoint from "./pages/Attendance/Checkpoint";
import CheckInOut from "./pages/Attendance/CheckInOut";
import LocationSelect, {
  type AttendanceHistoryItem,
  type AttendanceLocationSelection,
} from "./pages/Attendance/LocationSelect";
import PatrolReportPage from "./pages/Attendance/PatrolReport";
import InspectionSummary from "./pages/Attendance/InspectionSummary";
import FaceVerify from "./pages/Attendance/FaceVerify";
import AttendanceFaceVerify from "./pages/Attendance/CheckInOut/AttendanceFaceVerify";
import WorkRecordReport from "./pages/Attendance/WorkRecordReport";
import RecorPlan from "./pages/Attendance/RecorPlan/RecorPlan";
import type {
  GuardDutyShift,
  OnPlanReportDraft,
  PersistedSiteDraft,
  PlanReportLoadResult,
  PreparePlannedReportParams,
  PlannedReportPrepared,
} from "./pages/Attendance/RecorPlan/RecorPlan";
import Shifts from "./pages/Shifts";
import FaceProfiles from "./pages/FaceProfiles";
import PatrolAreaInfoPage from "./pages/PatrolAreaInfo";
import PatrolAreaInfoModal, {
  type PatrolAreaInfoModalLocation,
  type PatrolAreaInfoDetailsUpdatePayload,
  type PatrolAreaInfoUpdateContext,
} from "./components/PatrolAreaInfoModal";
import OutOfAreaModal from "./components/OutOfAreaModal";
import LoadingModal from "./components/LoadingModal";
import { useStore, type AuthEmployee } from "./store/store";
import { timeRecordService } from "./services/timeRecord.service";
import { workReportService } from "./services/workReport.service";
import type { PlannedWorkReportDraftPatch } from "./services/workReport.service";
import {
  workReportPlannedLookupService,
  normalizePlannedPersonnelCodes,
  assertPlannedPersonnelCodes,
} from "./services/workReportPlannedLookup.service";
import { getAttendanceLocationSetting } from "./services/appSetting.service";
import { verifyCheckpointLocation } from "./services/checkpointLocationService";
import { getDailyCheckpointAssignments } from "./services/checkpointAssignmentService";
import type { PlannedReportHistoryItem } from "./types/workReportPlannedHistory";
import { faceVerifyService } from "./services/faceVerify.service";
import { api } from "./lib/api";
import type {
  AttendanceLocationOptionResponse,
  TimeRecordResponse,
} from "./types/timeRecord";
type Route =
  | "login"
  | "home"
  | "dashboard"
  | "checkpoint"
  | "locationSelect"
  | "workRecordReport"
  | "recorPlan"
  | "supplementalReport"
  | "checkInOut"
  | "patrolReport"
  | "inspectionSummary"
  | "patrolAreaInfo"
  | "faceVerify"
  | "attendanceFaceVerify"
  | "shifts"
  | "faceProfiles";
type PunchType = "in" | "out";
type CheckpointActionMode = "checkin" | "checkout";
type CheckpointAreaSelection = {
  divisionId: number;
  routeId: number;
};
type PassedLocation = {
  latitude: number;
  longitude: number;
  accuracy: number;
};
type SelectedAttendanceLocation = {
  locationId: number;
  contractCode: string | null;
  locationName: string;
  hasOpenRecord: boolean;
  openTimeRecordId: number | null;
};
type PatrolOutsideReportContext = {
  timeRecordId: number;
  workReportId: number;
  contractCode: string | null;
  locationName: string;
};
type SelectedCheckpoint = {
  assignmentId: number;
  unitName: string;
  /**
   * ข้อความแนวสายตรวจที่รับมาจากหน้า Checkpoint
   * ตัวอย่าง: ["ภาค 2", "เขต 2.1", "เส้นทางที่ 1"]
   *
   * ใช้แสดงบนหน้า CheckInOut โดยไม่ fix หัวข้อ
   */
  patrolAreaValues: string[];
  mode: CheckpointActionMode;
  passedLocation: PassedLocation | null;
  /**
   * ใช้เฉพาะกรณีมาจากหน้า Checkpoint / ตารางงานสายตรวจ
   * ใช้ส่งต่อเพื่อบันทึกลง time_record.shift_id
   */
  shiftId: number;
  workDate?: string | null;
};
type PlannedWorkReportHeader = Awaited<
  ReturnType<typeof workReportService.getPlannedWorkReportByTimeRecordId>
>;
type GoCheckInOutPayload = {
  assignmentId: number;
  unitName: string;
  /**
   * รับมาจากหน้า Checkpoint / ตารางงานสายตรวจ
   * เช่น ["ภาค 2", "เขต 2.1", "เส้นทางที่ 1"]
   */
  patrolAreaValues: string[];
  mode: CheckpointActionMode;
  passedLocation: PassedLocation | null;
  /**
   * รับมาจากหน้า Checkpoint / ตารางงานสายตรวจ
   */
  shiftId: number;
  workDate?: string | null;
};
type LocationCoords = {
  latitude: number;
  longitude: number;
  accuracy?: number;
  assignmentId?: number | null;
  unitName?: string | null;
};
type AttendanceTimeContext = {
  workDate: string;
};
type AttendanceHistoryListApiItem = {
  time_record_id: number;
  work_date?: string;
  shift_id?: number | null;
  location_id?: number | null;
  location_name?: string | null;
  checkin?: string | null;
  checkout?: string | null;
};
type SiteLocationMapResponse = {
  location_id: number;
  contract_code?: string | null;
  location_name?: string | null;
  location_detail?: string | null;
  supervisor?: string | null;
  telephone?: string | null;
  liability_amount?: string | null;
  is_active?: boolean;
  mark_flag?: boolean;
  latitude: number | string | null;
  longitude: number | string | null;
  radius_meter?: number | string | null;
  grace_meter?: number | string | null;
  updated_at?: string | null;
};
type AttendanceHistoryPatrolAreaRow = {
  location_id: number;
  department_id: number;
  division_id: number;
  routes_id: number;
};
type AttendanceHistoryDetailsUpdateResponse = {
  location_id: number;
  department_id: number;
  division_id: number;
  route_id: number;
  location_detail: string | null;
  supervisor: string | null;
  telephone: string | null;
  liability_amount: string | null;
  updated_at: string;
};
type PatrolAreaInfo = {
  fieldName: string;
  divisionName: string;
  routeName: string;
};
type InitialAppAuth = {
  employeeCode: string;
  displayName: string;
};
/**
 * false = ถ่ายรูป + เช็กพิกัด + บันทึกเวลา แต่ไม่เทียบใบหน้า
 * true  = เปิดใช้การเทียบใบหน้ากับข้อมูลพนักงานในอนาคต
 */
const ENABLE_FACE_VERIFY = false;
const AUTH_EMPLOYEE_KEY = "auth_employee";
const AUTH_TOKEN_KEY = "auth_token";
const ACCESS_TOKEN_KEY = "access_token";
const AUTH_EXPIRES_AT_KEY = "auth_expires_at";
const EMP_CODE_KEY = "emp_code";
const DISPLAY_NAME_KEY = "display_name";
const APP_ROUTE_KEY = "app_route";
// Report navigation belongs to the current tab, not to other open tabs.
const APP_WORK_REPORT_CONTEXT_KEY = "app_work_report_context";
type WorkReportRestoreContext = {
  employeeCode: string;
  timeRecordId: number;
  parent: "locationSelect" | "patrolReport";
  location: SelectedAttendanceLocation | null;
  patrol: PatrolOutsideReportContext | null;
};

function clearWorkReportRestoreContext() {
  try { sessionStorage.removeItem(APP_WORK_REPORT_CONTEXT_KEY); }
  catch (error) { console.error("clearWorkReportRestoreContext error:", error); }
}

function loadWorkReportRestoreContext(employeeCode: string): WorkReportRestoreContext | null {
  try {
    const raw = sessionStorage.getItem(APP_WORK_REPORT_CONTEXT_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as WorkReportRestoreContext;
    if (value.employeeCode !== employeeCode || !Number.isSafeInteger(value.timeRecordId) ||
        value.timeRecordId <= 0 ||
        (value.parent !== "locationSelect" && value.parent !== "patrolReport") ||
        (value.parent === "locationSelect" && (!value.location || value.patrol ||
          !Number.isSafeInteger(value.location.locationId) || value.location.locationId <= 0)) ||
        (value.parent === "patrolReport" && (!value.patrol ||
          value.patrol.timeRecordId !== value.timeRecordId ||
          !Number.isSafeInteger(value.patrol.workReportId) || value.patrol.workReportId <= 0))) {
      clearWorkReportRestoreContext();
      return null;
    }
    return value;
  } catch (error) {
    console.error("loadWorkReportRestoreContext error:", error);
    clearWorkReportRestoreContext();
    return null;
  }
}
const APP_CHECK_IN_OUT_MODE_KEY = "app_check_in_out_mode";
const APP_ATTENDANCE_LOCATIONS_KEY = "app_attendance_locations";
const APP_SELECTED_ATTENDANCE_LOCATION_KEY =
  "app_selected_attendance_location";
const APP_ATTENDANCE_HISTORY_DATE_KEY = "app_attendance_history_date";
const APP_ATTENDANCE_HISTORY_SYNC_KEY = "app_attendance_history_sync";
// 2 นาที ให้ตรงกับ auth.ts
const SESSION_TIMEOUT_MS = 2 * 60 * 60 * 1000;
const RESTORABLE_ROUTES: Route[] = [
  "home",
  "checkpoint",
  "locationSelect",
  "workRecordReport",
  "checkInOut",
  "patrolReport",
  "inspectionSummary",
  "patrolAreaInfo",
  "shifts",
  "faceProfiles",
];
function getEmployeeDisplayName(emp: AuthEmployee): string {
  return `${emp.first_name} ${emp.last_name}`.trim() || emp.employee_code;
}
function hasInitialAuthPayload(): boolean {
  return Boolean(
    localStorage.getItem(AUTH_EMPLOYEE_KEY) ||
    localStorage.getItem(AUTH_TOKEN_KEY) ||
    localStorage.getItem(ACCESS_TOKEN_KEY),
  );
}
function touchInitialAuthSession(): number {
  const expiresAt = Date.now() + SESSION_TIMEOUT_MS;
  localStorage.setItem(AUTH_EXPIRES_AT_KEY, String(expiresAt));
  return expiresAt;
}
function isInitialAuthExpired(): boolean {
  const rawExpiresAt = localStorage.getItem(AUTH_EXPIRES_AT_KEY);
  // รองรับ session เก่าที่ login ไว้ก่อนมี auth_expires_at
  // ถ้ามี auth_employee/auth_token อยู่ ให้ต่ออายุ session แทนการเด้งกลับหน้า login
  if (!rawExpiresAt) {
    if (hasInitialAuthPayload()) {
      touchInitialAuthSession();
      return false;
    }
    return true;
  }
  const expiresAt = Number(rawExpiresAt);
  if (!Number.isFinite(expiresAt)) {
    return true;
  }
  return Date.now() > expiresAt;
}
function clearInitialAuthSession() {
  clearWorkReportRestoreContext();
  localStorage.removeItem(AUTH_EMPLOYEE_KEY);
  localStorage.removeItem(AUTH_TOKEN_KEY);
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(AUTH_EXPIRES_AT_KEY);
  localStorage.removeItem(DISPLAY_NAME_KEY);
  localStorage.removeItem(APP_ROUTE_KEY);
  localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
  localStorage.removeItem(APP_ATTENDANCE_LOCATIONS_KEY);
  localStorage.removeItem(APP_SELECTED_ATTENDANCE_LOCATION_KEY);
  localStorage.removeItem(APP_ATTENDANCE_HISTORY_DATE_KEY);
  // ตั้งใจไม่ลบ emp_code เพื่อให้ช่องรหัสพนักงานยังจำค่าเดิมได้
  // ถ้าต้องการลบด้วย ให้เปิดบรรทัดนี้
  // localStorage.removeItem(EMP_CODE_KEY);
}
function loadInitialAppAuth(): InitialAppAuth | null {
  try {
    if (isInitialAuthExpired()) {
      clearInitialAuthSession();
      return null;
    }
    const rawEmployee = localStorage.getItem(AUTH_EMPLOYEE_KEY);
    if (rawEmployee) {
      const emp = JSON.parse(rawEmployee) as AuthEmployee;
      if (emp?.employee_code) {
        touchInitialAuthSession();
        return {
          employeeCode: emp.employee_code,
          displayName:
            localStorage.getItem(DISPLAY_NAME_KEY) ||
            getEmployeeDisplayName(emp),
        };
      }
    }
    const storedEmpCode = localStorage.getItem(EMP_CODE_KEY);
    const storedDisplayName = localStorage.getItem(DISPLAY_NAME_KEY);
    if (storedEmpCode && storedDisplayName) {
      touchInitialAuthSession();
      return {
        employeeCode: storedEmpCode,
        displayName: storedDisplayName,
      };
    }
    return null;
  } catch (error) {
    console.error("loadInitialAppAuth error:", error);
    clearInitialAuthSession();
    return null;
  }
}
function loadInitialCheckInOutMode(): "attendance" | "checkpoint" {
  return localStorage.getItem(APP_CHECK_IN_OUT_MODE_KEY) === "checkpoint"
    ? "checkpoint"
    : "attendance";
}
function loadInitialAttendanceLocations(): AttendanceLocationOptionResponse[] {
  try {
    const rawLocations = localStorage.getItem(APP_ATTENDANCE_LOCATIONS_KEY);
    if (!rawLocations) {
      return [];
    }
    const parsed = JSON.parse(rawLocations) as AttendanceLocationOptionResponse[];
    return Array.isArray(parsed) ? parsed : [];
  } catch (error) {
    console.error("loadInitialAttendanceLocations error:", error);
    localStorage.removeItem(APP_ATTENDANCE_LOCATIONS_KEY);
    return [];
  }
}
function loadInitialSelectedAttendanceLocation(): SelectedAttendanceLocation | null {
  try {
    const rawLocation = localStorage.getItem(
      APP_SELECTED_ATTENDANCE_LOCATION_KEY,
    );
    if (!rawLocation) {
      return null;
    }
    const parsed = JSON.parse(
      rawLocation,
    ) as Partial<SelectedAttendanceLocation>;
    if (
      typeof parsed.locationId !== "number" ||
      typeof parsed.locationName !== "string"
    ) {
      localStorage.removeItem(APP_SELECTED_ATTENDANCE_LOCATION_KEY);
      return null;
    }
    return {
      locationId: parsed.locationId,
      contractCode:
        typeof parsed.contractCode === "string" ? parsed.contractCode : null,
      locationName: parsed.locationName,
      hasOpenRecord: parsed.hasOpenRecord === true,
      openTimeRecordId:
        typeof parsed.openTimeRecordId === "number"
          ? parsed.openTimeRecordId
          : null,
    };
  } catch (error) {
    console.error("loadInitialSelectedAttendanceLocation error:", error);
    localStorage.removeItem(APP_SELECTED_ATTENDANCE_LOCATION_KEY);
    return null;
  }
}
function loadInitialAttendanceHistoryDate(): string {
  const storedDate = localStorage.getItem(APP_ATTENDANCE_HISTORY_DATE_KEY);
  if (storedDate && /^\d{4}-\d{2}-\d{2}$/.test(storedDate)) {
    return storedDate;
  }
  return getAttendanceWorkDate();
}
function loadInitialRoute(): Route {
  const rawRoute = localStorage.getItem(APP_ROUTE_KEY);
  /**
   * หน้า checkInOut มี 2 โหมด:
   * - attendance  = เมนูลงเวลาเข้า-ออกงานปกติ สามารถ restore กลับหน้าเดิมได้
   * - checkpoint  = มาจากตารางงานสายตรวจ มี state ชั่วคราว เช่น assignmentId/shiftId/passedLocation
   *                 หลัง refresh state เหล่านี้จะหาย จึงให้กลับหน้า checkpoint แทน
   */
  if (rawRoute === "checkInOut") {
    return loadInitialCheckInOutMode() === "checkpoint"
      ? "checkpoint"
      : "checkInOut";
  }
  // A report requires a valid tab-specific context; never restore a bare route.
  if (rawRoute === "workRecordReport") return "locationSelect";
  if (rawRoute && RESTORABLE_ROUTES.includes(rawRoute as Route)) {
    return rawRoute as Route;
  }
  return "home";
}
function saveCurrentRoute(route: Route) {
  if (route === "login") {
    localStorage.removeItem(APP_ROUTE_KEY);
    localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
    return;
  }
  if (RESTORABLE_ROUTES.includes(route)) {
    localStorage.setItem(APP_ROUTE_KEY, route);
  }
  if (route !== "checkInOut") {
    localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
  }
}
function formatCheckTime(date = new Date()) {
  const pad = (n: number) => String(n).padStart(2, "0");
  const yyyy = date.getFullYear();
  const mm = pad(date.getMonth() + 1);
  const dd = pad(date.getDate());
  const hh = pad(date.getHours());
  const mi = pad(date.getMinutes());
  const ss = pad(date.getSeconds());
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss}`;
}
function formatWorkDate(date = new Date()) {
  const pad = (n: number) => String(n).padStart(2, "0");
  const yyyy = date.getFullYear();
  const mm = pad(date.getMonth() + 1);
  const dd = pad(date.getDate());
  return `${yyyy}-${mm}-${dd}`;
}
/**
 * วันปฏิบัติงานของ Attendance ปกติ
 *
 * ตามช่วงกะปัจจุบัน:
 * - 08:01 เป็นต้นไป = วันที่ปฏิทินปัจจุบัน
 * - 00:00 - 08:00 = ยังถือเป็นวันปฏิบัติงานของวันก่อนหน้า
 *
 * ตัวอย่าง:
 * 3 ต.ค. 21:30 เข้า -> work_date = 2026-10-03
 * 4 ต.ค. 00:56 ออก -> ยังใช้ work_date = 2026-10-03
 *
 * หมายเหตุ:
 * ใช้เฉพาะ Attendance ปกติ
 * Checkpoint ยังคงใช้ work_date จาก Assignment/Flow เดิม
 */
function getAttendanceWorkDate(date = new Date()) {
  const operationalDate = new Date(date);
  const currentMinutes =
    operationalDate.getHours() * 60 + operationalDate.getMinutes();
  const nightShiftEndMinutes = 8 * 60;
  if (currentMinutes <= nightShiftEndMinutes) {
    operationalDate.setDate(operationalDate.getDate() - 1);
  }
  return formatWorkDate(operationalDate);
}
function getCurrentLocation(): Promise<PassedLocation> {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error("อุปกรณ์นี้ไม่รองรับการอ่านตำแหน่ง GPS"));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        resolve({
          latitude: position.coords.latitude,
          longitude: position.coords.longitude,
          accuracy: position.coords.accuracy,
        });
      },
      (error) => {
        if (error.code === error.PERMISSION_DENIED) {
          reject(
            new Error(
              "ไม่ได้รับอนุญาตให้เข้าถึงตำแหน่ง กรุณาเปิดสิทธิ์ GPS แล้วลองใหม่",
            ),
          );
          return;
        }
        if (error.code === error.TIMEOUT) {
          reject(new Error("ใช้เวลาค้นหาตำแหน่งนานเกินไป กรุณาลองใหม่"));
          return;
        }
        reject(new Error("ไม่สามารถอ่านตำแหน่ง GPS ปัจจุบันได้"));
      },
      {
        enableHighAccuracy: true,
        timeout: 20_000,
        maximumAge: 0,
      },
    );
  });
}
/**
 * Mirrors the Checkpoint screen's GPS acquisition policy without changing it:
 * - watchPosition, high accuracy, maximumAge: 0
 * - return once the desired accuracy is reached
 * - otherwise return the best fix at the watch-window/hard timeout
 */
function getBestPositionForPlannedCheckout(opts: {
  desiredAccuracyM: number;
  watchWindowMs: number;
  hardTimeoutMs: number;
}): Promise<GeolocationPosition> {
  const { desiredAccuracyM, watchWindowMs, hardTimeoutMs } = opts;
  return new Promise<GeolocationPosition>(async (resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error("อุปกรณ์นี้ไม่รองรับ GPS"));
      return;
    }

    try {
      const permission = await navigator.permissions?.query?.({ name: "geolocation" });
      if (permission?.state === "denied") {
        reject(new Error("ไม่ได้รับอนุญาตให้เข้าถึงพิกัด GPS"));
        return;
      }
    } catch (error) {
      // Same behavior as Checkpoint: a permissions-query failure is not a
      // location failure; watchPosition will report the real GPS outcome.
      console.error("[PlannedCheckout] GPS permission query error", error);
    }

    let best: GeolocationPosition | null = null;
    let done = false;
    let watchId: number | null = null;
    let windowTimer: ReturnType<typeof setTimeout> | null = null;
    let hardTimer: ReturnType<typeof setTimeout> | null = null;

    const finish = (ok: boolean, value: GeolocationPosition | unknown) => {
      if (done) return;
      done = true;
      if (watchId !== null) navigator.geolocation.clearWatch(watchId);
      if (windowTimer !== null) clearTimeout(windowTimer);
      if (hardTimer !== null) clearTimeout(hardTimer);
      if (ok) resolve(value as GeolocationPosition);
      else reject(value);
    };

    hardTimer = setTimeout(() => {
      if (best) finish(true, best);
      else finish(false, new Error("หมดเวลารอพิกัด GPS กรุณาลองใหม่"));
    }, hardTimeoutMs);

    windowTimer = setTimeout(() => {
      if (best) finish(true, best);
    }, watchWindowMs);

    const onPosition = (position: GeolocationPosition) => {
      const accuracy = Number.isFinite(position.coords.accuracy)
        ? position.coords.accuracy
        : Number.POSITIVE_INFINITY;
      const bestAccuracy = best && Number.isFinite(best.coords.accuracy)
        ? best.coords.accuracy
        : Number.POSITIVE_INFINITY;
      if (!best || accuracy < bestAccuracy) best = position;
      if (accuracy <= desiredAccuracyM) finish(true, position);
    };

    const onError = (error: GeolocationPositionError) => {
      if (best) finish(true, best);
      else finish(false, error);
    };

    try {
      watchId = navigator.geolocation.watchPosition(onPosition, onError, {
        enableHighAccuracy: true,
        maximumAge: 0,
        timeout: hardTimeoutMs,
      });
    } catch (error) {
      finish(false, error);
    }
  });
}

/**
 * Check the selected assignment's actual SiteLocation using the SAME
 * backend verification endpoint and radius/grace policy as Checkpoint.
 * No report data or time_record is changed unless this verification passes.
 */
class PlannedCheckoutOutOfAreaError extends Error {}

async function verifyPlannedCheckoutLocation(
  assignmentId: number,
  unitName: string,
): Promise<PassedLocation> {
  if (!Number.isSafeInteger(assignmentId) || assignmentId <= 0 || !unitName.trim()) {
    throw new Error("ไม่พบหน่วยงานที่เลือกจากตารางงานสายตรวจสำหรับออกงาน");
  }

  const setting = await getAttendanceLocationSetting();
  const geo = setting?.geo;
  if (
    !geo ||
    !Number.isFinite(geo.desiredAccuracyM) || geo.desiredAccuracyM <= 0 ||
    !Number.isFinite(geo.watchWindowMs) || geo.watchWindowMs <= 0 ||
    !Number.isFinite(geo.hardTimeoutMs) || geo.hardTimeoutMs <= 0 ||
    !Number.isFinite(geo.maxAccuracyM) || geo.maxAccuracyM <= 0
  ) {
    throw new Error("ยังไม่พบค่าตั้งค่าการตรวจสอบพิกัด GPS กรุณาลองใหม่อีกครั้ง");
  }

  // Do not reuse selectedCheckpoint.passedLocation from Check-in.
  const position = await getBestPositionForPlannedCheckout({
    desiredAccuracyM: geo.desiredAccuracyM,
    watchWindowMs: geo.watchWindowMs,
    hardTimeoutMs: geo.hardTimeoutMs,
  });
  const latitude = position.coords.latitude;
  const longitude = position.coords.longitude;
  const accuracy = position.coords.accuracy;
  if (
    !Number.isFinite(latitude) || latitude < -90 || latitude > 90 ||
    !Number.isFinite(longitude) || longitude < -180 || longitude > 180 ||
    !Number.isFinite(accuracy) || accuracy < 0
  ) {
    throw new Error("พิกัด GPS ไม่ถูกต้อง กรุณาตรวจสอบตำแหน่งใหม่");
  }
  if (accuracy > geo.maxAccuracyM) {
    throw new Error(
      `สัญญาณ GPS ยังไม่ดี ค่าความคลาดเคลื่อนประมาณ ${Math.round(accuracy)} เมตร ` +
      "กรุณาไปที่โล่งหรือเปิด Wi-Fi แล้วตรวจสอบตำแหน่งอีกครั้ง",
    );
  }

  const roundedAccuracy = Math.round(accuracy);
  const result = await verifyCheckpointLocation({
    assignment_id: assignmentId,
    unit_name: unitName,
    latitude,
    longitude,
    accuracy: roundedAccuracy,
  });
  if (!result || typeof result.allowed !== "boolean") {
    throw new Error("Backend ส่งผลการตรวจสอบพื้นที่ไม่ถูกต้อง กรุณาลองใหม่อีกครั้ง");
  }
  if (!result.allowed) {
    const distance = Number.isFinite(result.distance_meter)
      ? ` ระยะห่างประมาณ ${Math.round(result.distance_meter as number)} เมตรจากจุดตรวจที่เลือก`
      : "";
    const message = result.message || "คุณอยู่นอกพื้นที่ที่กำหนด";
    throw new PlannedCheckoutOutOfAreaError(distance && !message.includes("ระยะห่าง") ? message + distance : message);
  }

  return { latitude, longitude, accuracy: roundedAccuracy };
}

/** IndexedDB เฉพาะแบบร่างรายป้อม ไม่ใช่ข้อมูลรายงานหลักใน Server. */
const PLANNED_STAGE_DB = "gutsess-planned-site-stage";
const PLANNED_STAGE_STORE = "site-stages";

type LocalPlannedStage = PersistedSiteDraft & { key: string };

function plannedStageKey(
  timeRecordId: number,
  employeeCode: string,
  shift: GuardDutyShift,
  mode: "planned" | "supplemental" = "planned",
): string {
  const employee = employeeCode.trim();
  if (!Number.isSafeInteger(timeRecordId) || timeRecordId <= 0 || !employee ||
      (shift !== "day" && shift !== "night")) {
    throw new Error("ข้อมูลพนักงาน รายการเข้าตรวจ หรือผลัดสำหรับแบบร่างไม่ถูกต้อง");
  }
  return `${mode}:${timeRecordId}:${employee}:${shift}`;
}

function openPlannedStageDb(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(new Error("เบราว์เซอร์นี้ไม่รองรับ IndexedDB กรุณาใช้เบราว์เซอร์ที่รองรับ"));
  }
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(PLANNED_STAGE_DB, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(PLANNED_STAGE_STORE)) {
        db.createObjectStore(PLANNED_STAGE_STORE, { keyPath: "key" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("เปิดที่เก็บแบบร่างในเครื่องไม่สำเร็จ"));
    request.onblocked = () => reject(new Error("IndexedDB ถูกใช้งานอยู่ กรุณาปิดแท็บเดิมแล้วลองอีกครั้ง"));
  });
}

async function readPlannedStage(key: string): Promise<PersistedSiteDraft | null> {
  const db = await openPlannedStageDb();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(PLANNED_STAGE_STORE, "readonly");
      const request = tx.objectStore(PLANNED_STAGE_STORE).get(key);
      let record: LocalPlannedStage | undefined;
      request.onsuccess = () => { record = request.result as LocalPlannedStage | undefined; };
      tx.oncomplete = () => resolve(record
        ? { draft: record.draft, stagedSiteIds: record.stagedSiteIds, revision: record.revision }
        : null);
      tx.onerror = () => reject(tx.error ?? new Error("อ่านแบบร่างในเครื่องไม่สำเร็จ"));
      tx.onabort = () => reject(tx.error ?? new Error("อ่านแบบร่างในเครื่องถูกยกเลิก"));
    });
  } finally {
    db.close();
  }
}

/** เปลี่ยนเฉพาะจุดที่กดบันทึก; ไม่คัดลอกรูปใหม่ของจุดอื่นที่ยังไม่กดบันทึก. */
function mergeSiteIntoLocalStage(
  existing: OnPlanReportDraft | null,
  incoming: OnPlanReportDraft,
  siteId: string,
): OnPlanReportDraft {
  const selected = incoming.sections["2"].find((site) => site.id === siteId);
  if (!selected) throw new Error("ไม่พบจุดรักษาการณ์ที่กำลังบันทึกแบบร่าง");
  // ครั้งแรกใช้โครงสร้างหัวข้อ 1-2 เป็นฐาน แต่ไม่เก็บภาพใหม่ของป้อมอื่น.
  if (!existing) {
    const omitOtherNewPhoto = (value?: string | null): string | null =>
      value?.startsWith("data:image/") ? null : (value ?? null);
    return {
      ...incoming,
      sections: {
        ...incoming.sections,
        "2": incoming.sections["2"].map((row) => row.id === siteId
          ? row : { ...row, imageDataUrl: omitOtherNewPhoto(row.imageDataUrl) }),
      },
      siteDetails: Object.fromEntries(Object.entries(incoming.siteDetails).map(([id, details]) => [
        id,
        id === siteId ? details : {
          ...details,
          appearance: details.appearance.map((row) => ({
            ...row, imageDataUrl: omitOtherNewPhoto(row.imageDataUrl),
          })),
          staffing: details.staffing.map((row) => ({
            ...row, imageDataUrl: omitOtherNewPhoto(row.imageDataUrl),
          })),
        },
      ])),
    };
  }
  if (existing.guardDutyShift !== incoming.guardDutyShift) {
    throw new Error("ผลัดของแบบร่างในเครื่องไม่ตรงกับรายงานที่กำลังบันทึก");
  }
  const sites = [...existing.sections["2"]];
  const oldIndex = sites.findIndex((row) => row.id === siteId);
  if (oldIndex >= 0) {
    sites[oldIndex] = selected;
  } else {
    const position = incoming.sections["2"].findIndex((row) => row.id === siteId);
    const before = new Set(incoming.sections["2"].slice(0, position).map((row) => row.id));
    sites.splice(sites.filter((row) => before.has(row.id)).length, 0, selected);
  }
  const siteDetails = { ...existing.siteDetails };
  if (incoming.siteDetails[siteId]) siteDetails[siteId] = incoming.siteDetails[siteId];
  else delete siteDetails[siteId];
  const siteAccessPermissions = { ...(existing.siteAccessPermissions ?? {}) };
  const permission = incoming.siteAccessPermissions?.[siteId];
  if (permission) siteAccessPermissions[siteId] = permission;
  else delete siteAccessPermissions[siteId];
  return {
    ...existing,
    sections: { ...existing.sections, "2": sites },
    siteDetails,
    siteAccessPermissions,
  };
}

/** Atomic read-modify-write protects stages from other open tabs overwriting them. */
async function writePlannedStage(
  key: string,
  draft: OnPlanReportDraft,
  siteId: string,
  expectedRevision: number,
): Promise<PersistedSiteDraft> {
  const db = await openPlannedStageDb();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(PLANNED_STAGE_STORE, "readwrite");
      const store = tx.objectStore(PLANNED_STAGE_STORE);
      const request = store.get(key);
      let next: LocalPlannedStage | null = null;
      let specificError: Error | null = null;
      request.onsuccess = () => {
        const current = request.result as LocalPlannedStage | undefined;
        if ((current?.revision ?? 0) !== expectedRevision) {
          specificError = new Error("แบบร่างถูกแก้ไขจากอีกแท็บ กรุณาเปิดรายงานใหม่ก่อนบันทึก");
          tx.abort();
          return;
        }
        try {
          next = {
            key,
            revision: expectedRevision + 1,
            stagedSiteIds: Array.from(new Set([...(current?.stagedSiteIds ?? []), siteId])),
            draft: mergeSiteIntoLocalStage(
              current ? normalizePlannedPersonnelCodes(current.draft) : null,
              draft,
              siteId,
            ),
          };
          store.put(next);
        } catch (error) {
          specificError = error instanceof Error ? error : new Error("เตรียมแบบร่างไม่สำเร็จ");
          tx.abort();
        }
      };
      tx.oncomplete = () => next
        ? resolve({ draft: next.draft, stagedSiteIds: next.stagedSiteIds, revision: next.revision })
        : reject(new Error("ไม่พบแบบร่างที่บันทึก"));
      tx.onerror = () => reject(specificError ?? tx.error ?? new Error("บันทึกแบบร่างในเครื่องไม่สำเร็จ"));
      tx.onabort = () => reject(specificError ?? tx.error ?? new Error("ไม่สามารถบันทึกแบบร่างใน IndexedDB ได้ อาจมีพื้นที่ไม่เพียงพอ"));
    });
  } finally {
    db.close();
  }
}

async function clearPlannedStage(key: string): Promise<void> {
  const db = await openPlannedStageDb();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(PLANNED_STAGE_STORE, "readwrite");
      tx.objectStore(PLANNED_STAGE_STORE).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error ?? new Error("ล้างแบบร่างในเครื่องไม่สำเร็จ"));
      tx.onabort = () => reject(tx.error ?? new Error("ล้างแบบร่างในเครื่องถูกยกเลิก"));
    });
  } finally {
    db.close();
  }
}

export default function App() {
  const authEmployee = useStore((s) => s.authEmployee);
  const initialAppAuth =
    authEmployee !== null
      ? {
        employeeCode: authEmployee.employee_code,
        displayName: getEmployeeDisplayName(authEmployee),
      }
      : loadInitialAppAuth();
  const [initialWorkReportRestore] = useState(() =>
    initialAppAuth ? loadWorkReportRestoreContext(initialAppAuth.employeeCode) : null,
  );
  const [isRestoringWorkReport, setIsRestoringWorkReport] = useState(
    initialWorkReportRestore !== null,
  );
  const [stack, setStack] = useState<Route[]>(() =>
    initialAppAuth
      ? initialWorkReportRestore
        ? ["home", initialWorkReportRestore.parent, "workRecordReport"]
        : [loadInitialRoute()]
      : ["login"],
  );
  const route = stack[stack.length - 1];
  // Keep PatrolReport mounted only within its own planned-edit flow.
  const patrolReportIndex = stack.lastIndexOf("patrolReport");
  const isPatrolPlannedFlow = patrolReportIndex >= 0 &&
    stack[patrolReportIndex + 1] === "recorPlan" &&
    (route === "recorPlan" || route === "faceVerify");
  const [patrolReportRefreshVersion, setPatrolReportRefreshVersion] = useState(0);
  const markPatrolReportChanged = () => setPatrolReportRefreshVersion((version) => version + 1);
  const currentRouteRef = useRef(route);
  currentRouteRef.current = route;
  useEffect(() => {
    saveCurrentRoute(route);
  }, [route]);
  const [empCode, setEmpCode] = useState(
    () => initialAppAuth?.employeeCode ?? "",
  );
  const [displayName, setDisplayName] = useState(
    () => initialAppAuth?.displayName ?? "",
  );
  /**
   * Home.tsx จะดึงข้อมูล ภาค / เขต / เส้นทาง จาก API
   * แล้วส่งค่ากลับมาผ่าน onPatrolAreaLoaded
   *
   * App.tsx เก็บค่าไว้ เพื่อส่งต่อไปหน้า Checkpoint
   * หลังผู้ใช้กดเมนู "ตารางงานสายตรวจ"
   */
  const [patrolArea, setPatrolArea] = useState<PatrolAreaInfo>({
    fieldName: "",
    divisionName: "",
    routeName: "",
  });
  const handlePatrolAreaLoaded = useCallback(
    (nextPatrolArea: PatrolAreaInfo) => {
      setPatrolArea((currentPatrolArea) => {
        const isSameValue =
          currentPatrolArea.fieldName === nextPatrolArea.fieldName &&
          currentPatrolArea.divisionName === nextPatrolArea.divisionName &&
          currentPatrolArea.routeName === nextPatrolArea.routeName;
        return isSameValue ? currentPatrolArea : nextPatrolArea;
      });
    },
    [],
  );
  const [lastInAt, setLastInAt] = useState<string | null>(null);
  const [lastOutAt, setLastOutAt] = useState<string | null>(null);
  const [punchType, setPunchType] = useState<PunchType>("in");
  const [attendanceTimeContext, setAttendanceTimeContext] =
    useState<AttendanceTimeContext | null>(null);
  const [attendanceLocations, setAttendanceLocations] = useState<
    AttendanceLocationOptionResponse[]
  >(() => loadInitialAttendanceLocations());
  const [selectedAttendanceLocation, setSelectedAttendanceLocation] =
    useState<SelectedAttendanceLocation | null>(() =>
      loadInitialSelectedAttendanceLocation(),
    );
  const [busyAttendanceLocationId, setBusyAttendanceLocationId] = useState<
    number | null
  >(null);
  const [attendanceHistoryDate, setAttendanceHistoryDate] = useState(() =>
    loadInitialAttendanceHistoryDate(),
  );
  const [attendanceHistoryItems, setAttendanceHistoryItems] = useState<
    AttendanceHistoryItem[]
  >([]);
  const [selectedWorkRecordTimeRecordId, setSelectedWorkRecordTimeRecordId] =
    useState<number | null>(null);
  const [patrolOutsideReport, setPatrolOutsideReport] =
    useState<PatrolOutsideReportContext | null>(null);
  // Restore only after read-only Backend checks; do not mount the report early.
  useEffect(() => {
    if (!isRestoringWorkReport || !initialWorkReportRestore || route !== "workRecordReport") return;
    const context = initialWorkReportRestore;
    let active = true;
    async function restore() {
      try {
        if (!empCode || empCode !== context.employeeCode) throw new Error("เซสชันผู้ใช้งานเปลี่ยนไป");
        const record = await timeRecordService.getTimeRecordById(context.timeRecordId);
        if (record.time_record_id !== context.timeRecordId || record.employee_code !== empCode ||
            !record.checkin || ("shift_id" in record && record.shift_id != null)) {
          throw new Error("รายการลงเวลาไม่ตรงกับรายงานเดิม");
        }
        const report = await workReportService.getSupplementalReportByTimeRecordId(context.timeRecordId, empCode);
        if (report.time_record_id !== context.timeRecordId || report.report_type !== "unplanned" ||
            report.report_status !== "active" || !report.is_active || report.mark_flag ||
            !report.document_no?.trim() || !Number.isSafeInteger(report.work_report_id) || report.work_report_id <= 0 ||
            (context.patrol && report.work_report_id !== context.patrol.workReportId)) {
          throw new Error("รายงานเดิมไม่พร้อมแก้ไข");
        }
        const locationId = record.checkin_location_id ?? record.checkout_location_id;
        if (!locationId || (context.parent === "locationSelect" && locationId !== context.location?.locationId)) {
          throw new Error("หน่วยงานไม่ตรงกับรายการลงเวลาเดิม");
        }
        const location = await api.get<SiteLocationMapResponse>(`/site-locations/${locationId}`);
        if (location.location_id !== locationId || !location.location_name?.trim()) {
          throw new Error("ไม่พบข้อมูลหน่วยงานเดิม");
        }
        if (!active || currentRouteRef.current !== "workRecordReport") return;
        if (context.parent === "patrolReport") {
          setPatrolOutsideReport({
            timeRecordId: context.timeRecordId,
            workReportId: report.work_report_id,
            contractCode: location.contract_code ?? null,
            locationName: location.location_name.trim(),
          });
        } else {
          setSelectedAttendanceLocation({
            locationId,
            contractCode: location.contract_code ?? null,
            locationName: location.location_name.trim(),
            hasOpenRecord: !record.checkout,
            openTimeRecordId: record.checkout ? null : context.timeRecordId,
          });
          setPatrolOutsideReport(null);
        }
        setSelectedWorkRecordTimeRecordId(context.timeRecordId);
        setIsRestoringWorkReport(false);
      } catch (error) {
        if (!active || currentRouteRef.current !== "workRecordReport") return;
        console.error("restoreWorkRecordReport error:", error);
        clearWorkReportRestoreContext();
        setSelectedWorkRecordTimeRecordId(null);
        setPatrolOutsideReport(null);
        setStack(["home", context.parent]);
        setIsRestoringWorkReport(false);
        alert("ไม่สามารถเปิดรายงานเดิมหลังรีเฟรชได้ กรุณาเลือกรายงานใหม่");
      }
    }
    void restore();
    return () => { active = false; };
  }, [isRestoringWorkReport, initialWorkReportRestore, route, empCode]);

  useEffect(() => {
    if (isRestoringWorkReport) return;
    if ((route !== "workRecordReport" && route !== "supplementalReport") ||
        selectedWorkRecordTimeRecordId === null || !empCode) {
      clearWorkReportRestoreContext();
      return;
    }
    if (!patrolOutsideReport && !selectedAttendanceLocation) {
      clearWorkReportRestoreContext();
      return;
    }
    const context: WorkReportRestoreContext = {
      employeeCode: empCode,
      timeRecordId: selectedWorkRecordTimeRecordId,
      parent: patrolOutsideReport ? "patrolReport" : "locationSelect",
      location: patrolOutsideReport ? null : selectedAttendanceLocation,
      patrol: patrolOutsideReport,
    };
    try { sessionStorage.setItem(APP_WORK_REPORT_CONTEXT_KEY, JSON.stringify(context)); }
    catch (error) { console.error("saveWorkReportRestoreContext error:", error); }
  }, [route, empCode, selectedWorkRecordTimeRecordId, selectedAttendanceLocation,
      patrolOutsideReport, isRestoringWorkReport]);
  const openingOutsideReportRef = useRef(false);
  const [historyMapOpen, setHistoryMapOpen] = useState(false);
  const [historyMapLoading, setHistoryMapLoading] = useState(false);
  const [historyMapError, setHistoryMapError] = useState<string | null>(null);
  const [historyMapLocation, setHistoryMapLocation] =
    useState<PatrolAreaInfoModalLocation | null>(null);
  const historyMapRequestRef = useRef(0);
  useEffect(() => {
    // Never retain a history-map edit across navigation or a login change.
    historyMapRequestRef.current += 1;
    setHistoryMapOpen(false);
    setHistoryMapLoading(false);
    setHistoryMapError(null);
    setHistoryMapLocation(null);
  }, [route, empCode]);
  const [outOfAreaModalOpen, setOutOfAreaModalOpen] = useState(false);
  const [isCheckingAttendanceLocation, setIsCheckingAttendanceLocation] = useState(false);
  const [isCheckingPlannedCheckoutLocation, setIsCheckingPlannedCheckoutLocation] = useState(false);
  useEffect(() => {
    if (attendanceLocations.length > 0) {
      localStorage.setItem(
        APP_ATTENDANCE_LOCATIONS_KEY,
        JSON.stringify(attendanceLocations),
      );
      return;
    }
    localStorage.removeItem(APP_ATTENDANCE_LOCATIONS_KEY);
  }, [attendanceLocations]);
  useEffect(() => {
    if (selectedAttendanceLocation) {
      localStorage.setItem(
        APP_SELECTED_ATTENDANCE_LOCATION_KEY,
        JSON.stringify(selectedAttendanceLocation),
      );
      return;
    }
    localStorage.removeItem(APP_SELECTED_ATTENDANCE_LOCATION_KEY);
  }, [selectedAttendanceLocation]);
  useEffect(() => {
    localStorage.setItem(APP_ATTENDANCE_HISTORY_DATE_KEY, attendanceHistoryDate);
  }, [attendanceHistoryDate]);
  const loadAttendanceHistory = useCallback(
    async (workDate: string) => {
      if (!empCode || !workDate) {
        setAttendanceHistoryItems([]);
        return;
      }
      try {
        const response = await timeRecordService.getTimeRecordListItems({
          employee_code: empCode,
          work_date: workDate,
          skip: 0,
          limit: 200,
        });
        const rows = response as unknown as AttendanceHistoryListApiItem[];
        const attendanceRows = rows.filter((item) => {
          // ประวัติหน้านี้ใช้เฉพาะ Attendance ปกติ
          // checkpoint จะมี shift_id ส่วน attendance ปกติเป็น null
          return (
            item.shift_id == null &&
            Boolean(item.checkin) &&
            typeof item.time_record_id === "number"
          );
        });
        const historyItems = await Promise.all(
          attendanceRows.map<Promise<AttendanceHistoryItem>>(async (item) => {
            const matchedLocation =
              typeof item.location_id === "number"
                ? attendanceLocations.find(
                  (location) => location.location_id === item.location_id,
                )
                : undefined;
            let documentNo: string | null = null;
            let reportStatus: "active" | "cancelled" | null = null;
            try {
              const reports = await workReportService.getWorkReports({
                time_record_id: item.time_record_id,
                include_deleted: false,
                skip: 0,
                limit: 1,
              });
              const report = reports[0];
              documentNo = report?.document_no ?? null;
              reportStatus = report?.report_status ?? null;
            } catch (workReportError) {
              console.error(
                "loadAttendanceHistory work_report error:",
                workReportError,
              );
            }
            return {
              timeRecordId: item.time_record_id,
              documentNo,
              contractCode: matchedLocation?.contract_code ?? null,
              locationName:
                item.location_name?.trim() ||
                matchedLocation?.location_name ||
                (typeof item.location_id === "number"
                  ? `หน่วยงาน ${item.location_id}`
                  : "-"),
              checkin: item.checkin ?? null,
              checkout: item.checkout ?? null,
              status:
                reportStatus === "cancelled"
                  ? "cancelled"
                  : item.checkout
                    ? "completed"
                    : "in_progress",
            };
          }),
        );
        setAttendanceHistoryItems(historyItems);
      } catch (error) {
        console.error("loadAttendanceHistory error:", error);
        setAttendanceHistoryItems([]);
      }
    },
    [attendanceLocations, empCode],
  );
  useEffect(() => {
    if (route !== "locationSelect") return;
    void loadAttendanceHistory(attendanceHistoryDate);
  }, [route, attendanceHistoryDate, loadAttendanceHistory]);

  useEffect(() => {
    function handleAttendanceHistoryStorage(event: StorageEvent) {
      if (event.key !== APP_ATTENDANCE_HISTORY_SYNC_KEY) {
        return;
      }
      if (route !== "locationSelect") {
        return;
      }
      void loadAttendanceHistory(attendanceHistoryDate);
    }

    window.addEventListener("storage", handleAttendanceHistoryStorage);

    return () => {
      window.removeEventListener("storage", handleAttendanceHistoryStorage);
    };
  }, [route, attendanceHistoryDate, loadAttendanceHistory]);
  const [, setOpenTimeRecord] = useState<TimeRecordResponse | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  /**
   * กันยิง create/update time_record ซ้ำ
   * ใช้ ref เพราะเปลี่ยนค่าได้ทันที ไม่ต้องรอ React setState
   */
  const submittingRef = useRef(false);
  const attendanceLocationSearchRef = useRef(false);
  const [selectedCheckpoint, setSelectedCheckpoint] =
    useState<SelectedCheckpoint | null>(null);
  // ผูกเส้นทางไป RecorPlan เฉพาะ Check-in ของสายตรวจที่บันทึกสำเร็จแล้ว
  const [checkpointCheckedInRecordId, setCheckpointCheckedInRecordId] =
    useState<number | null>(null);
  // เปิดรายงานตามแผนจากตารางประวัติ โดยไม่สร้าง Check-in หรือ Assignment ปลอม
  const [selectedPlannedHistoryItem, setSelectedPlannedHistoryItem] =
    useState<PlannedReportHistoryItem | null>(null);
  /**
   * จำเขต / เส้นทางที่ผู้ใช้เลือกในหน้า Checkpoint
   * หลัง Check-in / Check-out แล้วกลับมา ให้ยังคงพื้นที่เดิม
   * หากต้องการกลับพื้นที่ประจำ ผู้ใช้เลือกจาก Dropdown ตามเดิม
   */
  const [checkpointAreaSelection, setCheckpointAreaSelection] =
    useState<CheckpointAreaSelection | null>(null);
  const reset = (r: Route) => setStack([r]);
  const push = (r: Route) =>
    setStack((s) => (s[s.length - 1] === r ? s : [...s, r]));
  const back = () =>
    setStack((s) => {
      /**
       * กรณีเข้าหน้าเดิมจากการ Refresh เช่น patrolReport
       * stack จะเหลือแค่ ["patrolReport"] ทำให้ย้อนกลับแบบ slice ไม่ได้
       * ดังนั้นให้ย้อนกลับไปหน้า Home แทน
       */
      if (s.length <= 1) {
        return s[0] === "home" || s[0] === "login" ? s : ["home"];
      }
      return s.slice(0, -1);
    });
  function clearCheckInOutTimeState() {
    setOpenTimeRecord(null);
    setLastInAt(null);
    setLastOutAt(null);
  }
  function clearAttendanceLocationState() {
    clearWorkReportRestoreContext();
    setIsRestoringWorkReport(false);
    localStorage.removeItem(APP_ATTENDANCE_LOCATIONS_KEY);
    localStorage.removeItem(APP_SELECTED_ATTENDANCE_LOCATION_KEY);
    localStorage.removeItem(APP_ATTENDANCE_HISTORY_DATE_KEY);
    setAttendanceLocations([]);
    setSelectedAttendanceLocation(null);
    setBusyAttendanceLocationId(null);
    setAttendanceHistoryItems([]);
    setSelectedWorkRecordTimeRecordId(null);
    setPatrolOutsideReport(null);
  }
  function updateAttendanceLocationOpenRecord(
    locationId: number,
    openTimeRecordId: number | null,
  ) {
    const hasOpenRecord = openTimeRecordId !== null;
    setAttendanceLocations((currentLocations) =>
      currentLocations.map((location) =>
        location.location_id === locationId
          ? {
            ...location,
            has_open_record: hasOpenRecord,
            open_time_record_id: openTimeRecordId,
          }
          : location,
      ),
    );
    setSelectedAttendanceLocation((currentLocation) =>
      currentLocation?.locationId === locationId
        ? {
          ...currentLocation,
          hasOpenRecord,
          openTimeRecordId,
        }
        : currentLocation,
    );
  }
  /**
   * ใช้ล้างค่าชั่วคราวหลังจบ Flow สายตรวจ
   * ห้ามล้างข้อมูลใน DB เพราะ time_record บันทึกเรียบร้อยแล้ว
   */
  function clearCheckpointFlowState() {
    setSelectedPlannedHistoryItem(null);
    setCheckpointCheckedInRecordId(null);
    localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
    setSelectedCheckpoint(null);
    clearCheckInOutTimeState();
    setPunchType("in");
  }
  function makeAttendanceTimeContext(params?: {
    date?: Date;
    workDate?: string | null;
  }): AttendanceTimeContext {
    const date = params?.date ?? new Date();
    return {
      workDate: params?.workDate ?? getAttendanceWorkDate(date),
    };
  }
  useEffect(() => {
    if (!authEmployee) return;
    const cleanEmpCode = authEmployee.employee_code
      .replace(/\D/g, "")
      .slice(0, 6);
    const safeDisplayName = getEmployeeDisplayName(authEmployee);
    setEmpCode(cleanEmpCode);
    setDisplayName(safeDisplayName);
    setAttendanceTimeContext((current) => current ?? makeAttendanceTimeContext());
    setStack((currentStack) => {
      if (currentStack.length === 1 && currentStack[0] === "login") {
        return ["home"];
      }
      return currentStack;
    });
  }, [authEmployee]);
  useEffect(() => {
    if (route !== "checkInOut") return;
    if (!empCode) return;
    /**
     * กรณี checkpoint mode:
     * - ถ้ามาจากหน้า Checkpoint ปกติ selectedCheckpoint จะมีค่าอยู่แล้ว
     *   ให้เปิดหน้า CheckInOut ต่อได้
     *
     * - ถ้า refresh หน้า checkInOut แล้ว state ชั่วคราวหาย selectedCheckpoint จะเป็น null
     *   ให้กลับหน้า checkpoint แทน
     */
    if (loadInitialCheckInOutMode() === "checkpoint") {
      if (!selectedCheckpoint) {
        reset("checkpoint");
      }
      return;
    }
    /**
     * Attendance Phase 2 ต้องมีหน่วยงานที่เลือกก่อนเข้าหน้าลงเวลา
     * หาก Refresh แล้ว state ชั่วคราวหาย ให้กลับ Home เพื่อค้นหา GPS ใหม่
     */
    if (!selectedAttendanceLocation) {
      reset("home");
      return;
    }
    const context = attendanceTimeContext ?? makeAttendanceTimeContext();
    setAttendanceTimeContext(context);
    void loadSelectedAttendanceTimeRecord(selectedAttendanceLocation).catch(
      (error) => {
        console.error("loadSelectedAttendanceTimeRecord error:", error);
        clearCheckInOutTimeState();
      },
    );
  }, [route, empCode, selectedCheckpoint, selectedAttendanceLocation]);
  useEffect(() => {
    if (!empCode) return;
    const rawExpiresAt = localStorage.getItem(AUTH_EXPIRES_AT_KEY);
    let expiresAt = Number(rawExpiresAt);
    if (!rawExpiresAt || !Number.isFinite(expiresAt)) {
      if (hasInitialAuthPayload()) {
        expiresAt = touchInitialAuthSession();
      } else {
        void onLogout();
        return;
      }
    }
    const remainingMs = expiresAt - Date.now();
    if (remainingMs <= 0) {
      void onLogout();
      return;
    }
    const timer = window.setTimeout(() => {
      void onLogout();
    }, remainingMs);
    return () => {
      window.clearTimeout(timer);
    };
  }, [empCode]);
  function handleLoginSuccess(loginEmpCode: string, loginDisplayName: string) {
    const cleanEmpCode = loginEmpCode.replace(/\D/g, "").slice(0, 6);
    const safeDisplayName = loginDisplayName.trim() || cleanEmpCode;
    setEmpCode(cleanEmpCode);
    setDisplayName(safeDisplayName);
    setPatrolArea({
      fieldName: "",
      divisionName: "",
      routeName: "",
    });
    const context = makeAttendanceTimeContext();
    setAttendanceTimeContext(context);
    clearCheckInOutTimeState();
    clearAttendanceLocationState();
    setSelectedCheckpoint(null);
    setSelectedPlannedHistoryItem(null);
    setCheckpointAreaSelection(null);
    setPunchType("in");
    reset("home");
  }
  async function loadSelectedAttendanceTimeRecord(
    location: SelectedAttendanceLocation,
  ) {
    if (!location.hasOpenRecord || !location.openTimeRecordId) {
      clearCheckInOutTimeState();
      return;
    }
    const record = await timeRecordService.getTimeRecordById(
      location.openTimeRecordId,
    );
    setOpenTimeRecord(record);
    setLastInAt(record.checkin ?? null);
    setLastOutAt(record.checkout ?? null);
  }
  async function selectAttendanceLocation(
    location: AttendanceLocationOptionResponse,
  ) {
    const selectedLocation: SelectedAttendanceLocation = {
      locationId: location.location_id,
      contractCode: location.contract_code || null,
      locationName: location.location_name,
      hasOpenRecord: location.has_open_record,
      openTimeRecordId: location.open_time_record_id,
    };
    setSelectedAttendanceLocation(selectedLocation);
    setPunchType(location.has_open_record ? "out" : "in");
    setSelectedWorkRecordTimeRecordId(
      location.open_time_record_id ?? null,
    );
    await loadSelectedAttendanceTimeRecord(selectedLocation);
  }
  async function onLogout() {
    const logoutCode = empCode || localStorage.getItem("emp_code") || "";
    if (logoutCode) {
      try {
        await useStore.getState().logout(logoutCode);
      } catch (error) {
        console.error("logout error:", error);
      }
    }
    localStorage.removeItem("emp_code");
    localStorage.removeItem(APP_ROUTE_KEY);
    localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
    setEmpCode("");
    setDisplayName("");
    setPatrolArea({
      fieldName: "",
      divisionName: "",
      routeName: "",
    });
    setAttendanceTimeContext(null);
    clearCheckInOutTimeState();
    clearAttendanceLocationState();
    setSelectedCheckpoint(null);
    setSelectedPlannedHistoryItem(null);
    setCheckpointAreaSelection(null);
    setPunchType("in");
    reset("login");
  }
  async function goDirectCheckInOut() {
    if (attendanceLocationSearchRef.current) {
      return;
    }
    if (!empCode) {
      alert("ไม่พบรหัสพนักงาน กรุณาเข้าสู่ระบบใหม่");
      return;
    }
    attendanceLocationSearchRef.current = true;
    setIsCheckingAttendanceLocation(true);
    /**
     * กรณีกดเมนู "ลงเวลา เข้า-ออกงาน" จากหน้า Home
     * ตรวจ GPS และค้นหาหน่วยงานทั้งหมดที่พื้นที่ทับซ้อนกันก่อน
     */
    try {
      setSelectedCheckpoint(null);
      clearAttendanceLocationState();
      clearCheckInOutTimeState();
      localStorage.setItem(APP_CHECK_IN_OUT_MODE_KEY, "attendance");
      const context = makeAttendanceTimeContext();
      const currentLocation = await getCurrentLocation();
      setAttendanceTimeContext(context);
      setAttendanceHistoryDate(context.workDate);
      const locations = await timeRecordService.searchAttendanceLocations({
        employee_code: empCode,
        work_date: context.workDate,
        current_latitude: currentLocation.latitude,
        current_longitude: currentLocation.longitude,
        gps_accuracy: currentLocation.accuracy,
      });
      if (locations.length === 0) {
        setOutOfAreaModalOpen(true);
        return;
      }
      setAttendanceLocations(locations);
      push("locationSelect");
    } catch (error) {
      console.error("goDirectCheckInOut error:", error);
      alert(
        error instanceof Error
          ? error.message
          : "ไม่สามารถค้นหาหน่วยงานจากตำแหน่งปัจจุบันได้",
      );
    } finally {
      attendanceLocationSearchRef.current = false;
      setIsCheckingAttendanceLocation(false);
    }
  }
  async function handleAttendanceLocationSelect(
    selection: AttendanceLocationSelection,
  ) {
    if (busyAttendanceLocationId !== null) {
      return;
    }
    const location = attendanceLocations.find(
      (item) => item.location_id === selection.location.locationId,
    );
    if (!location) {
      alert("ไม่พบข้อมูลหน่วยงานที่เลือก กรุณาค้นหาใหม่อีกครั้ง");
      return;
    }
    setBusyAttendanceLocationId(location.location_id);
    try {
      await selectAttendanceLocation(location);
      push("checkInOut");
    } catch (error) {
      console.error("handleAttendanceLocationSelect error:", error);
      alert(
        error instanceof Error
          ? error.message
          : "ไม่สามารถเปิดข้อมูลลงเวลาของหน่วยงานที่เลือกได้",
      );
    } finally {
      setBusyAttendanceLocationId(null);
    }
  }
  function closeAttendanceHistoryMap() {
    historyMapRequestRef.current += 1;
    setHistoryMapOpen(false);
    setHistoryMapLoading(false);
    setHistoryMapLocation(null);
    setHistoryMapError(null);
  }

  async function resolveAttendanceHistoryMapContext(
    locationId: number,
    contractCode: string,
    isCurrent: () => boolean,
  ): Promise<PatrolAreaInfoUpdateContext | null> {
    if (!contractCode || !Number.isSafeInteger(locationId) || locationId <= 0) {
      return null;
    }
    // Exact contract filter, then exact location_id. Never infer the route
    // from the logged-in employee or use the first match of an ambiguous site.
    const pageSize = 20;
    const matches = new Map<string, PatrolAreaInfoUpdateContext>();
    for (let page = 0; page < 100; page += 1) {
      if (!isCurrent()) return null;
      const query = new URLSearchParams({
        contract_code: contractCode,
        skip: String(page * pageSize),
        limit: String(pageSize),
      });
      const rows = await api.get<AttendanceHistoryPatrolAreaRow[]>(
        `/patrol-areas/search?${query.toString()}`,
      );
      if (!isCurrent() || !Array.isArray(rows)) return null;
      for (const row of rows) {
        if (row.location_id !== locationId) continue;
        const context = {
          locationId,
          departmentId: row.department_id,
          divisionId: row.division_id,
          routeId: row.routes_id,
        };
        if (!Object.values(context).every((id) => Number.isSafeInteger(id) && id > 0)) {
          return null;
        }
        matches.set(JSON.stringify(context), context);
        if (matches.size > 1) return null;
      }
      if (rows.length < pageSize) {
        return matches.size === 1 ? Array.from(matches.values())[0] : null;
      }
    }
    // An incomplete search cannot establish an unambiguous context.
    return null;
  }

  async function openAttendanceHistoryMap(
    item: AttendanceHistoryItem,
  ) {
    const request = ++historyMapRequestRef.current;
    const isCurrent = () => historyMapRequestRef.current === request &&
      currentRouteRef.current === "locationSelect";
    setHistoryMapOpen(true);
    setHistoryMapLoading(true);
    setHistoryMapError(null);
    setHistoryMapLocation(null);
    try {
      const record = await timeRecordService.getTimeRecordById(
        item.timeRecordId,
      );
      if (!isCurrent()) return;
      const locationId =
        record.checkin_location_id ??
        record.checkout_location_id ??
        null;
      if (!locationId) {
        throw new Error("ไม่พบ location_id ของหน่วยงาน");
      }
      const location = await api.get<SiteLocationMapResponse>(
        `/site-locations/${locationId}`,
      );
      if (!isCurrent()) return;
      if (location.location_id !== locationId) {
        throw new Error("ข้อมูลหน่วยงานไม่ตรงกับรายการลงเวลาเดิม");
      }
      const mapLocation: PatrolAreaInfoModalLocation = {
        locationId: location.location_id,
        contractCode:
          location.contract_code ??
          item.contractCode ??
          "",
        locationName:
          location.location_name?.trim() ||
          item.locationName,
        locationDetail: location.location_detail ?? null,
        supervisor: location.supervisor ?? null,
        telephone: location.telephone ?? null,
        liabilityAmount: location.liability_amount ?? null,
        latitude: location.latitude,
        longitude: location.longitude,
        radiusMeter: location.radius_meter ?? null,
        graceMeter: location.grace_meter ?? null,
        updatedAt: location.updated_at ?? null,
      };
      // Missing fields are not equivalent to null: do not allow saving a
      // partially loaded record, which could erase existing details.
      const detailsLoaded = [
        location.location_detail, location.supervisor,
        location.telephone, location.liability_amount,
      ].every((value) => value === null || typeof value === "string");
      if (empCode && record.employee_code === empCode &&
          record.time_record_id === item.timeRecordId &&
          detailsLoaded && location.is_active === true && location.mark_flag === false) {
        try {
          const context = await resolveAttendanceHistoryMapContext(
            locationId, location.contract_code?.trim() ?? "", isCurrent,
          );
          if (!isCurrent()) return;
          if (context) Object.assign(mapLocation, context);
        } catch (error) {
          // Keep the map available read-only if the current route lookup fails.
          console.error("resolveAttendanceHistoryMapContext error:", error);
        }
      }
      if (isCurrent()) setHistoryMapLocation(mapLocation);
    } catch (error) {
      if (!isCurrent()) return;
      console.error("openAttendanceHistoryMap error:", error);
      setHistoryMapError(
        error instanceof Error
          ? error.message
          : "ไม่สามารถโหลดข้อมูลแผนที่ได้",
      );
    } finally {
      if (isCurrent()) setHistoryMapLoading(false);
    }
  }

  async function updateAttendanceHistoryMapDetails(
    payload: PatrolAreaInfoDetailsUpdatePayload,
  ): Promise<void> {
    const employeeCode = empCode.trim();
    const selected = historyMapLocation;
    const request = historyMapRequestRef.current;
    if (!employeeCode || !historyMapOpen || historyMapLoading || historyMapError ||
        currentRouteRef.current !== "locationSelect" || !selected ||
        ![payload.locationId, payload.departmentId, payload.divisionId, payload.routeId]
          .every((id) => Number.isSafeInteger(id) && id > 0) ||
        selected.locationId !== payload.locationId ||
        selected.departmentId !== payload.departmentId ||
        selected.divisionId !== payload.divisionId ||
        selected.routeId !== payload.routeId) {
      throw new Error("ข้อมูลหน่วยงานเปลี่ยนแปลงแล้ว กรุณาปิดและเปิดข้อมูลหน่วยงานใหม่");
    }

    // Existing details-only API: never send GPS coordinates or radius.
    const response = await api.post<AttendanceHistoryDetailsUpdateResponse>(
      "/patrol-areas/update-details",
      {
        employee_code: employeeCode,
        location_id: payload.locationId,
        department_id: payload.departmentId,
        division_id: payload.divisionId,
        route_id: payload.routeId,
        location_detail: payload.locationDetail.trim() || null,
        supervisor: payload.supervisor.trim() || null,
        telephone: payload.telephone.trim() || null,
        liability_amount: payload.liabilityAmount.trim() || null,
      },
    );
    if (response.location_id !== payload.locationId ||
        response.department_id !== payload.departmentId ||
        response.division_id !== payload.divisionId ||
        response.route_id !== payload.routeId) {
      throw new Error("ข้อมูลที่ Backend ส่งกลับไม่ตรงกับหน่วยงานที่เลือก");
    }
    if (historyMapRequestRef.current !== request ||
        currentRouteRef.current !== "locationSelect") return;
    // Reflect the saved values without touching attendance records or GPS.
    setHistoryMapLocation((current) => current &&
      current.locationId === payload.locationId &&
      current.departmentId === payload.departmentId &&
      current.divisionId === payload.divisionId &&
      current.routeId === payload.routeId
      ? {
          ...current,
          locationDetail: response.location_detail,
          supervisor: response.supervisor,
          telephone: response.telephone,
          liabilityAmount: response.liability_amount,
          updatedAt: response.updated_at,
        }
      : current);
  }
  async function openAttendanceHistoryItem(
    item: AttendanceHistoryItem,
  ) {
    try {
      const record = await timeRecordService.getTimeRecordById(
        item.timeRecordId,
      );
      const locationId =
        record.checkin_location_id ??
        record.checkout_location_id ??
        null;
      if (!locationId) {
        throw new Error("ไม่พบ location_id ของรายการที่เลือก");
      }
      const matchedLocation = attendanceLocations.find(
        (location) => location.location_id === locationId,
      );
      setSelectedAttendanceLocation({
        locationId,
        contractCode:
          item.contractCode ??
          matchedLocation?.contract_code ??
          null,
        locationName:
          item.locationName ||
          matchedLocation?.location_name ||
          `หน่วยงาน ${locationId}`,
        hasOpenRecord: item.status === "in_progress",
        openTimeRecordId:
          item.status === "in_progress"
            ? item.timeRecordId
            : null,
      });
      setSelectedWorkRecordTimeRecordId(item.timeRecordId);
      setSelectedCheckpoint(null);
      push("workRecordReport");
    } catch (error) {
      console.error("openAttendanceHistoryItem error:", error);
      alert(
        error instanceof Error
          ? error.message
          : "ไม่สามารถเปิดข้อมูลบันทึกรายงานได้",
      );
    }
  }
  async function cancelAttendanceHistoryItem(
    item: AttendanceHistoryItem,
  ) {
    if (!empCode) {
      alert("ไม่พบรหัสพนักงาน กรุณาเข้าสู่ระบบใหม่");
      return;
    }
    try {
      /**
       * ค้นหา work_report ของ time_record ที่เลือก
       * แล้วเปลี่ยนสถานะรายงานเป็น cancelled
       * โดยไม่ลบรายละเอียดที่เคยบันทึก
       */
      const reports = await workReportService.getWorkReports({
        time_record_id: item.timeRecordId,
        include_deleted: false,
        skip: 0,
        limit: 1,
      });
      const report = reports[0];
      if (!report) {
        throw new Error("รายการนี้ยังไม่มีข้อมูลบันทึกรายงานให้ยกเลิก");
      }
      await workReportService.cancelWorkReport(
        report.work_report_id,
        {
          updated_by: empCode,
        },
      );
      /**
       * โหลดประวัติใหม่เพื่อรับ report_status = cancelled
       */
      await loadAttendanceHistory(attendanceHistoryDate);

      /**
       * แจ้งแท็บอื่นให้โหลดสถานะประวัติล่าสุดจาก Server
       */
      localStorage.setItem(
        APP_ATTENDANCE_HISTORY_SYNC_KEY,
        String(Date.now()),
      );

      // เมื่อยกเลิกรายงานสำเร็จ ให้กลับไปยังรายการลงเวลาที่เปิดอยู่
      // โดยไม่สร้าง/แก้ไข time_record และไม่เปลี่ยนเวลา Check-in เดิม
      try {
        const record = await timeRecordService.getTimeRecordById(item.timeRecordId);
        if (record.checkin && !record.checkout) {
          const locationId = record.checkin_location_id ?? record.checkout_location_id;
          if (!locationId) {
            throw new Error("ไม่พบหน่วยงานของรายการลงเวลาที่ต้องการออกงาน");
          }
          const location = attendanceLocations.find(
            (entry) => entry.location_id === locationId,
          );
          setSelectedAttendanceLocation({
            locationId,
            contractCode: item.contractCode ?? location?.contract_code ?? null,
            locationName: item.locationName || location?.location_name || `หน่วยงาน ${locationId}`,
            hasOpenRecord: true,
            openTimeRecordId: record.time_record_id,
          });
          updateAttendanceLocationOpenRecord(locationId, record.time_record_id);
          setOpenTimeRecord(record);
          setLastInAt(record.checkin);
          setLastOutAt(null);
          setPunchType("out");
          setSelectedCheckpoint(null);
          setAttendanceTimeContext(makeAttendanceTimeContext({workDate: record.work_date}));
          localStorage.setItem(APP_CHECK_IN_OUT_MODE_KEY, "attendance");
          reset("checkInOut");
        }
      } catch (navigationError) {
        console.error("open check-out after report cancellation error:", navigationError);
        alert("ยกเลิกรายงานสำเร็จแล้ว แต่ไม่สามารถเปิดหน้าลงเวลาออกงานได้ กรุณากลับไปเลือกหน่วยงานอีกครั้ง");
      }
    } catch (error) {
      console.error("cancelAttendanceHistoryItem error:", error);
      alert(
        error instanceof Error
          ? error.message
          : "ไม่สามารถยกเลิกข้อมูลบันทึกรายงานได้",
      );
      throw error;
    }
  }
  async function goCheckpoint() {
    setSelectedPlannedHistoryItem(null);
    setCheckpointCheckedInRecordId(null);
    localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
    clearAttendanceLocationState();
    setSelectedCheckpoint(null);
    setAttendanceTimeContext(null);
    clearCheckInOutTimeState();
    setPunchType("in");
    push("checkpoint");
  }
  /**
   * สร้าง/คืนหัวรายงานตามแผนและเลขเอกสารเดิมก่อนเปิดฟอร์ม
   * ไม่ส่งผลัดสายตรวจหรือผลัด รปภ. และไม่สร้าง time_record ซ้ำ
   */
  async function ensurePlannedReportHeader(
    timeRecordId: number,
  ): Promise<PlannedWorkReportHeader> {
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id สำหรับเตรียมรายงานตามแผน");
    }
    const report = await api.post<PlannedWorkReportHeader>(
      `/work-reports/planned/time-record/${timeRecordId}/ensure`,
      {},
    );
    if (
      report.time_record_id !== timeRecordId ||
      report.report_type !== "planned" ||
      !Number.isSafeInteger(report.work_report_id) || report.work_report_id <= 0
    ) {
      throw new Error("หัวรายงานตามแผนไม่ตรงกับรายการ Check-in ปัจจุบัน");
    }
    if (report.report_status !== "active" || !report.is_active || report.mark_flag) {
      throw new Error("รายงานตามแผนถูกยกเลิกหรือไม่พร้อมแก้ไข");
    }
    if (!report.document_no?.trim()) {
      throw new Error("Backend ไม่คืนรหัสอ้างอิงเอกสารของรายงานตามแผน");
    }
    return report;
  }

  async function goCheckInOut(payload: GoCheckInOutPayload) {
    /**
     * ตรวจ Check-in ที่ยังไม่ Check-out ของ Assignment นี้จาก Backend ก่อน
     * ไม่อิง payload.mode เพียงอย่างเดียว เพราะรายการ "อยู่ระหว่างการเข้าตรวจ"
     * ต้องกลับเข้าหน้าบันทึกรายงาน โดยไม่สร้าง time_record ซ้ำ
     */
    console.log("[App] Open checkpoint selection", {
      employeeCode: empCode,
      assignmentId: payload.assignmentId,
      mode: payload.mode,
    });

    let openCheckpointRecord: TimeRecordResponse | null = null;
    try {
      openCheckpointRecord =
        await timeRecordService.getOpenCheckpointTimeRecordByEmployeeCode(
          empCode,
          payload.assignmentId,
        );
    } catch (error) {
      console.error("[App] Check open checkpoint time record error", {
        assignmentId: payload.assignmentId,
        mode: payload.mode,
        error,
      });
      // หากเป็นรายการเข้าตรวจค้าง ห้ามปล่อยไปหน้าลงเวลาออกงาน
      if (payload.mode === "checkout") {
        throw error;
      }
      // สำหรับรายการใหม่ ให้ Logic Check-in เดิมเป็นผู้ตรวจสอบซ้ำอีกครั้ง
    }

    const hasOpenCheckIn = Boolean(
      openCheckpointRecord?.checkin && !openCheckpointRecord.checkout,
    );
    console.log("[App] Checkpoint open record result", {
      assignmentId: payload.assignmentId,
      mode: payload.mode,
      timeRecordId: openCheckpointRecord?.time_record_id ?? null,
      hasOpenCheckIn,
    });

    if (payload.mode === "checkout" && !hasOpenCheckIn) {
      throw new Error(
        "รายการนี้แสดงว่าอยู่ระหว่างการเข้าตรวจ แต่ไม่พบข้อมูล Check-in ค้างของพนักงานสำหรับ Assignment นี้ กรุณารีเฟรชตารางงานและตรวจสอบรายการอีกครั้ง",
      );
    }

    if (!hasOpenCheckIn && !payload.passedLocation) {
      throw new Error("ไม่พบพิกัดที่ผ่านการตรวจสอบสำหรับการเข้าตรวจใหม่");
    }

    // รองรับ Check-in ค้างที่สร้างก่อนเพิ่ม Planned ensure ด้วย
    // ให้ Backend สร้าง/คืนหัวรายงานเดิมก่อนเปลี่ยนหน้า โดยไม่ลงเวลาใหม่
    if (hasOpenCheckIn && openCheckpointRecord) {
      await ensurePlannedReportHeader(openCheckpointRecord.time_record_id);
    }

    setSelectedPlannedHistoryItem(null);
    setCheckpointCheckedInRecordId(null);
    localStorage.setItem(APP_CHECK_IN_OUT_MODE_KEY, "checkpoint");
    clearAttendanceLocationState();

    setSelectedCheckpoint({
      assignmentId: payload.assignmentId,
      unitName: payload.unitName,
      patrolAreaValues: Array.isArray(payload.patrolAreaValues)
        ? payload.patrolAreaValues
        : [],
      mode: payload.mode,
      passedLocation: payload.passedLocation,
      shiftId: payload.shiftId,
      workDate: payload.workDate ?? formatWorkDate(),
    });

    if (hasOpenCheckIn && openCheckpointRecord) {
      setOpenTimeRecord(openCheckpointRecord);
      setLastInAt(openCheckpointRecord.checkin ?? null);
      setLastOutAt(null);
      setCheckpointCheckedInRecordId(openCheckpointRecord.time_record_id);
      push("recorPlan");
      return;
    }

    // เฉพาะ Assignment ที่ยังไม่ Check-in จึงเข้าหน้าลงเวลาเดิม
    clearCheckInOutTimeState();
    push("checkInOut");
  }
  function goShifts() {
    push("shifts");
  }
  function goFaceProfiles() {
    push("faceProfiles");
  }
  function goPatrolReport() {
    push("patrolReport");
  }
  function goPatrolAreaInfo() {
    push("patrolAreaInfo");
  }
  async function goAttendanceCheckOutFaceVerify(
    payload?: {
      workDate?: string | null;
    },
  ) {
    const attendanceLocation = selectedAttendanceLocation;
    if (!attendanceLocation) {
      throw new Error("ไม่พบหน่วยงานที่เลือก กรุณากลับไปเลือกหน่วยงานใหม่");
    }
    /**
     * ตรวจสถานะล่าสุดจาก Server ก่อนเข้าหน้าถ่ายรูป
     *
     * กรณีเปิดหลายแท็บ:
     * - แท็บ 1 Check-out สำเร็จแล้ว
     * - แท็บ 2 ยังแสดงปุ่มออกงานจาก state เก่า
     *
     * ถ้ารายการถูก Check-out ไปแล้ว ให้หยุด Flow ที่หน้า CheckInOut
     * และให้ CheckInOut.tsx เปิด AlreadyCheckedOutModal ทันที
     */
    if (!attendanceLocation.openTimeRecordId) {
      throw new Error("Open time record not found");
    }
    const latestRecord = await timeRecordService.getTimeRecordById(
      attendanceLocation.openTimeRecordId,
    );
    if (latestRecord.checkout) {
      throw new Error("Time record already checked out");
    }
    goAttendanceFaceVerify("out", payload);
  }
  function goAttendanceFaceVerify(
    type: PunchType,
    payload?: {
      workDate?: string | null;
    },
  ) {
    if (!selectedAttendanceLocation) {
      alert("ไม่พบหน่วยงานที่เลือก กรุณากลับไปเลือกหน่วยงานใหม่");
      return;
    }
    /**
     * Attendance ปกติ:
     * - ล้าง selectedCheckpoint
     * - ไม่มี assignment_id
     * - ไม่ส่ง shift_id
     * - ใช้ location_id จากหน่วยงานที่เลือก
     */
    setSelectedCheckpoint(null);
    const context = makeAttendanceTimeContext({
      workDate: payload?.workDate ?? null,
    });
    setAttendanceTimeContext(context);
    setPunchType(type);
    push("attendanceFaceVerify");
  }
  function goFaceVerify(
    type: PunchType,
    payload?: {
      assignmentId?: number | null;
      unitName?: string | null;
      passedLocation?: PassedLocation | null;
      /**
       * รับต่อจากหน้า CheckInOut
       * เช่น ["ภาค 2", "เขต 2.1", "เส้นทางที่ 1"]
       */
      patrolAreaValues?: string[] | null;
      shiftId?: number | null;
      workDate?: string | null;
    },
  ) {
    if (payload?.assignmentId) {
      const passedLocation =
        payload.passedLocation ?? selectedCheckpoint?.passedLocation ?? null;
      if (!passedLocation) {
        alert(
          "ไม่พบข้อมูลพิกัดที่ผ่านการตรวจสอบ กรุณากลับไปเลือกจุดจากตารางงานสายตรวจก่อน",
        );
        return;
      }
      const resolvedShiftId = payload.shiftId ?? selectedCheckpoint?.shiftId;
      if (!resolvedShiftId) {
        alert("ไม่พบข้อมูลผลัด กรุณากลับไปเลือกผลัดจากตารางงานสายตรวจก่อน");
        return;
      }
      const resolvedWorkDate =
        payload.workDate ?? selectedCheckpoint?.workDate ?? formatWorkDate();
      setSelectedCheckpoint({
        assignmentId: payload.assignmentId,
        unitName: payload.unitName ?? "",
        patrolAreaValues: Array.isArray(payload.patrolAreaValues)
          ? payload.patrolAreaValues
          : selectedCheckpoint?.patrolAreaValues ?? [],
        mode: type === "in" ? "checkin" : "checkout",
        passedLocation,
        shiftId: resolvedShiftId,
        workDate: resolvedWorkDate,
      });
    }
    setPunchType(type);
    push("faceVerify");
  }
  async function onVerifyFaceOnly(embedding: number[]): Promise<void> {
    /**
     * ตอนนี้ไม่ต้องตรวจว่าใบหน้าเป็นใคร
     * ให้ผ่านทันที เพื่อให้ flow เป็น:
     * ถ่ายรูป + เช็กพิกัด + บันทึกเวลา
     */
    if (!ENABLE_FACE_VERIFY) {
      return;
    }
    const result = await faceVerifyService.verify({
      employee_code: empCode,
      face_embedding: embedding,
    });
    if (!result.is_match) {
      throw new Error(result.message || "ใบหน้าไม่ตรงกับข้อมูลพนักงาน");
    }
  }
  async function onAttendanceFaceConfirm(
    photoDataUrl: string,
    type: PunchType,
    _embedding: number[],
    location: LocationCoords,
  ) {
    if (submittingRef.current || isSubmitting) {
      throw new Error("ระบบกำลังบันทึกอยู่ กรุณารอสักครู่");
    }
    const attendanceLocation = selectedAttendanceLocation;
    if (!attendanceLocation) {
      throw new Error("ไม่พบหน่วยงานที่เลือก กรุณากลับไปเลือกหน่วยงานใหม่");
    }
    submittingRef.current = true;
    setIsSubmitting(true);
    try {
      const now = new Date();
      const nowText = formatCheckTime(now);
      const context =
        attendanceTimeContext ??
        makeAttendanceTimeContext({
          date: now,
        });
      const workDate = context.workDate;
      if (type === "in") {
        /**
         * Attendance ปกติ:
         * - ไม่มี assignment_id
         * - ไม่ส่ง shift_id
         * - ส่ง checkin_location_id ของหน่วยงานที่ผู้ใช้เลือก
         */
        const createPayload = {
          employee_code: empCode,
          work_date: workDate,
          checkin_location_id: attendanceLocation.locationId,
          current_latitude: location.latitude,
          current_longitude: location.longitude,
          gps_accuracy: location.accuracy ?? null,
          checkin: nowText,
          checkin_lat: location.latitude,
          checkin_lng: location.longitude,
          images_checkin_1: photoDataUrl,
          images_checkin_2: null,
          created_by: empCode,
        } as Parameters<typeof timeRecordService.createTimeRecord>[0] & {
          checkin_location_id: number;
          current_latitude: number;
          current_longitude: number;
          gps_accuracy: number | null;
        };
        const created = await timeRecordService.createTimeRecord(createPayload);
        /**
         * Check-in สำเร็จแล้ว ให้สร้าง work_report ทันที
         * เพื่อให้ Backend สร้าง document_no ตั้งแต่เริ่มเข้างาน
         *
         * ใช้ ensure เพื่อป้องกันการสร้าง work_report ซ้ำ
         * หาก time_record_id นี้มี work_report อยู่แล้ว
         */
        let workReportDocumentNo: string | null = null;
        try {
          const ensuredWorkReport =
            await workReportService.ensureWorkReportByTimeRecordId(
              created.time_record_id,
            );
          workReportDocumentNo = ensuredWorkReport.document_no ?? null;
        } catch (workReportError) {
          /**
           * time_record ถูกสร้างสำเร็จแล้ว
           * จึงไม่ throw กลับไปให้ Check-in ดูเหมือนล้มเหลว
           * เพื่อป้องกันผู้ใช้กด Check-in ซ้ำ
           */
          console.error(
            "ensureWorkReportByTimeRecordId after check-in error:",
            workReportError,
          );
        }
        setOpenTimeRecord(created);
        setLastInAt(created.checkin ?? null);
        setLastOutAt(created.checkout ?? null);
        updateAttendanceLocationOpenRecord(
          attendanceLocation.locationId,
          created.time_record_id,
        );
        setSelectedWorkRecordTimeRecordId(created.time_record_id);
        setAttendanceHistoryItems((currentItems) => {
          const nextItem: AttendanceHistoryItem = {
            timeRecordId: created.time_record_id,
            documentNo: workReportDocumentNo,
            contractCode: attendanceLocation.contractCode,
            locationName: attendanceLocation.locationName,
            checkin: created.checkin ?? null,
            checkout: created.checkout ?? null,
            status: "in_progress",
          };
          return [
            nextItem,
            ...currentItems.filter(
              (item) => item.timeRecordId !== created.time_record_id,
            ),
          ];
        });
      } else {
        if (!attendanceLocation.openTimeRecordId) {
          throw new Error("ไม่พบข้อมูลการเข้างานเพื่อทำการออกงาน");
        }
        /**
         * ป้องกันกรณีเปิดเว็บหลายแท็บ:
         *
         * ตัวอย่าง:
         * - แท็บ 1 และแท็บ 2 เปิดรายการเดียวกันตอนที่ยัง Check-in อยู่
         * - แท็บ 1 ทำ Check-out สำเร็จ
         * - แท็บ 2 ยังแสดงปุ่ม Check-out จาก state เก่า
         *
         * ก่อนบันทึก Check-out ให้โหลด time_record ล่าสุดจาก Server
         * ถ้ารายการถูก Check-out จากแท็บอื่นไปแล้ว ให้ส่งข้อความเฉพาะ
         * เพื่อให้ AttendanceFaceVerify เปิด AlreadyCheckedOutModal
         *
         * Backend ยังคงเป็นตัวป้องกันการ Check-out ซ้ำขั้นสุดท้าย
         * กรณีสองแท็บกดพร้อมกันจริง ๆ
         */
        const latestRecord = await timeRecordService.getTimeRecordById(
          attendanceLocation.openTimeRecordId,
        );
        if (latestRecord.checkout) {
          throw new Error("Time record already checked out");
        }
        /**
         * Attendance ปกติ:
         * - ไม่มี assignment_id
         * - ไม่ส่ง shift_id
         * - ส่ง checkout_location_id ของหน่วยงานที่ผู้ใช้เลือก
         * - ส่ง current_latitude/current_longitude ให้ Backend ตรวจพิกัด
         */
        const updatePayload = {
          checkout_location_id: attendanceLocation.locationId,
          current_latitude: location.latitude,
          current_longitude: location.longitude,
          gps_accuracy: location.accuracy ?? null,
          checkout: nowText,
          checkout_lat: location.latitude,
          checkout_lng: location.longitude,
          images_checkout_1: photoDataUrl,
          images_checkout_2: null,
          updated_by: empCode,
        } as Parameters<typeof timeRecordService.updateTimeRecord>[1] & {
          checkout_location_id: number;
          current_latitude: number;
          current_longitude: number;
          gps_accuracy: number | null;
        };
        const updated = await timeRecordService.updateTimeRecord(
          attendanceLocation.openTimeRecordId,
          updatePayload,
        );
        /**
         * ออกงานสำเร็จ:
         * ให้บันทึกค่าไว้ก่อน เพื่อให้ popup success ทำงานตาม flow เดิม
         * หลังผู้ใช้กด "ตกลง" จะไปเคลียร์ state และกลับ Home ใน goCheckInOutFromFaceVerify()
         */
        setOpenTimeRecord(null);
        setLastInAt(updated.checkin ?? null);
        setLastOutAt(updated.checkout ?? null);
        updateAttendanceLocationOpenRecord(
          attendanceLocation.locationId,
          null,
        );
        setSelectedWorkRecordTimeRecordId(updated.time_record_id);
        setAttendanceHistoryItems((currentItems) =>
          currentItems.map((item) =>
            item.timeRecordId === updated.time_record_id
              ? {
                ...item,
                checkin: updated.checkin ?? item.checkin ?? null,
                checkout: updated.checkout ?? null,
                status: "completed",
              }
              : item,
          ),
        );
      }
    } catch (error) {
      console.error("onAttendanceFaceConfirm error:", error);
      throw error instanceof Error
        ? error
        : new Error("การบันทึกเวลาล้มเหลว");
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  }
  async function onFaceConfirm(
    photoDataUrl: string,
    type: PunchType,
    _embedding: number[],
    location: LocationCoords,
  ) {
    if (submittingRef.current || isSubmitting) {
      throw new Error("ระบบกำลังบันทึกอยู่ กรุณารอสักครู่");
    }
    if (!location.assignmentId) {
      throw new Error(
        "ไม่พบ assignment_id ของจุดรักษาการณ์ กรุณากลับไปเลือกจุดจากตารางงานสายตรวจก่อน",
      );
    }
    const checkpointShiftId = selectedCheckpoint?.shiftId ?? null;
    if (!checkpointShiftId) {
      throw new Error(
        "ไม่พบข้อมูลผลัด กรุณากลับไปเลือกผลัดจากตารางงานสายตรวจก่อน",
      );
    }
    submittingRef.current = true;
    setIsSubmitting(true);
    try {
      const now = new Date();
      const nowText = formatCheckTime(now);
      const workDate = selectedCheckpoint?.workDate ?? formatWorkDate(now);
      if (type === "in") {
        const existingOpen =
          await timeRecordService.getOpenCheckpointTimeRecordByEmployeeCode(
            empCode,
            location.assignmentId,
          );
        if (existingOpen) {
          setOpenTimeRecord(existingOpen);
          setLastInAt(existingOpen.checkin ?? null);
          setLastOutAt(existingOpen.checkout ?? null);
          throw new Error("มีการลงเวลาเข้างานค้างไว้แล้วในระบบ");
        }
        /**
         * Checkpoint / ตารางงานสายตรวจ:
         * - ส่ง assignment_id
         * - ส่ง shift_id
         * - Backend บันทึกลง time_record.shift_id
         */
        const createPayload = {
          employee_code: empCode,
          work_date: workDate,
          assignment_id: location.assignmentId,
          shift_id: checkpointShiftId,
          current_latitude: location.latitude,
          current_longitude: location.longitude,
          gps_accuracy: location.accuracy ?? null,
          checkin: nowText,
          checkin_lat: location.latitude,
          checkin_lng: location.longitude,
          images_checkin_1: photoDataUrl,
          images_checkin_2: null,
          created_by: empCode,
        } as Parameters<typeof timeRecordService.createTimeRecord>[0] & {
          assignment_id: number;
          shift_id: number;
          current_latitude: number;
          current_longitude: number;
          gps_accuracy: number | null;
        };
        const created = await timeRecordService.createTimeRecord(createPayload);
        setCheckpointCheckedInRecordId(created.time_record_id);
        setOpenTimeRecord(created);
        setLastInAt(created.checkin ?? null);
        setLastOutAt(created.checkout ?? null);
      } else {
        const record =
          await timeRecordService.getOpenCheckpointTimeRecordByEmployeeCode(
            empCode,
            location.assignmentId,
          );
        if (!record) {
          throw new Error("ไม่พบข้อมูลการเข้างานเพื่อทำการออกงาน");
        }
        /**
         * Checkpoint / ตารางงานสายตรวจ:
         * - ส่ง assignment_id
         * - ส่ง shift_id
         * - Backend อัปเดต time_record.shift_id
         */
        const updatePayload = {
          assignment_id: location.assignmentId,
          shift_id: checkpointShiftId,
          current_latitude: location.latitude,
          current_longitude: location.longitude,
          gps_accuracy: location.accuracy ?? null,
          checkout: nowText,
          checkout_lat: location.latitude,
          checkout_lng: location.longitude,
          images_checkout_1: photoDataUrl,
          images_checkout_2: null,
          updated_by: empCode,
        } as Parameters<typeof timeRecordService.updateTimeRecord>[1] & {
          assignment_id: number;
          shift_id: number;
          current_latitude: number;
          current_longitude: number;
          gps_accuracy: number | null;
        };
        const updated = await timeRecordService.updateTimeRecord(
          record.time_record_id,
          updatePayload,
        );
        setOpenTimeRecord(null);
        setLastInAt(updated.checkin ?? null);
        setLastOutAt(updated.checkout ?? null);
        if (isPatrolPlannedFlow) markPatrolReportChanged();
      }
    } catch (error) {
      console.error("onFaceConfirm error:", error);
      throw error instanceof Error
        ? error
        : new Error("การบันทึกเวลาล้มเหลว");
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  }
  /**
   * ใช้หลังออกงาน attendance สำเร็จ แล้วกด "ตกลง"
   * ต้องกลับหน้า Home และเคลียร์สถานะปุ่ม disabled
   *
   * ผลลัพธ์:
   * - กลับหน้า Home
   * - ล้าง lastInAt / lastOutAt
   * - ล้าง open record
   * - พอกดเมนูลงเวลาอีกครั้ง จะขึ้นหน้าเริ่มต้น
   */
  function goHomeAfterAttendanceCheckout() {
    localStorage.removeItem(APP_CHECK_IN_OUT_MODE_KEY);
    setSelectedCheckpoint(null);
    const context = makeAttendanceTimeContext();
    setAttendanceTimeContext(context);
    clearCheckInOutTimeState();
    clearAttendanceLocationState();
    setPunchType("in");
    reset("home");
  }
  async function goToRecorPlanAfterCheckpointCheckIn(): Promise<boolean> {
    if (
      !selectedCheckpoint ||
      punchType !== "in" ||
      checkpointCheckedInRecordId === null
    ) {
      return false;
    }

    // รอให้ FaceVerify ยืนยันการบันทึกสำเร็จแล้วผู้ใช้กดตกลง
    // เก็บ selectedCheckpoint ไว้ส่งชื่อหน่วยงานและพื้นที่ไปหน้า RecorPlan
    try {
      await ensurePlannedReportHeader(checkpointCheckedInRecordId);
    } catch (error) {
      console.error("[App] Planned ensure after successful Check-in error", {
        timeRecordId: checkpointCheckedInRecordId,
        error,
      });
      alert(
        "บันทึกเวลาเข้างานสำเร็จแล้ว แต่เตรียมรหัสอ้างอิงรายงานไม่สำเร็จ: " +
        (error instanceof Error ? error.message : "กรุณาลองเปิดรายการเดิมอีกครั้ง"),
      );
      // เก็บ Check-in ที่สำเร็จแล้วในระบบ ให้เปิดรายการเดิมเพื่อลอง ensure อีกครั้ง
      backToCheckpointAfterPlanReport();
      return true;
    }
    setSelectedPlannedHistoryItem(null);
    setStack((current) => {
      const checkpointIndex = current.lastIndexOf("checkpoint");
      return checkpointIndex >= 0
        ? [...current.slice(0, checkpointIndex + 1), "recorPlan"]
        : ["checkpoint", "recorPlan"];
    });
    return true;
  }

  /** เปิดรายงานนอกแผนเดิมจาก PatrolReport โดยไม่ลงเวลาใหม่ */
  async function openPatrolOutsideReport(item: {
    timeRecordId: number;
    workReportId: number | null;
    status: string;
  }): Promise<void> {
    if (openingOutsideReportRef.current) return;
    if (item.status !== "completed" && item.status !== "in_progress") {
      throw new Error("สถานะรายงานนี้ไม่อนุญาตให้แก้ไข");
    }
    if (!Number.isSafeInteger(item.timeRecordId) || item.timeRecordId <= 0) {
      throw new Error("ไม่พบรหัสรายการลงเวลาที่ถูกต้อง");
    }
    if (!empCode.trim()) throw new Error("กรุณาเข้าสู่ระบบใหม่");
    openingOutsideReportRef.current = true;
    try {
      const record = await timeRecordService.getTimeRecordById(item.timeRecordId);
      if (record.time_record_id !== item.timeRecordId || record.employee_code !== empCode || !record.checkin) {
        throw new Error("ไม่สามารถเปิดรายงานของพนักงานคนอื่น หรือรายการที่ยังไม่ได้ลงเวลาเข้า");
      }
      // Read-only endpoint: validates ownership and the existing active
      // unplanned header, even if there is no saved supplemental activity yet.
      const report = await workReportService.getSupplementalReportByTimeRecordId(item.timeRecordId, empCode);
      validateSupplementalHeader(report, item.timeRecordId);
      if (item.workReportId !== null && item.workReportId !== report.work_report_id) {
        throw new Error("รหัสรายงานไม่ตรงกับรายการที่เลือก");
      }
      const locationId = record.checkin_location_id ?? record.checkout_location_id;
      if (!locationId) throw new Error("ไม่พบหน่วยงานของรายการลงเวลา");
      const location = await api.get<SiteLocationMapResponse>(`/site-locations/${locationId}`);
      if (location.location_id !== locationId || !location.location_name?.trim()) {
        throw new Error("ไม่พบข้อมูลหน่วยงานที่ตรงกับรายการลงเวลา");
      }
      // Do not navigate after the user has left the report screen.
      if (currentRouteRef.current !== "patrolReport") return;
      if (useStore.getState().authEmployee?.employee_code !== empCode) {
        throw new Error("เซสชันผู้ใช้งานเปลี่ยนไป กรุณาเปิดรายงานใหม่");
      }
      setPatrolOutsideReport({
        timeRecordId: item.timeRecordId,
        workReportId: report.work_report_id,
        contractCode: location.contract_code ?? null,
        locationName: location.location_name.trim(),
      });
      setSelectedWorkRecordTimeRecordId(item.timeRecordId);
      push("workRecordReport");
    } finally {
      openingOutsideReportRef.current = false;
    }
  }

  /**
   * เปิดรายงานตามแผนรายการเดิมจากประวัติ โดยไม่สร้าง time_record ใหม่
   * และไม่สร้าง selectedCheckpoint ปลอม (assignment/shift/GPS)
   * การตรวจสิทธิ์ขั้นสุดท้ายต้องบังคับใน Backend ด้วย
   */
  async function openPlannedReportFromHistory(
    item: PlannedReportHistoryItem,
    origin: "checkpoint" | "patrolReport" = "checkpoint",
  ): Promise<void> {
    // เมนูรายงาน: เปิดแก้ไขได้เฉพาะ completed / in_progress เท่านั้น
    if (
      origin === "patrolReport" &&
      item.status !== "completed" &&
      item.status !== "in_progress"
    ) {
      throw new Error("สถานะรายงานนี้ไม่อนุญาตให้แก้ไข");
    }
    if (item.status === "cancelled") {
      throw new Error("ไม่สามารถแก้ไขรายงานที่ยกเลิกแล้ว");
    }
    if (
      !Number.isSafeInteger(item.timeRecordId) || item.timeRecordId <= 0 ||
      !Number.isSafeInteger(item.workReportId) || item.workReportId <= 0
    ) {
      throw new Error("รหัสรายงานในประวัติไม่ถูกต้อง");
    }

    // ตรวจรายงานต้นทางให้ตรงกับรายการที่ผู้ใช้กด ไม่ใช้ endpoint รายงานนอกแผน
    const report = await api.get<{
      work_report_id: number;
      time_record_id: number;
      report_type: string;
      report_status: string;
      is_active: boolean;
      mark_flag: boolean;
    }>(`/work-reports/planned/time-record/${item.timeRecordId}`);
    if (
      report.report_type !== "planned" ||
      report.work_report_id !== item.workReportId ||
      report.time_record_id !== item.timeRecordId
    ) {
      throw new Error("รายงานที่เลือกไม่ตรงกับข้อมูลประวัติ");
    }
    if (
      report.report_status === "cancelled" ||
      report.is_active === false ||
      report.mark_flag === true
    ) {
      throw new Error("รายงานนี้ถูกยกเลิกหรือไม่ได้เปิดใช้งานแล้ว");
    }

    const record = await timeRecordService.getTimeRecordById(item.timeRecordId);
    if (record.employee_code !== empCode) {
      throw new Error("ไม่สามารถเปิดรายงานของพนักงานคนอื่นได้");
    }
    if (!record.checkin) {
      throw new Error("ไม่พบเวลา Check-in ของรายงานที่เลือก");
    }

    setSelectedPlannedHistoryItem(item);
    setCheckpointCheckedInRecordId(null);
    setSelectedCheckpoint(null);
    setStack((current) => {
      if (origin === "patrolReport") {
        const patrolReportIndex = current.lastIndexOf("patrolReport");
        return patrolReportIndex >= 0
          ? [...current.slice(0, patrolReportIndex + 1), "recorPlan"]
          : ["patrolReport", "recorPlan"];
      }

      const checkpointIndex = current.lastIndexOf("checkpoint");
      return checkpointIndex >= 0
        ? [...current.slice(0, checkpointIndex + 1), "recorPlan"]
        : ["checkpoint", "recorPlan"];
    });
  }

  async function loadSavedPlannedGuardShift(): Promise<GuardDutyShift | null> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId === null || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id สำหรับตรวจผลัด รปภ. ที่บันทึกไว้");
    }
    return workReportPlannedLookupService.getSavedShift(timeRecordId);
  }

  /**
   * หากยังไม่มีรายงานที่บันทึก ให้ผู้ใช้เลือกผลัด รปภ. ก่อนโหลด A -> B -> C
   * ห้ามใช้ selectedCheckpoint.shiftId เพราะเป็นผลัดสายตรวจ (time_record.shift_id)
   * Backend ต้องตรวจสิทธิ์/หน่วยงาน/ผลัด และ exclude รูปภาพ
   */
  async function loadPlannedReportFormData(
    guardDutyShift: GuardDutyShift,
  ): Promise<PlanReportLoadResult> {
    const currentTimeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    if (
      (!selectedCheckpoint && !selectedPlannedHistoryItem) ||
      currentTimeRecordId === null
    ) {
      throw new Error("ไม่พบ time_record_id สำหรับโหลดรายงานตามแผน");
    }

    // ส่งผลลัพธ์ A/B/C กลับทั้งชุด รวม last_saved จาก Backend
    // ไม่แปลง null (ไม่เคยบันทึก) หรือ undefined (Backend ยังไม่ส่งฟิลด์นี้)
    const result: PlanReportLoadResult = await workReportPlannedLookupService.getFormData({
      time_record_id: currentTimeRecordId,
      guard_duty_shift: guardDutyShift,
    });
    return result;
  }

  /**
   * Lookup เป็นผู้เลือกข้อมูล A/B/C ส่วนหัวรายงานถูก ensure ก่อนเปิดฟอร์มแล้ว
   * ใช้เลขเอกสารเดิมได้ทุกกรณี โดยไม่สร้างหัวรายงานหรือผูกผลัดตอนเลือก radio
   * กรณี B เป็นข้อมูลต้นแบบในฟอร์ม การโหลดนี้ไม่เขียนทับรายงานก่อนหน้า
   */
  async function preparePlannedReport(
    params: PreparePlannedReportParams,
  ): Promise<PlannedReportPrepared> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;

    if (
      (!selectedCheckpoint && !selectedPlannedHistoryItem) ||
      !Number.isSafeInteger(timeRecordId) ||
      timeRecordId === null ||
      timeRecordId <= 0
    ) {
      throw new Error("ไม่พบ time_record_id สำหรับเตรียมรายงานตามแผน");
    }
    if (params.draft.guardDutyShift !== params.guardDutyShift) {
      throw new Error("ผลัด รปภ. ของข้อมูลที่โหลดไม่ตรงกับที่เลือก");
    }
    if (!["A", "B", "C"].includes(params.case)) {
      throw new Error("สถานะการโหลดรายงานตามแผนไม่ถูกต้อง");
    }

    // ประวัติต้องอ่านรายงานที่เลือกเท่านั้น ไม่สร้างรายงานทดแทนเมื่อหาไม่พบ
    // Flow Check-in ใช้ Planned ensure ซึ่งต้องคืนหัวรายงาน/เลขเอกสารเดิม
    const report = selectedPlannedHistoryItem
      ? await workReportService.getPlannedWorkReportByTimeRecordId(timeRecordId)
      : await ensurePlannedReportHeader(timeRecordId);

    if (report.time_record_id !== timeRecordId || report.report_type !== "planned") {
      throw new Error("หัวรายงานตามแผนไม่ตรงกับ time_record_id ปัจจุบัน");
    }
    if (report.report_status !== "active" || !report.is_active || report.mark_flag) {
      throw new Error("รายงานตามแผนถูกยกเลิกหรือไม่พร้อมแก้ไข");
    }
    if (
      selectedPlannedHistoryItem &&
      report.work_report_id !== selectedPlannedHistoryItem.workReportId
    ) {
      throw new Error("เลขรายงานปัจจุบันไม่ตรงกับประวัติที่เลือก");
    }
    const documentNo = report.document_no?.trim();
    if (!documentNo) {
      throw new Error("Backend ไม่คืนรหัสอ้างอิงเอกสารของรายงานตามแผน");
    }
    return { documentNo };
  }

  /** โหลด Stage Save จาก IndexedDB ของเครื่องนี้เท่านั้น (ไม่เรียก Backend). */
  async function loadPlannedSiteDrafts(
    guardDutyShift: GuardDutyShift,
  ): Promise<PersistedSiteDraft | null> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    const key = plannedStageKey(timeRecordId ?? 0, empCode, guardDutyShift);
    const local = await readPlannedStage(key);
    if (local && (local.draft.guardDutyShift !== guardDutyShift ||
        !Array.isArray(local.stagedSiteIds) ||
        !Number.isSafeInteger(local.revision) || local.revision < 1)) {
      throw new Error("ข้อมูลแบบร่างในเครื่องไม่ตรงกับผลัดปัจจุบัน");
    }
    return local ? { ...local, draft: normalizePlannedPersonnelCodes(local.draft) } : null;
  }

  /** เก็บเฉพาะป้อมที่กด Stage Save ลง IndexedDB โดยไม่บันทึกรายงานหลัก. */
  async function savePlannedSiteDraft(
    draft: OnPlanReportDraft,
    siteId: string,
    expectedRevision: number,
  ): Promise<PersistedSiteDraft> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    if (!draft.guardDutyShift || !draft.sections["2"].some((site) => site.id === siteId)) {
      throw new Error("ไม่พบผลัดหรือจุดรักษาการณ์ที่ต้องการบันทึกแบบร่าง");
    }
    if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 0) {
      throw new Error("Revision ของแบบร่างจุดรักษาการณ์ไม่ถูกต้อง");
    }
    const key = plannedStageKey(timeRecordId ?? 0, empCode, draft.guardDutyShift);
    return writePlannedStage(key, draft, siteId, expectedRevision);
  }

  /** ลบเฉพาะแบบร่างจุดรักษาการณ์ของรายงานและผลัดนี้ เมื่อเลือกไม่บันทึก */
  async function discardPlannedSiteDrafts(guardDutyShift: GuardDutyShift): Promise<void> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    const key = plannedStageKey(timeRecordId ?? 0, empCode, guardDutyShift);
    await clearPlannedStage(key);
  }

  async function savePlannedReportDraft(
    draft: OnPlanReportDraft,
    changes?: Omit<PlannedWorkReportDraftPatch, "guardDutyShift" | "updated_by"> | null,
  ): Promise<void> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId === null || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id สำหรับบันทึกรายงานตามแผน");
    }
    if (!draft.guardDutyShift) {
      throw new Error("กรุณาเลือกผลัด รปภ. ก่อนบันทึกรายงาน");
    }

    // ห้ามส่งรหัสกำลังพลที่ขัดแย้งกันจากแบบร่างเดิม และห้ามล้าง Stage หากยังไม่ยืนยันรหัส
    assertPlannedPersonnelCodes(draft);

    // ถ้ารายงานหลักไม่มีรายการเปลี่ยน ก็ล้างเฉพาะ Stage ที่เคยเก็บในเครื่อง.
    // การล้างนี้เกิดหลังผู้ใช้กดบันทึกหลักแล้วเท่านั้น ไม่ใช่ตอนบันทึกแต่ละป้อม.
    const stageKey = plannedStageKey(timeRecordId, empCode, draft.guardDutyShift);
    if (changes === null) {
      await clearPlannedStage(stageKey);
      return;
    }
    // undefined = รายงานหลักยังไม่เคยบันทึก; PUT ครั้งแรก
    // object = มีรายการเปลี่ยนแปลง; PATCH เฉพาะส่วนที่เปลี่ยน
    const report = changes === undefined
      ? await workReportService.savePlannedReportDraft(timeRecordId, {
          ...draft,
          guardDutyShift: draft.guardDutyShift,
          updated_by: empCode,
        })
      : await workReportService.patchPlannedReportDraft(timeRecordId, {
          ...changes,
          guardDutyShift: draft.guardDutyShift,
          updated_by: empCode,
        });
    if (report.time_record_id !== timeRecordId || report.report_type !== "planned") {
      throw new Error("Backend คืนรายงานที่ไม่ตรงกับรายการลงเวลาปัจจุบัน");
    }
    if (isPatrolPlannedFlow) markPatrolReportChanged();
    // ล้าง Stage ในเครื่องหลัง Backend ยืนยันการบันทึกรายงานหลักสำเร็จเท่านั้น.
    try {
      await clearPlannedStage(stageKey);
    } catch (error) {
      console.error("[PlannedStage] Main report saved, but local stage cleanup failed", error);
      throw new Error("บันทึกรายงานหลักสำเร็จแล้ว แต่ล้างแบบร่างในเครื่องไม่สำเร็จ กรุณาอย่ากดบันทึกซ้ำและตรวจสอบข้อมูลก่อนเปิดใหม่");
    }
  }

  /**
   * Resolve a real, still-open assignment linked to the historical time record.
   * Never invent an assignment ID, shift ID, or previously verified GPS fix.
   * The daily endpoint is also used by the Checkpoint screen and exposes the
   * assignment's time_record_id, action shift, owner and action window.
   */
  async function resolvePlannedHistoryCheckoutAssignment(
    timeRecordId: number,
    record: TimeRecordResponse,
  ): Promise<Pick<SelectedCheckpoint, "assignmentId" | "unitName" | "shiftId" | "workDate" | "patrolAreaValues">> {
    type HistoryAssignmentRow = {
      assignment_id: number;
      time_record_id?: number | null;
      assignment_status: string;
      unit_name: string;
      action_shift_id?: number | null;
      shift_id?: number | null;
      in_progress_employee_code?: string | null;
      started_by?: string | null;
      can_action?: boolean | null;
      action_disabled_reason?: string | null;
    };

    const workDate = record.work_date;
    if (!workDate || !/^\d{4}-\d{2}-\d{2}$/.test(workDate)) {
      throw new Error("ไม่พบวันที่ปฏิบัติงานของรายการ Check-in เดิม");
    }

    // First search the selected Checkpoint area (if any); then the employee's
    // own area. Both lookups are read-only and cannot create assignments.
    const scopes = checkpointAreaSelection
      ? [{ divisionId: checkpointAreaSelection.divisionId, routeId: checkpointAreaSelection.routeId }, {}]
      : [{}];
    let matchedRows: HistoryAssignmentRow[] = [];

    for (const scope of scopes) {
      const responses = await Promise.allSettled(
        (["day", "night"] as const).map((shiftType) =>
          getDailyCheckpointAssignments({
            workDate,
            shiftType,
            employeeCode: empCode,
            ...scope,
          }),
        ),
      );
      const candidates = responses.flatMap((response) =>
        response.status === "fulfilled"
          ? (response.value as HistoryAssignmentRow[])
          : [],
      );
      const byAssignmentId = new Map<number, HistoryAssignmentRow>();
      for (const row of candidates) {
        if (row.time_record_id === timeRecordId &&
            Number.isSafeInteger(row.assignment_id) && row.assignment_id > 0) {
          byAssignmentId.set(row.assignment_id, row);
        }
      }
      matchedRows = Array.from(byAssignmentId.values());
      if (matchedRows.length) break;
    }

    if (matchedRows.length !== 1) {
      throw new Error(
        "ไม่สามารถยืนยัน Assignment ของ Check-in เดิมได้ กรุณากลับไปตารางงานสายตรวจและเลือกงานที่อยู่ระหว่างการเข้าตรวจเพื่อออกงาน",
      );
    }

    const assignment = matchedRows[0];
    if (assignment.assignment_status !== "in_progress") {
      throw new Error("Assignment นี้ไม่ได้อยู่ระหว่างการเข้าตรวจ กรุณาโหลดตารางงานใหม่");
    }
    const assignedTo = assignment.in_progress_employee_code ?? assignment.started_by;
    if (assignedTo && assignedTo !== empCode) {
      throw new Error("ไม่สามารถออกงานแทนพนักงานที่ถือ Assignment นี้ได้");
    }
    if (assignment.can_action === false) {
      throw new Error(assignment.action_disabled_reason || "ขณะนี้ยังไม่สามารถออกงานในช่วงเวลานี้ได้");
    }

    const recordedShiftId =
      "shift_id" in record && typeof record.shift_id === "number"
        ? record.shift_id
        : null;
    const shiftId = assignment.action_shift_id ?? recordedShiftId ?? assignment.shift_id;
    if (!Number.isSafeInteger(shiftId) || !shiftId || shiftId <= 0 ||
        !assignment.unit_name?.trim()) {
      throw new Error("ข้อมูลหน่วยงานหรือผลัดสายตรวจเดิมไม่สมบูรณ์ กรุณากลับไปตารางงานสายตรวจ");
    }
    if (recordedShiftId !== null && recordedShiftId !== shiftId) {
      throw new Error("ผลัดสายตรวจของ Assignment ไม่ตรงกับ Check-in เดิม");
    }

    // Verify server-side association and that the check-in is still open.
    const openRecord = await timeRecordService.getOpenCheckpointTimeRecordByEmployeeCode(
      empCode,
      assignment.assignment_id,
    );
    if (!openRecord || openRecord.time_record_id !== timeRecordId ||
        !openRecord.checkin || openRecord.checkout) {
      throw new Error("ไม่พบ Check-in ค้างของ Assignment นี้ หรือมีการออกงานไปแล้ว");
    }

    return {
      assignmentId: assignment.assignment_id,
      unitName: assignment.unit_name,
      shiftId,
      workDate,
      // Historical report rows do not contain a verified patrol-area trail.
      patrolAreaValues: [],
    };
  }

  async function savePlannedReportAndCheckout(
    draft: OnPlanReportDraft,
    changes?: Omit<PlannedWorkReportDraftPatch, "guardDutyShift" | "updated_by"> | null,
  ): Promise<void> {
    const historyItem = selectedPlannedHistoryItem;
    if (historyItem && historyItem.status !== "in_progress") {
      throw new Error("รายการนี้ตรวจเสร็จแล้ว ไม่สามารถออกงานซ้ำได้");
    }
    if (!historyItem && !selectedCheckpoint) {
      throw new Error("กรุณาเปิดรายการที่กำลังเข้าตรวจจากตารางงานก่อนออกงาน");
    }
    const timeRecordId = historyItem?.timeRecordId ?? checkpointCheckedInRecordId;
    if (timeRecordId === null) {
      throw new Error("ไม่พบรายการลงเวลาเข้าที่ยังเปิดอยู่");
    }

    // The historical path must resolve a genuine open assignment first.
    // In either path, GPS is verified afresh before any report save/checkout.
    setIsCheckingPlannedCheckoutLocation(true);
    let verifiedCheckoutLocation: PassedLocation;
    let checkoutAssignment: Pick<SelectedCheckpoint, "assignmentId" | "unitName" | "shiftId" | "workDate" | "patrolAreaValues">;
    try {
      const record = await timeRecordService.getTimeRecordById(timeRecordId);
      if (record.employee_code !== empCode || !record.checkin || record.checkout) {
        throw new Error("รายการนี้ไม่อยู่ในสถานะที่ออกงานได้ กรุณาโหลดรายการใหม่");
      }

      checkoutAssignment = historyItem
        ? await resolvePlannedHistoryCheckoutAssignment(timeRecordId, record)
        : selectedCheckpoint!;

      // Prevent checkout of a different assignment than the selected record.
      if (
        "assignment_id" in record &&
        record.assignment_id != null &&
        record.assignment_id !== checkoutAssignment.assignmentId
      ) {
        throw new Error("รายการลงเวลาไม่ตรงกับหน่วยงานที่เลือกจากตารางงานสายตรวจ");
      }

      verifiedCheckoutLocation = await verifyPlannedCheckoutLocation(
        checkoutAssignment.assignmentId,
        checkoutAssignment.unitName,
      );
    } catch (error) {
      if (error instanceof PlannedCheckoutOutOfAreaError) {
        setOutOfAreaModalOpen(true);
        return;
      }
      throw error;
    } finally {
      setIsCheckingPlannedCheckoutLocation(false);
    }

    await savePlannedReportDraft(draft, changes);
    goFaceVerify("out", {
      assignmentId: checkoutAssignment.assignmentId,
      unitName: checkoutAssignment.unitName,
      passedLocation: verifiedCheckoutLocation,
      patrolAreaValues: checkoutAssignment.patrolAreaValues,
      shiftId: checkoutAssignment.shiftId,
      workDate: checkoutAssignment.workDate,
    });
  }

  async function changePlannedReportGuardShift(
    from: GuardDutyShift,
    to: GuardDutyShift,
  ): Promise<void> {
    const timeRecordId =
      selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId;
    if (!Number.isSafeInteger(timeRecordId) || timeRecordId === null || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id สำหรับแก้ผลัด รปภ.");
    }
    const report = await workReportService.changePlannedReportGuardShift(timeRecordId, {
      expected_guard_duty_shift: from,
      guard_duty_shift: to,
      updated_by: empCode,
    });
    if (report.time_record_id !== timeRecordId || report.report_type !== "planned" ||
        !report.is_active || report.mark_flag) {
      throw new Error("Backend คืนรายงานตามแผนที่ไม่ตรงกับรายการลงเวลาปัจจุบัน");
    }
    if (isPatrolPlannedFlow) markPatrolReportChanged();
  }

  // ============================================================
  // Supplemental inspection (เสริม/ซ่อม) — existing unplanned report
  // ============================================================
  function requireSupplementalTimeRecordId(): number {
    const timeRecordId = selectedWorkRecordTimeRecordId;
    if (timeRecordId === null || !Number.isSafeInteger(timeRecordId) || timeRecordId <= 0) {
      throw new Error("ไม่พบ time_record_id สำหรับรายงานเสริม/ซ่อม");
    }
    if (!/^\d{6}$/.test(empCode)) {
      throw new Error("ไม่พบรหัสพนักงาน กรุณาเข้าสู่ระบบใหม่");
    }
    if (patrolOutsideReport && patrolOutsideReport.timeRecordId !== timeRecordId) {
      throw new Error("รายการลงเวลาไม่ตรงกับรายงานที่เลือก");
    }
    return timeRecordId;
  }

  function openSupplementalReport() {
    // WorkRecordReport must resolve unsaved changes before calling this callback.
    // Keep its selected location and time record for the return navigation.
    requireSupplementalTimeRecordId();
    push("supplementalReport");
  }

  async function loadSavedSupplementalGuardShift(): Promise<GuardDutyShift | null> {
    return workReportPlannedLookupService.getSupplementalSavedShift(
      requireSupplementalTimeRecordId(), empCode,
    );
  }

  async function loadSupplementalReportFormData(
    guardDutyShift: GuardDutyShift,
  ): Promise<PlanReportLoadResult> {
    return workReportPlannedLookupService.getSupplementalFormData({
      time_record_id: requireSupplementalTimeRecordId(),
      guard_duty_shift: guardDutyShift,
    }, empCode);
  }

  type SupplementalHeader = Awaited<
    ReturnType<typeof workReportService.getSupplementalReportByTimeRecordId>
  >;

  function validateSupplementalHeader(report: SupplementalHeader, timeRecordId: number): void {
    if (report.time_record_id !== timeRecordId || report.report_type !== "unplanned" ||
        !Number.isSafeInteger(report.work_report_id) || report.work_report_id <= 0 ||
        !report.document_no?.trim()) {
      throw new Error("หัวรายงานเสริม/ซ่อมไม่ตรงกับรายการลงเวลานอกแผนปัจจุบัน");
    }
    if (report.report_status !== "active" || !report.is_active || report.mark_flag) {
      throw new Error("รายงานนอกแผนถูกยกเลิกหรือไม่พร้อมแก้ไข");
    }
    if (patrolOutsideReport && patrolOutsideReport.workReportId !== report.work_report_id) {
      throw new Error("หัวรายงานไม่ตรงกับรายงานนอกแผนที่เลือก");
    }
  }

  async function prepareSupplementalReport(
    params: PreparePlannedReportParams,
  ): Promise<PlannedReportPrepared> {
    const timeRecordId = requireSupplementalTimeRecordId();
    if (params.draft.guardDutyShift !== params.guardDutyShift ||
        !["A", "B", "C"].includes(params.case)) {
      throw new Error("ผลัด รปภ. หรือสถานะการโหลดรายงานเสริม/ซ่อมไม่ถูกต้อง");
    }
    // Both endpoints only validate the existing unplanned header.
    // No new document_no, report, time_record, or checkpoint assignment.
    const report = params.case === "A"
      ? await workReportService.getSupplementalReportByTimeRecordId(timeRecordId, empCode)
      : await workReportService.ensureSupplementalReportByTimeRecordId(timeRecordId, empCode);
    validateSupplementalHeader(report, timeRecordId);
    return { documentNo: report.document_no!.trim() };
  }

  async function loadSupplementalSiteDrafts(
    guardDutyShift: GuardDutyShift,
  ): Promise<PersistedSiteDraft | null> {
    const key = plannedStageKey(requireSupplementalTimeRecordId(), empCode, guardDutyShift, "supplemental");
    const local = await readPlannedStage(key);
    if (local && (local.draft.guardDutyShift !== guardDutyShift ||
        !Array.isArray(local.stagedSiteIds) ||
        !Number.isSafeInteger(local.revision) || local.revision < 1)) {
      throw new Error("ข้อมูลแบบร่างเสริม/ซ่อมในเครื่องไม่ตรงกับผลัดปัจจุบัน");
    }
    return local ? { ...local, draft: normalizePlannedPersonnelCodes(local.draft) } : null;
  }

  async function saveSupplementalSiteDraft(
    draft: OnPlanReportDraft,
    siteId: string,
    expectedRevision: number,
  ): Promise<PersistedSiteDraft> {
    const timeRecordId = requireSupplementalTimeRecordId();
    if (!draft.guardDutyShift || !draft.sections["2"].some((site) => site.id === siteId)) {
      throw new Error("ไม่พบผลัดหรือจุดรักษาการณ์ที่ต้องการบันทึกแบบร่าง");
    }
    if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 0) {
      throw new Error("Revision ของแบบร่างจุดรักษาการณ์ไม่ถูกต้อง");
    }
    const key = plannedStageKey(timeRecordId, empCode, draft.guardDutyShift, "supplemental");
    return writePlannedStage(key, draft, siteId, expectedRevision);
  }

  async function discardSupplementalSiteDrafts(guardDutyShift: GuardDutyShift): Promise<void> {
    const key = plannedStageKey(requireSupplementalTimeRecordId(), empCode, guardDutyShift, "supplemental");
    await clearPlannedStage(key);
  }

  async function saveSupplementalReportDraft(
    draft: OnPlanReportDraft,
    changes?: Omit<PlannedWorkReportDraftPatch, "guardDutyShift" | "updated_by"> | null,
  ): Promise<void> {
    const timeRecordId = requireSupplementalTimeRecordId();
    if (!draft.guardDutyShift) {
      throw new Error("กรุณาเลือกผลัด รปภ. ก่อนบันทึกรายงาน");
    }
    assertPlannedPersonnelCodes(draft);
    const stageKey = plannedStageKey(timeRecordId, empCode, draft.guardDutyShift, "supplemental");
    if (changes === null) {
      await clearPlannedStage(stageKey);
      return;
    }
    // Capture the existing header to verify that saving preserves the report ID
    // and document number. The backend writes sections and activity atomically.
    const existing = await workReportService.getSupplementalReportByTimeRecordId(timeRecordId, empCode);
    validateSupplementalHeader(existing, timeRecordId);
    const report = changes === undefined
      ? await workReportService.saveSupplementalReportDraft(timeRecordId, {
          ...draft,
          guardDutyShift: draft.guardDutyShift,
          updated_by: empCode,
        }, empCode)
      : await workReportService.patchSupplementalReportDraft(timeRecordId, {
          ...changes,
          guardDutyShift: draft.guardDutyShift,
          updated_by: empCode,
        }, empCode);
    validateSupplementalHeader(report, timeRecordId);
    if (report.work_report_id !== existing.work_report_id || report.document_no !== existing.document_no) {
      throw new Error("Backend คืนหัวรายงานเสริม/ซ่อมไม่ตรงกับหัวรายงานเดิม กรุณาตรวจสอบก่อนบันทึกซ้ำ");
    }
    if (patrolOutsideReport && stack.includes("patrolReport")) markPatrolReportChanged();
    try {
      // Only clear this supplemental stage after a confirmed save.
      await clearPlannedStage(stageKey);
    } catch (error) {
      console.error("[SupplementalStage] Main report saved, but local stage cleanup failed", error);
      throw new Error("บันทึกรายงานเสริม/ซ่อมสำเร็จแล้ว แต่ล้างแบบร่างในเครื่องไม่สำเร็จ กรุณาอย่ากดบันทึกซ้ำและตรวจสอบข้อมูลก่อนเปิดใหม่");
    }
    try {
      await loadAttendanceHistory(attendanceHistoryDate);
      localStorage.setItem(APP_ATTENDANCE_HISTORY_SYNC_KEY, String(Date.now()));
    } catch (error) {
      console.error("[SupplementalReport] History refresh failed after save", error);
    }
  }

  async function changeSupplementalReportGuardShift(
    from: GuardDutyShift,
    to: GuardDutyShift,
  ): Promise<void> {
    const timeRecordId = requireSupplementalTimeRecordId();
    if (patrolOutsideReport) {
      const existing = await workReportService.getSupplementalReportByTimeRecordId(timeRecordId, empCode);
      validateSupplementalHeader(existing, timeRecordId);
    }
    const report = await workReportService.changeSupplementalReportGuardShift(timeRecordId, {
      expected_guard_duty_shift: from,
      guard_duty_shift: to,
      updated_by: empCode,
    }, empCode);
    validateSupplementalHeader(report, timeRecordId);
    if (patrolOutsideReport && stack.includes("patrolReport")) markPatrolReportChanged();
  }

  function backToWorkRecordReportAfterSupplemental() {
    // Do not clear selectedWorkRecordTimeRecordId or selectedAttendanceLocation.
    // Remount WorkRecordReport so the saved supplemental activity is reloaded.
    setStack((current) => {
      const index = current.lastIndexOf("workRecordReport");
      return index >= 0 ? current.slice(0, index + 1) : ["locationSelect", "workRecordReport"];
    });
  }

  function backToCheckpointAfterPlanReport() {
    clearCheckpointFlowState();
    setStack((current) => {
      // เมื่อเปิดแก้ไขจากเมนูรายงาน ให้กลับหน้า PatrolReport เดิม
      // ไม่พากลับ Checkpoint เหมือนการเข้าตรวจตามปกติ
      if (
        current[current.length - 1] === "recorPlan" &&
        current[current.length - 2] === "patrolReport"
      ) {
        return current.slice(0, -1);
      }

      const checkpointIndex = current.lastIndexOf("checkpoint");
      return checkpointIndex >= 0
        ? current.slice(0, checkpointIndex + 1)
        : ["checkpoint"];
    });
  }

  function returnToPatrolAfterPlannedCheckout(): boolean {
    if (!isPatrolPlannedFlow || punchType !== "out") return false;
    clearCheckpointFlowState();
    setStack((current) => {
      const index = current.lastIndexOf("patrolReport");
      return index >= 0 ? current.slice(0, index + 1) : current;
    });
    return true;
  }

  async function goCheckInOutFromFaceVerify() {
    if (returnToPatrolAfterPlannedCheckout()) return;
    /**
     * Attendance ปกติ:
     * หลังลงเวลาเข้าสำเร็จและกด "ตกลง" ใน SuccessModal
     * ให้กลับหน้า Home ทันที
     *
     * work_report ถูก ensure ไว้แล้วตั้งแต่ Check-in สำเร็จ
     * เพื่อให้ document_no ถูกสร้างตั้งแต่เริ่มเข้างาน
     */
    if (!selectedCheckpoint && punchType === "in") {
      goHomeAfterAttendanceCheckout();
      return;
    }
    /**
     * กรณีเมนู "ลงเวลา เข้า-ออกงาน" ปกติ
     * หลังออกงานสำเร็จและกดตกลงใน SuccessModal
     * ให้กลับหน้า Home ไม่กลับหน้า CheckInOut
     */
    if (!selectedCheckpoint && punchType === "out") {
      goHomeAfterAttendanceCheckout();
      return;
    }
    if (await goToRecorPlanAfterCheckpointCheckIn()) return;
    setStack((s) => {
      const prev = s[s.length - 2];
      if (prev === "checkInOut") return s.slice(0, -1);
      return [...s.slice(0, -1), "checkInOut"];
    });
  }
  async function goCheckpointFromFaceVerify() {
    if (returnToPatrolAfterPlannedCheckout()) return;
    if (await goToRecorPlanAfterCheckpointCheckIn()) return;
    /**
     * กรณี Checkpoint / ตารางงานสายตรวจ
     * หลังบันทึก time_record สำเร็จและกดตกลงใน SuccessModal:
     * - ล้าง selectedCheckpoint
     * - ล้าง open record / เวลาเข้า / เวลาออก
     * - reset punchType
     * - กลับหน้า Checkpoint เพื่อโหลดสถานะใหม่
     */
    clearCheckpointFlowState();
    setStack((s) => {
      const checkpointIndex = s.lastIndexOf("checkpoint");
      if (checkpointIndex >= 0) {
        return s.slice(0, checkpointIndex + 1);
      }
      return [...s.slice(0, -1), "checkpoint"];
    });
  }
  const isCheckpointCheckout = selectedCheckpoint?.mode === "checkout";
  const checkInOutMode = selectedCheckpoint ? "checkpoint" : "attendance";
  const checkInOutWorkDate = selectedCheckpoint
    ? selectedCheckpoint.workDate ?? null
    : attendanceTimeContext?.workDate ?? null;
  return (
    <>
      {route === "login" && <Login onLoginSuccess={handleLoginSuccess} />}
      {route === "home" && (
        <Home
          empCode={empCode}
          displayName={displayName}
          fieldName={patrolArea.fieldName}
          divisionName={patrolArea.divisionName}
          routeName={patrolArea.routeName}
          onPatrolAreaLoaded={handlePatrolAreaLoaded}
          onLogout={onLogout}
          onGoCheckInOut={() => {
            void goDirectCheckInOut();
          }}
          onGoCheckpoint={() => {
            void goCheckpoint();
          }}
          onGoOrganizationInfo={goPatrolAreaInfo}
          onGoPatrolReport={goPatrolReport}
          onGoInspectionQualityStats={() => push("inspectionSummary")}
          onGoLeaveShifts={goShifts}
          onGoFaceProfiles={goFaceProfiles}
        />
      )}
      {route === "inspectionSummary" && <InspectionSummary onBack={back} />}
      {route === "locationSelect" && (
        <LocationSelect
          empCode={empCode}
          displayName={displayName}
          locations={attendanceLocations.map((location) => ({
            locationId: location.location_id,
            contractCode: location.contract_code ?? null,
            locationName: location.location_name,
            hasOpenRecord: location.has_open_record,
          }))}
          busyLocationId={busyAttendanceLocationId}
          historyDate={attendanceHistoryDate}
          historyItems={attendanceHistoryItems}
          onHistoryDateChange={setAttendanceHistoryDate}
          onSelectLocation={(selection) => {
            void handleAttendanceLocationSelect(selection);
          }}
          onOpenHistory={(item) => {
            void openAttendanceHistoryMap(item);
          }}
          onEditHistory={(item) => {
            void openAttendanceHistoryItem(item);
          }}
          onDeleteHistory={(item) => {
            void cancelAttendanceHistoryItem(item);
          }}
          onBack={() => {
            clearAttendanceLocationState();
            back();
          }}
        />
      )}
      {route === "workRecordReport" &&
        !isRestoringWorkReport && selectedWorkRecordTimeRecordId !== null && (
          <WorkRecordReport
            key={`work-report-${selectedWorkRecordTimeRecordId}-${patrolOutsideReport ? "patrol" : "attendance"}`}
            empCode={empCode}
            displayName={displayName}
            unitCode={patrolOutsideReport ? patrolOutsideReport.contractCode : selectedAttendanceLocation?.contractCode ?? null}
            unitName={patrolOutsideReport ? patrolOutsideReport.locationName : selectedAttendanceLocation?.locationName ?? null}
            existingWorkReportId={patrolOutsideReport?.workReportId ?? null}
            routeLabel={null}
            employeePosition={authEmployee?.position_name ?? null}
            timeRecordId={selectedWorkRecordTimeRecordId}
            isCheckoutFlow={false}
            onOpenSupplementalInspection={openSupplementalReport}
            onSaved={async () => {
              if (patrolOutsideReport && stack.includes("patrolReport")) markPatrolReportChanged();
              /**
               * บันทึกรายงานสำเร็จ:
               * - โหลดสถานะล่าสุดในแท็บปัจจุบัน
               * - แจ้งแท็บอื่นให้โหลดสถานะจาก Server ใหม่
               *
               * เช่น รายการที่เคย cancelled เมื่อแก้ไขและบันทึกใหม่
               * แท็บอื่นจะเปลี่ยนจาก "ยกเลิกบันทึกรายงาน"
               * เป็นสถานะล่าสุด เช่น "ดำเนินการเรียบร้อย"
               */
              await loadAttendanceHistory(attendanceHistoryDate);

              localStorage.setItem(
                APP_ATTENDANCE_HISTORY_SYNC_KEY,
                String(Date.now()),
              );
            }}
            onBack={() => {
              clearWorkReportRestoreContext();
              if (!patrolOutsideReport) void loadAttendanceHistory(attendanceHistoryDate);
              setPatrolOutsideReport(null);
              setSelectedWorkRecordTimeRecordId(null);
              back();
            }}
          />
        )}
      {route === "supplementalReport" &&
        selectedWorkRecordTimeRecordId !== null && (
          <RecorPlan
            key={`supplemental-${selectedWorkRecordTimeRecordId}-${empCode}`}
            reportMode="supplemental"
            empCode={empCode}
            displayName={displayName}
            unitCode={patrolOutsideReport ? patrolOutsideReport.contractCode : selectedAttendanceLocation?.contractCode ?? null}
            unitName={patrolOutsideReport ? patrolOutsideReport.locationName : selectedAttendanceLocation?.locationName ?? null}
            routeLabel={null}
            onLoadReportData={loadSupplementalReportFormData}
            onLoadSavedShift={loadSavedSupplementalGuardShift}
            onPrepareReport={prepareSupplementalReport}
            onLoadSiteDrafts={loadSupplementalSiteDrafts}
            onSaveSiteDraft={saveSupplementalSiteDraft}
            onDiscardSiteDrafts={discardSupplementalSiteDrafts}
            onSave={saveSupplementalReportDraft}
            onChangeGuardShift={changeSupplementalReportGuardShift}
            onBack={backToWorkRecordReportAfterSupplemental}
          />
        )}
      {route === "recorPlan" &&
        (selectedCheckpoint !== null || selectedPlannedHistoryItem !== null) &&
        (selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId) !== null && (
          <RecorPlan
            key={`${selectedPlannedHistoryItem ? "history" : "checkin"}-${
              selectedPlannedHistoryItem?.timeRecordId ?? checkpointCheckedInRecordId
            }`}
            empCode={empCode}
            displayName={displayName}
            unitName={selectedPlannedHistoryItem?.locationName ?? selectedCheckpoint?.unitName ?? null}
            routeLabel={selectedPlannedHistoryItem
              ? null // ประวัติไม่ควรนำเขต/เส้นทางปัจจุบันมาแสดงเป็นข้อมูลเดิม
              : selectedCheckpoint?.patrolAreaValues.join(" ") ?? null}
            onLoadReportData={loadPlannedReportFormData}
            onLoadSavedShift={loadSavedPlannedGuardShift}
            onPrepareReport={preparePlannedReport}
            onLoadSiteDrafts={loadPlannedSiteDrafts}
            onSaveSiteDraft={savePlannedSiteDraft}
            onDiscardSiteDrafts={discardPlannedSiteDrafts}
            onSave={savePlannedReportDraft}
            onReturnToCheckpointAfterSave={
              selectedPlannedHistoryItem?.status === "completed"
                ? backToCheckpointAfterPlanReport
                : undefined
            }
            onSaveAndCheckout={
              !selectedPlannedHistoryItem || selectedPlannedHistoryItem.status === "in_progress"
                ? savePlannedReportAndCheckout
                : undefined
            }
            onChangeGuardShift={changePlannedReportGuardShift}
            onBack={backToCheckpointAfterPlanReport}
          />
        )}
      {route === "patrolAreaInfo" && (
        <PatrolAreaInfoPage
          empCode={empCode}
          displayName={displayName}
          onOutsidePlanCheckInOut={() => {
            void goDirectCheckInOut();
          }}
          onBack={back}
        />
      )}
      {route === "checkpoint" && (
        <Checkpoint
          empCode={empCode}
          displayName={displayName}
          regionLabel={patrolArea.fieldName || null}
          districtLabel={patrolArea.divisionName || null}
          routeLabel={patrolArea.routeName || null}
          restoreDivisionId={checkpointAreaSelection?.divisionId ?? null}
          restoreRouteId={checkpointAreaSelection?.routeId ?? null}
          onPatrolAreaChange={(divisionId, routeId) => {
            setCheckpointAreaSelection({
              divisionId,
              routeId,
            });
          }}
          onBack={back}
          onEditPlannedHistory={(item) => {
            void openPlannedReportFromHistory(item).catch((error) => {
              console.error("[App] OPEN PLANNED HISTORY ERROR", error);
              alert(error instanceof Error
                ? error.message
                : "ไม่สามารถเปิดรายงานตามแผนจากประวัติได้");
            });
          }}
          onGoCheckInOut={(payload) => {
            void goCheckInOut(payload).catch((error) => {
              console.error("[App] GO CHECKINOUT ERROR FROM CHECKPOINT", {
                payload,
                error,
              });
              alert(
                error instanceof Error
                  ? error.message
                  : "ไม่สามารถไปหน้าลงเวลาเข้า-ออกงานได้ กรุณาลองใหม่อีกครั้ง",
              );
            });
          }}
        />
      )}
      {route === "checkInOut" && (
        <CheckInOut
          empCode={empCode}
          displayName={displayName}
          fieldName={patrolArea.fieldName}
          divisionName={patrolArea.divisionName}
          routeName={patrolArea.routeName}
          mode={checkInOutMode}
          workDate={checkInOutWorkDate}
          assignmentId={selectedCheckpoint?.assignmentId ?? null}
          unitName={
            selectedCheckpoint?.unitName ??
            (selectedAttendanceLocation
              ? [
                  selectedAttendanceLocation.contractCode,
                  selectedAttendanceLocation.locationName,
                ].filter(Boolean).join("-")
              : null)
          }
          passedLocation={selectedCheckpoint?.passedLocation ?? null}
          patrolAreaValues={selectedCheckpoint?.patrolAreaValues ?? null}
          shiftId={selectedCheckpoint?.shiftId ?? null}
          lastInAt={
            selectedCheckpoint
              ? isCheckpointCheckout
                ? lastInAt
                : null
              : lastInAt
          }
          lastOutAt={
            selectedCheckpoint
              ? isCheckpointCheckout
                ? lastOutAt
                : null
              : lastOutAt
          }
          onBack={back}
          onGoHome={goHomeAfterAttendanceCheckout}
          onCheckIn={(payload) => {
            if (payload.mode === "attendance") {
              goAttendanceFaceVerify("in", payload);
              return;
            }
            goFaceVerify("in", payload);
          }}
          onCheckOut={async (payload) => {
            if (payload.mode === "attendance") {
              await goAttendanceCheckOutFaceVerify(payload);
              return;
            }
            goFaceVerify("out", payload);
          }}
        />
      )}
      {(route === "patrolReport" || isPatrolPlannedFlow ||
        (patrolOutsideReport !== null && stack.includes("patrolReport") &&
          (route === "workRecordReport" || route === "supplementalReport"))) && (
        <div style={{ display: route === "patrolReport" ? "contents" : "none" }}>
          <PatrolReportPage
            isActive={route === "patrolReport"}
            refreshVersion={patrolReportRefreshVersion}
            onBack={back}
            onEditOutsidePlanReport={(item) => {
              void openPatrolOutsideReport(item).catch((error) => {
                console.error("[App] OPEN OUTSIDE PLAN REPORT FROM PATROL ERROR", error);
                alert(error instanceof Error ? error.message : "ไม่สามารถเปิดรายงานติดตาม/มอบหมายเดิมได้");
              });
            }}
            onEditPlannedReport={(item) => {
              void (async () => {
                // /reports/patrol อาจไม่มี work_report_id ในรายการ
                // โหลดหัวรายงานจริงโดย time_record_id; ห้ามใช้ row.id ทดแทน
                const report = await workReportService.getPlannedWorkReportByTimeRecordId(
                  item.timeRecordId,
                );
                if (
                  report.report_type !== "planned" ||
                  report.time_record_id !== item.timeRecordId ||
                  !Number.isSafeInteger(report.work_report_id) ||
                  report.work_report_id <= 0
                ) {
                  throw new Error("ไม่พบรายงานตามแผนที่ตรงกับรายการที่เลือก");
                }
                if (
                  item.workReportId !== null &&
                  item.workReportId !== report.work_report_id
                ) {
                  throw new Error("รหัสรายงานที่เลือกไม่ตรงกับรายงานใน Backend");
                }
                await openPlannedReportFromHistory({
                  ...item,
                  workReportId: report.work_report_id,
                  documentNo: report.document_no ?? item.documentNo,
                }, "patrolReport");
              })().catch((error) => {
                console.error("[App] OPEN PLANNED REPORT FROM PATROL ERROR", error);
                alert(error instanceof Error
                  ? error.message
                  : "ไม่สามารถเปิดรายงานตามแผนเดิมได้");
              });
            }}
          />
        </div>
      )}
      {route === "attendanceFaceVerify" && (
        <AttendanceFaceVerify
          empCode={empCode}
          displayName={displayName}
          fieldName={patrolArea.fieldName}
          divisionName={patrolArea.divisionName}
          routeName={patrolArea.routeName}
          punchType={punchType}
          onBack={back}
          onVerifyFace={onVerifyFaceOnly}
          onConfirm={onAttendanceFaceConfirm}
          onGoCheckInOut={goCheckInOutFromFaceVerify}
        />
      )}
      {route === "faceVerify" && (
        <FaceVerify
          empCode={empCode}
          displayName={displayName}
          assignmentId={selectedCheckpoint?.assignmentId ?? null}
          unitName={selectedCheckpoint?.unitName ?? null}
          passedLocation={selectedCheckpoint?.passedLocation ?? null}
          patrolAreaValues={selectedCheckpoint?.patrolAreaValues ?? null}
          punchType={punchType}
          onBack={back}
          onVerifyFace={onVerifyFaceOnly}
          onConfirm={onFaceConfirm}
          onGoCheckInOut={goCheckInOutFromFaceVerify}
          onGoCheckpoint={goCheckpointFromFaceVerify}
        />
      )}
      {route === "shifts" && <Shifts onBack={back} currentUserCode={empCode} />}
      {route === "faceProfiles" && (
        <FaceProfiles currentUserCode={empCode} onBack={back} />
      )}
      {route === "dashboard" && (
        <Dashboard empCode={empCode} onLogout={onLogout} />
      )}
      <LoadingModal
        isOpen={isRestoringWorkReport}
        message="กำลังโหลดรายงานเดิม..."
      />
      <LoadingModal
        isOpen={isCheckingAttendanceLocation || isCheckingPlannedCheckoutLocation}
        message="กำลังตรวจสอบตำแหน่ง..."
      />
      <OutOfAreaModal
        open={outOfAreaModalOpen}
        onClose={() => setOutOfAreaModalOpen(false)}
      />
      <PatrolAreaInfoModal
        open={historyMapOpen}
        location={historyMapLocation}
        loading={historyMapLoading}
        errorMessage={historyMapError}
        onUpdateDetails={updateAttendanceHistoryMapDetails}
        onClose={closeAttendanceHistoryMap}
      />
    </>
  );
}
