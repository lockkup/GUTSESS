import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import Header from "@/layout/Header";
import LoadingModal from "@/components/LoadingModal";
import WorkReportSuccessModal from "@/components/RecordReport/WorkReportSuccessModal";
import PlanSiteModal from "@/components/RecorPlan/PlanSiteModal";
import type { PlanSiteModalValue } from "@/components/RecorPlan/PlanSiteModal";
import PlanDetailModal from "@/components/RecorPlan/PlanDetailModal";
import PlanItemModal from "@/components/RecorPlan/PlanItemModal";
import PlanManpowerModal from "@/components/RecorPlan/PlanManpowerModal";
import type { PlanManpowerModalValue } from "@/components/RecorPlan/PlanManpowerModal";
import PlanSiteDetailModal from "@/components/RecorPlan/PlanSiteDetailModal";
import PlanShiftChangeModal from "@/components/RecorPlan/PlanShiftChangeModal";
import PlanSaveWarningModal from "@/components/RecorPlan/PlanSaveWarningModal";
import PlannedValidationModal from "@/components/RecorPlan/PlannedValidationModal";
import RequiredGuardPhotoModal, { type MissingGuardPhotoIssue } from "@/components/RecorPlan/RequiredGuardPhotoModal";
import UnsavedChangesModal from "@/components/RecordReport/UnsavedChangesModal";
import type { SiteAccessPermission } from "@/components/RecorPlan/PlanSiteDetailModal";
import { TbCamera, TbCameraOff } from "react-icons/tb";
import { FaPersonWalking } from "react-icons/fa6";
import type { PlanDetailModalValue, PlanEmployeeSearchResult } from "@/components/RecorPlan/PlanDetailModal";
import styles from "./RecorPlan.module.css";
import { workReportService } from "@/services/workReport.service";
import {
  assertPlannedPersonnelCodes,
  getPlannedPersonnelCode,
  replacePlannedPersonnelCode,
} from "@/services/workReportPlannedLookup.service";
import type { WorkReportPersonnelPositionResponse } from "@/services/workReport.service";

type SectionNo = "2" | "3" | "4" | "5" | "6" | "7";
type DetailNo = "appearance" | "staffing";
type GroupNo = SectionNo | DetailNo;
type SectionId = "1" | SectionNo;
type ReportRow = {
  id: string;
  text: string;
  // ข้อมูลจาก PlanDetailModal — ยังคง text เพื่อรองรับข้อมูลรายการเดิม
  detail?: string;
  staffName?: string;
  personnelCode?: string;
  appearanceIssue?: string;
  namePrefix?: string;
  position?: string;
  imageDataUrl?: string | null;
};

type EditorState =
  | { kind: "item"; sectionNo: SectionNo; rowId: string | null }
  | { kind: "detail"; detailType: DetailNo; siteId: string; rowId: string | null };
type SiteDetails = Record<DetailNo, ReportRow[]>;
// หัวข้อ 1 ใช้ตำแหน่งจาก Master; ข้อมูลเดิมยังรองรับรหัสตำแหน่งเป็น NULL
// รองรับ id ชั่วคราวจากฟอร์มและ id จริงที่ Backend คืนมา
type HeadcountRow = {
  id?: string;
  personnel_position_id?: number | null;
  position: string;
  total: number;
  absent: number;
  unit?: string;
};
export type GuardDutyShift = "day" | "night";

export type OnPlanReportDraft = {
  headcounts: HeadcountRow[];
  headcountNote: string;
  guardDutyShift?: GuardDutyShift;
  siteAccessPermissions?: Record<string, SiteAccessPermission>;
  sections: Record<SectionNo, ReportRow[]>;
  siteDetails: Record<string, SiteDetails>;
};

type PlannedReportChanges = {
  headcounts?: OnPlanReportDraft["headcounts"];
  headcountNote?: string;
  sections?: Partial<OnPlanReportDraft["sections"]>;
  siteDetails?: OnPlanReportDraft["siteDetails"];
  siteAccessPermissions?: Record<string, SiteAccessPermission | null>;
};

/** ข้อมูลข้อความเดิมเฉพาะหัวข้อ 1 และ 2 ที่ได้จาก Backend */
export type PreviousPlanReportData = {
  headcounts?: HeadcountRow[];
  headcountNote?: string;
  sections?: Partial<Pick<OnPlanReportDraft["sections"], "2">>;
  siteDetails?: OnPlanReportDraft["siteDetails"];
  siteAccessPermissions?: OnPlanReportDraft["siteAccessPermissions"];
};

/** ข้อมูลบันทึกล่าสุดจาก Backend ของหน่วยงานและผลัด รปภ. ที่เลือก */
export type PlannedLastSaved = {
  saved_at: string; // ISO 8601; Backend ควรส่ง timezone +07:00
  saved_by_code: string;
  saved_by_name: string | null;
};

/**
 * A = รายงานปัจจุบัน, B = รายงานก่อนหน้าล่าสุด, C = ไม่มีรายงาน
 * last_saved: null หมายถึงไม่มีประวัติ, undefined หมายถึง API ยังไม่ส่งข้อมูลนี้
 */
export type PlanReportLoadResult =
  | { case: "A"; report: OnPlanReportDraft; last_saved?: PlannedLastSaved | null }
  | { case: "B"; report: PreviousPlanReportData; last_saved?: PlannedLastSaved | null }
  | { case: "C"; headcounts: HeadcountRow[]; last_saved?: null };

/** Callback result: the backend has confirmed a stored planned-report header. */
export type PlannedReportPrepared = {
  documentNo: string;
  /** ใช้เมื่อ Backend บันทึกข้อมูลต้นแบบแล้วและคืน ID ของรายการใหม่ */
  persistedDraft?: OnPlanReportDraft;
};

/** Payload sent after the read-only A/B/C lookup succeeds. */
/** Per-site draft stored locally in IndexedDB, separate from the server report. */
export type PersistedSiteDraft = {
  draft: OnPlanReportDraft;
  stagedSiteIds: string[];
  revision: number;
};

export type PreparePlannedReportParams = {
  case: PlanReportLoadResult["case"];
  guardDutyShift: GuardDutyShift;
  draft: OnPlanReportDraft;
};

type Props = {
  /** Reuse the same form; API and local-stage scope are owned by the parent. */
  reportMode?: "planned" | "supplemental";
  empCode: string;
  displayName?: string;
  unitCode?: string | null;
  unitName?: string | null;
  routeLabel?: string | null;
  initialData?: OnPlanReportDraft;
  /** Backend ตรวจ A -> B -> C ตาม time_record_id + ผลัด รปภ. ที่ผู้ใช้เลือก */
  onLoadReportData?: (
    guardDutyShift: GuardDutyShift,
  ) => Promise<PlanReportLoadResult>;
  /** คืนผลัดของรายงานที่บันทึกแล้ว; null หากมีเพียงหัวเอกสาร */
  onLoadSavedShift?: () => Promise<GuardDutyShift | null>;
  /**
   * Optional parent orchestration hook; not an API call inside RecorPlan.
   * Must return a document number already confirmed by Backend.
   * A: read the existing planned report's document number, no creation.
   * B: แสดงข้อมูลเดิมเป็นต้นแบบ โดยยังไม่บังคับให้บันทึกรายการใหม่ในขั้นโหลด
   * C: ใช้หัวรายงานที่เตรียมไว้และเริ่มรายการกำลังพลว่าง
   * Planned mode uses the planned header; supplemental mode uses the existing
   * unplanned header through its dedicated supplemental API. Never create a
   * second header for the same time_record_id.
   */
  onPrepareReport?: (
    params: PreparePlannedReportParams,
  ) => Promise<PlannedReportPrepared>;
  /** เชื่อม API ค้นหาพนักงานจากหน้าที่เรียก RecorPlan (ถ้ามี) */
  onSearchEmployee?: (personnelCode: string) => Promise<PlanEmployeeSearchResult | null>;
  onBack: () => void;
  /** Restore section-2 stage drafts from IndexedDB on this browser after A/B/C lookup. */
  onLoadSiteDrafts?: (shift: GuardDutyShift) => Promise<PersistedSiteDraft | null>;
  /** Store only the selected site in IndexedDB; do not submit the main report. */
  onSaveSiteDraft?: (
    draft: OnPlanReportDraft,
    siteId: string,
    expectedRevision: number,
  ) => Promise<PersistedSiteDraft>;
  /** Discard only this report/shift's IndexedDB site stages when leaving without saving. */
  onDiscardSiteDrafts?: (shift: GuardDutyShift) => Promise<void>;
  onSave?: (draft: OnPlanReportDraft, changes?: PlannedReportChanges | null) => void | Promise<void>;
  /** Return to the Checkpoint table after acknowledging a successful main-form save. */
  onReturnToCheckpointAfterSave?: () => void;
  onSaveAndCheckout?: (draft: OnPlanReportDraft, changes?: PlannedReportChanges | null) => void | Promise<void>;
  /** ใช้เฉพาะการแก้ผลัดที่บันทึกผิด ไม่ใช้ในการสลับดูรายงานคนละผลัด */
  onChangeGuardShift?: (from: GuardDutyShift, to: GuardDutyShift) => Promise<void>;
};

/** สร้างฟอร์มว่างก่อนผู้ใช้เลือกผลัดและโหลดข้อมูลจาก Backend */
function createEmptyDraft(guardDutyShift?: GuardDutyShift): OnPlanReportDraft {
  return {
    headcounts: [],
    headcountNote: "",
    guardDutyShift,
    siteAccessPermissions: {},
    sections: { "2": [], "3": [], "4": [], "5": [], "6": [], "7": [] },
    siteDetails: {},
  };
}

/** แถวกำลังพลที่ผู้ใช้สร้างถือเป็นข้อมูล แม้ยอดรวม/ขาดเป็น 0 */
function hasPlannedReportContent(draft: OnPlanReportDraft): boolean {
  return draft.headcounts.length > 0 ||
    draft.headcountNote.trim().length > 0 ||
    Object.values(draft.sections).some((rows) => rows.length > 0) ||
    Object.values(draft.siteDetails).some(
      (details) => details.appearance.length > 0 || details.staffing.length > 0,
    ) ||
    Object.keys(draft.siteAccessPermissions ?? {}).length > 0;
}

/** ตรวจว่ามีภาพถ่ายจริงในรายงานปัจจุบัน (ไม่รับค่าว่าง/placeholder) */
function hasGuardPhoto(imageDataUrl?: string | null): boolean {
  const value = imageDataUrl?.trim();
  return Boolean(value && !["-", "null", "undefined"].includes(value.toLowerCase()));
}

/** ตรวจความครบถ้วนของจุดรักษาการณ์ รวมรูป รปภ. เมื่อเลือกอนุญาตให้ถ่ายภาพ */
function hasIncompleteGuardSite(draft: OnPlanReportDraft, siteId?: string): boolean {
  const sites = siteId
    ? draft.sections["2"].filter((site) => site.id === siteId)
    : draft.sections["2"];

  return sites.some((site) => {
    const permission = draft.siteAccessPermissions?.[site.id];
    const staffing = draft.siteDetails[site.id]?.staffing ?? [];
    return permission == null ||
      !staffing.some((row) => Boolean(row.staffName?.trim() || row.text?.trim())) ||
      (permission === "allow-entry-photo" && staffing.some((row) => !hasGuardPhoto(row.imageDataUrl)));
  });
}

/** ตรวจรูปเฉพาะจุดที่อนุญาตให้ถ่ายภาพ; รูปเดิมของรายงานปัจจุบันนับเป็นรูปที่มีแล้ว */
function findMissingGuardPhotos(
  draft: OnPlanReportDraft,
  siteId?: string,
): MissingGuardPhotoIssue[] {
  return draft.sections["2"].flatMap((site) => {
    if (siteId && site.id !== siteId) return [];
    if (draft.siteAccessPermissions?.[site.id] !== "allow-entry-photo") return [];

    const staffing = draft.siteDetails[site.id]?.staffing ?? [];
    const personnel = staffing.length === 0
      ? ["ยังไม่มีข้อมูล รปภ. สำหรับถ่ายภาพ"]
      : staffing
          .filter((row) => !hasGuardPhoto(row.imageDataUrl))
          .map((row) => row.staffName?.trim() || row.text?.trim() || "รปภ.ไม่ระบุชื่อ");

    return personnel.length > 0
      ? [{ siteName: site.text.trim() || "จุดรักษาการณ์ไม่ระบุชื่อ", personnel }]
      : [];
  });
}

class RequiredGuardPhotoError extends Error {
  constructor() {
    super("กรุณาถ่ายภาพ รปภ. ให้ครบก่อนบันทึกรายงาน");
    this.name = "RequiredGuardPhotoError";
  }
}

/** สร้างแถวกำลังพลจากข้อมูลบันทึก โดยคงรหัสตำแหน่งจาก Master */
function normalizeHeadcounts(rows: HeadcountRow[], copyIds = false): HeadcountRow[] {
  return rows.map((row) => ({
    id: copyIds ? nextRowId() : (row.id || nextRowId()),
    personnel_position_id: row.personnel_position_id ?? null,
    position: row.position,
    total: row.total,
    absent: row.absent,
    unit: row.unit ?? "คน",
  }));
}

/** Case C เริ่มเป็นฟอร์มว่างจริง ไม่สร้างตำแหน่งพื้นฐานอัตโนมัติ */
function buildEmptyCaseDraft(guardDutyShift: GuardDutyShift): OnPlanReportDraft {
  return createEmptyDraft(guardDutyShift);
}

/**
 * นำข้อมูลเดิมมาใช้ใหม่เฉพาะหัวข้อ 1–2
 * ตัด imageDataUrl ทั้งของจุดรักษาการณ์และกำลังพล/รายละเอียดลูกออกเสมอ
 * กรณี B เปลี่ยน id ของรายการทุกระดับ เพื่อไม่อัปเดตรายงานก่อนหน้า
 */
function buildDraftFromPrevious(
  previous: PreviousPlanReportData,
  guardDutyShift: GuardDutyShift,
): OnPlanReportDraft {
  const emptyDraft = createEmptyDraft(guardDutyShift);

  // B: เป็นเพียงต้นแบบของรายงานใหม่ ห้ามใช้ ID ฐานข้อมูลของรายงานเก่า
  const oldToNewSiteId = new Map<string, string>();
  const sites = (previous.sections?.["2"] ?? []).map((row) => {
    const newId = nextRowId();
    oldToNewSiteId.set(row.id, newId);
    return { ...row, id: newId, imageDataUrl: null };
  });
  const siteDetails: Record<string, SiteDetails> = {};
  const siteAccessPermissions: Record<string, SiteAccessPermission> = {};
  for (const [oldSiteId, newSiteId] of oldToNewSiteId) {
    const details = previous.siteDetails?.[oldSiteId];
    if (details) {
      siteDetails[newSiteId] = {
        appearance: (details.appearance ?? []).map((row) => ({
          ...row, id: nextRowId(), imageDataUrl: null,
        })),
        staffing: (details.staffing ?? []).map((row) => ({
          ...row, id: nextRowId(), imageDataUrl: null,
        })),
      };
    }
    const permission = previous.siteAccessPermissions?.[oldSiteId];
    if (permission !== undefined) siteAccessPermissions[newSiteId] = permission;
  }

  return {
    ...emptyDraft,
    headcounts: normalizeHeadcounts(previous.headcounts ?? [], true),
    headcountNote: previous.headcountNote ?? "",
    sections: { ...emptyDraft.sections, "2": sites },
    siteDetails,
    siteAccessPermissions,
  };
}

/** A: ข้อมูลรายงานปัจจุบันครบทั้ง 1–7 คง ID เดิมไว้เพื่ออัปเดต */
function buildDraftFromCurrent(
  report: OnPlanReportDraft,
  guardDutyShift: GuardDutyShift,
): OnPlanReportDraft {
  if (report.guardDutyShift !== guardDutyShift) {
    throw new Error("ผลัด รปภ. ของรายงานปัจจุบันไม่ตรงกับที่เลือก");
  }
  const empty = createEmptyDraft(guardDutyShift);
  const sections = { ...empty.sections };
  for (const section of ["2", "3", "4", "5", "6", "7"] as const) {
    sections[section] = (report.sections?.[section] ?? []).map((row) => ({
      ...row, id: row.id || nextRowId(), imageDataUrl: row.imageDataUrl ?? null,
    }));
  }
  const siteIds = new Set(sections["2"].map((row) => row.id));
  const siteDetails: Record<string, SiteDetails> = {};
  const permissions: Record<string, SiteAccessPermission> = {};
  for (const siteId of siteIds) {
    const details = report.siteDetails?.[siteId];
    if (details) {
      siteDetails[siteId] = {
        appearance: (details.appearance ?? []).map((row) => ({ ...row, imageDataUrl: null })),
        staffing: (details.staffing ?? []).map((row) => ({
          ...row, imageDataUrl: row.imageDataUrl ?? null,
        })),
      };
    }
    const permission = report.siteAccessPermissions?.[siteId];
    if (permission !== undefined) permissions[siteId] = permission;
  }
  return {
    ...empty,
    headcounts: normalizeHeadcounts(report.headcounts ?? []),
    headcountNote: report.headcountNote ?? "",
    sections,
    siteDetails,
    siteAccessPermissions: permissions,
  };
}

/**
 * Case A: เก็บ URL รูปภาพที่อ่านจากรายงานปัจจุบันไว้ แม้ขั้นตอน prepare
 * จะส่ง persistedDraft กลับมาโดยไม่มี imageDataUrl
 * จับคู่จาก ID จริงเท่านั้น ไม่ใช้รูปของรายงานก่อนหน้า (Case B)
 */
function preserveCurrentReportImages(
  persistedDraft: OnPlanReportDraft,
  currentReport: OnPlanReportDraft,
): OnPlanReportDraft {
  const siteImages = new Map(
    currentReport.sections["2"].map((row) => [row.id, row.imageDataUrl] as const),
  );
  const sections: OnPlanReportDraft["sections"] = {
    ...persistedDraft.sections,
    "2": persistedDraft.sections["2"].map((row) => ({
      ...row,
      imageDataUrl: row.imageDataUrl ?? siteImages.get(row.id) ?? null,
    })),
  };

  const siteDetails: OnPlanReportDraft["siteDetails"] = {};
  for (const [siteId, details] of Object.entries(persistedDraft.siteDetails)) {
    const staffImages = new Map(
      (currentReport.siteDetails[siteId]?.staffing ?? []).map(
        (row) => [row.id, row.imageDataUrl] as const,
      ),
    );
    siteDetails[siteId] = {
      ...details,
      staffing: details.staffing.map((row) => ({
        ...row,
        imageDataUrl: row.imageDataUrl ?? staffImages.get(row.id) ?? null,
      })),
    };
  }
  return { ...persistedDraft, sections, siteDetails };
}

/** PUT คืนหัวรายงานเท่านั้น จึงอ่าน case A เพื่อรับ ID จริงหลังบันทึก */
function reconcileSavedIds(
  submitted: OnPlanReportDraft,
  saved: OnPlanReportDraft,
): OnPlanReportDraft {
  if (saved.guardDutyShift !== submitted.guardDutyShift) {
    throw new Error("ผลัดของรายงานที่บันทึกไม่ตรงกับฟอร์ม");
  }

  const isDatabaseId = (id: string) => /^[1-9]\d*$/.test(id);
  if (saved.headcounts.length !== submitted.headcounts.length) {
    throw new Error("จำนวนตำแหน่งกำลังพลหลังบันทึกไม่ตรงกับฟอร์ม");
  }
  const headcounts = submitted.headcounts.map((row, index) => {
    const stored = saved.headcounts[index];
    if (!stored?.id || !isDatabaseId(stored.id) ||
        (row.personnel_position_id != null &&
          stored.personnel_position_id !== row.personnel_position_id) ||
        stored.position.trim() !== row.position.trim() ||
        (stored.unit ?? "คน").trim() !== (row.unit ?? "คน").trim() ||
        stored.total !== row.total || stored.absent !== row.absent) {
      throw new Error("ไม่สามารถจับคู่ ID ตำแหน่งกำลังพลหลังบันทึกได้");
    }
    return {
      ...row,
      id: stored.id,
      personnel_position_id: stored.personnel_position_id ?? null,
    };
  });

  const sections = { ...submitted.sections };
  const siteIdMap = new Map<string, string>();
  for (const section of ["2", "3", "4", "5", "6", "7"] as const) {
    const originals = submitted.sections[section];
    const stored = saved.sections[section];
    if (!Array.isArray(stored) || originals.length !== stored.length) {
      throw new Error(`จำนวนแถวหัวข้อ ${section} หลังบันทึกไม่ตรงกับฟอร์ม`);
    }
    sections[section] = originals.map((row, index) => {
      const persisted = stored[index];
      if (!persisted || !isDatabaseId(persisted.id) ||
          persisted.text.trim() !== row.text.trim() ||
          (persisted.detail ?? "").trim() !== (row.detail ?? "").trim()) {
        throw new Error(`ไม่สามารถจับคู่ ID หัวข้อ ${section} หลังบันทึกได้`);
      }
      if (section === "2") siteIdMap.set(row.id, persisted.id);
      // ใช้ข้อมูลจากฟอร์มเพื่อคงรูปที่เพิ่งถ่ายไว้บนหน้าจอ
      return { ...row, id: persisted.id };
    });
  }

  const siteDetails: Record<string, SiteDetails> = {};
  for (const [clientSiteId, details] of Object.entries(submitted.siteDetails)) {
    const siteId = siteIdMap.get(clientSiteId);
    if (!siteId) throw new Error("ไม่พบ ID ของจุดรักษาการณ์หลังบันทึก");
    const stored = saved.siteDetails[siteId];
    if (!stored || stored.staffing.length !== details.staffing.length ||
        stored.appearance.length !== details.appearance.length) {
      throw new Error("จำนวนข้อมูลกำลังพลหลังบันทึกไม่ตรงกับฟอร์ม");
    }
    siteDetails[siteId] = {
      appearance: details.appearance.map((row, index) => {
        const persisted = stored.appearance[index];
        if (!persisted || !isDatabaseId(persisted.id)) {
          throw new Error("ไม่สามารถจับคู่ ID ข้อมูลการแต่งกายได้");
        }
        return { ...row, id: persisted.id };
      }),
      staffing: details.staffing.map((row, index) => {
        const persisted = stored.staffing[index];
        if (!persisted || !isDatabaseId(persisted.id) ||
            persisted.staffName?.trim() !== row.staffName?.trim()) {
          throw new Error("ไม่สามารถจับคู่ ID กำลังพลหลังบันทึกได้");
        }
        return { ...row, id: persisted.id };
      }),
    };
  }

  const siteAccessPermissions: Record<string, SiteAccessPermission> = {};
  for (const [clientSiteId, permission] of Object.entries(submitted.siteAccessPermissions ?? {})) {
    const siteId = siteIdMap.get(clientSiteId);
    if (!siteId || saved.siteAccessPermissions?.[siteId] !== permission) {
      throw new Error("สิทธิ์เข้าจุดรักษาการณ์หลังบันทึกไม่ตรงกับฟอร์ม");
    }
    siteAccessPermissions[siteId] = permission;
  }

  return { ...submitted, headcounts, sections, siteDetails, siteAccessPermissions };
}

function sameValue(left: unknown, right: unknown): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

// A snapshot of only the open site. Leaving its detail view must not discard
// unsaved edits belonging to a different site or report section.
type SiteEntrySnapshot = {
  siteId: string;
  row: ReportRow;
  details: SiteDetails;
  permission: SiteAccessPermission | null;
  hadDetails: boolean;
};

function snapshotSite(
  source: OnPlanReportDraft,
  siteId: string,
  pendingName?: string,
): SiteEntrySnapshot | null {
  const row = source.sections["2"].find((item) => item.id === siteId);
  if (!row) return null;
  const details = source.siteDetails[siteId];
  return {
    siteId,
    row: { ...row, text: pendingName ?? row.text },
    details: {
      appearance: (details?.appearance ?? []).map((item) => ({ ...item })),
      staffing: (details?.staffing ?? []).map((item) => ({ ...item })),
    },
    permission: source.siteAccessPermissions?.[siteId] ?? null,
    hadDetails: details !== undefined,
  };
}

// รูปที่บันทึกไปแล้วมี preview อยู่ในฟอร์ม แต่ไม่ต้องส่ง Base64 ซ้ำ
function rowForPatch(row: ReportRow, previous?: ReportRow): ReportRow {
  return {
    ...row,
    imageDataUrl: row.imageDataUrl && row.imageDataUrl !== previous?.imageDataUrl
      ? row.imageDataUrl
      : null,
  };
}

function detailsForPatch(details: SiteDetails, previous?: SiteDetails): SiteDetails {
  return {
    appearance: details.appearance.map((row) =>
      rowForPatch(row, previous?.appearance.find((old) => old.id === row.id)),
    ),
    staffing: details.staffing.map((row) =>
      rowForPatch(row, previous?.staffing.find((old) => old.id === row.id)),
    ),
  };
}

const EMPTY_SITE_DETAILS: SiteDetails = { appearance: [], staffing: [] };

/** หัวข้อที่ส่งเป็น snapshot ของหัวข้อนั้น; หน้าย่อยส่งเฉพาะจุดที่เปิด */
function makePlannedChanges(
  current: OnPlanReportDraft,
  previous: OnPlanReportDraft,
  selectedSiteId?: string,
): PlannedReportChanges | null {
  const changes: PlannedReportChanges = {};
  if (selectedSiteId) {
    const site = current.sections["2"].find((row) => row.id === selectedSiteId);
    if (!site) throw new Error("ไม่พบจุดรักษาการณ์ที่กำลังบันทึก");
    const previousSite = previous.sections["2"].find((row) => row.id === selectedSiteId);
    if (!sameValue(site, previousSite)) {
      const sites = [...previous.sections["2"]];
      if (previousSite) {
        sites[sites.findIndex((row) => row.id === selectedSiteId)] = site;
      } else {
        const position = current.sections["2"].findIndex((row) => row.id === selectedSiteId);
        const before = new Set(current.sections["2"].slice(0, position).map((row) => row.id));
        const insertion = sites.filter((row) => before.has(row.id)).length;
        sites.splice(insertion, 0, site);
      }
      changes.sections = {
        "2": sites.map((row) =>
          rowForPatch(row, previous.sections["2"].find((old) => old.id === row.id)),
        ),
      };
    }
    const details = current.siteDetails[selectedSiteId];
    const oldDetails = previous.siteDetails[selectedSiteId];
    if (!sameValue(details ?? EMPTY_SITE_DETAILS, oldDetails ?? EMPTY_SITE_DETAILS)) {
      changes.siteDetails = {
        [selectedSiteId]: detailsForPatch(
          details ?? { appearance: [], staffing: [] }, oldDetails,
        ),
      };
    }
    const permission = current.siteAccessPermissions?.[selectedSiteId];
    if (permission !== previous.siteAccessPermissions?.[selectedSiteId]) {
      changes.siteAccessPermissions = { [selectedSiteId]: permission ?? null };
    }
  } else {
    if (!sameValue(current.headcounts, previous.headcounts)) {
      changes.headcounts = current.headcounts;
    }
    if (current.headcountNote !== previous.headcountNote) {
      changes.headcountNote = current.headcountNote;
    }
    for (const section of ["2", "3", "4", "5", "6", "7"] as const) {
      if (!sameValue(current.sections[section], previous.sections[section])) {
        changes.sections ??= {};
        changes.sections[section] = current.sections[section].map((row) =>
          rowForPatch(row, previous.sections[section].find((old) => old.id === row.id)),
        );
      }
    }
    const liveSites = new Set(current.sections["2"].map((row) => row.id));
    for (const siteId of new Set([
      ...Object.keys(current.siteDetails), ...Object.keys(previous.siteDetails),
    ])) {
      if (!liveSites.has(siteId)) continue; // ลบจุดด้วย snapshot ของหัวข้อ 2
      const details = current.siteDetails[siteId];
      const oldDetails = previous.siteDetails[siteId];
      if (!sameValue(details ?? EMPTY_SITE_DETAILS, oldDetails ?? EMPTY_SITE_DETAILS)) {
        changes.siteDetails ??= {};
        changes.siteDetails[siteId] = detailsForPatch(
          details ?? { appearance: [], staffing: [] }, oldDetails,
        );
      }
    }
    for (const siteId of new Set([
      ...Object.keys(current.siteAccessPermissions ?? {}),
      ...Object.keys(previous.siteAccessPermissions ?? {}),
    ])) {
      if (!liveSites.has(siteId)) continue;
      const permission = current.siteAccessPermissions?.[siteId];
      if (permission !== previous.siteAccessPermissions?.[siteId]) {
        changes.siteAccessPermissions ??= {};
        changes.siteAccessPermissions[siteId] = permission ?? null;
      }
    }
  }
  return Object.keys(changes).length ? changes : null;
}

/** Stage only the chosen site's new values in IndexedDB.
 * Keep the last loaded/staged baseline for all other report sections and sites;
 * otherwise the first local stage would accidentally save unrelated unsent edits.
 */
function onlySelectedSiteForStage(
  current: OnPlanReportDraft,
  baseline: OnPlanReportDraft,
  siteId: string,
): OnPlanReportDraft {
  const selected = current.sections["2"].find((row) => row.id === siteId);
  if (!selected || baseline.guardDutyShift !== current.guardDutyShift) {
    throw new Error("จุดรักษาการณ์หรือผลัดสำหรับบันทึกแบบร่างไม่ถูกต้อง");
  }
  const sites = baseline.sections["2"].map((row) =>
    row.id === siteId ? { ...selected } : row,
  );
  if (!sites.some((row) => row.id === siteId)) {
    const index = current.sections["2"].findIndex((row) => row.id === siteId);
    const before = new Set(current.sections["2"].slice(0, index).map((row) => row.id));
    sites.splice(sites.filter((row) => before.has(row.id)).length, 0, { ...selected });
  }
  const siteDetails = { ...baseline.siteDetails };
  if (current.siteDetails[siteId]) {
    siteDetails[siteId] = current.siteDetails[siteId];
  } else {
    delete siteDetails[siteId];
  }
  const siteAccessPermissions = { ...(baseline.siteAccessPermissions ?? {}) };
  const permission = current.siteAccessPermissions?.[siteId];
  if (permission) siteAccessPermissions[siteId] = permission;
  else delete siteAccessPermissions[siteId];
  return {
    ...baseline,
    sections: { ...baseline.sections, "2": sites },
    siteDetails,
    siteAccessPermissions,
  };
}

/** Mark only one successfully saved IndexedDB site as no longer having local edits.
 * Other unsaved sites and report sections remain dirty until submitted.
 */
function baselineAfterSiteDraftSave(
  baseline: OnPlanReportDraft,
  current: OnPlanReportDraft,
  siteId: string,
): OnPlanReportDraft {
  const site = current.sections["2"].find((row) => row.id === siteId);
  if (!site) return baseline;
  const allCurrent = current.sections["2"];
  const allowed = new Set([...baseline.sections["2"].map((row) => row.id), siteId]);
  const rows = allCurrent.filter((row) => allowed.has(row.id)).map((row) =>
    row.id === siteId ? { ...site } :
      baseline.sections["2"].find((old) => old.id === row.id) ?? row,
  );
  // Preserve saved rows that may have been temporarily removed from the local
  // UI; deleting a different site has not been committed by this stage save.
  for (const row of baseline.sections["2"]) {
    if (!rows.some((item) => item.id === row.id)) rows.push(row);
  }
  const siteDetails = { ...baseline.siteDetails };
  if (current.siteDetails[siteId]) siteDetails[siteId] = current.siteDetails[siteId];
  else delete siteDetails[siteId];
  const siteAccessPermissions = { ...(baseline.siteAccessPermissions ?? {}) };
  const permission = current.siteAccessPermissions?.[siteId];
  if (permission) siteAccessPermissions[siteId] = permission;
  else delete siteAccessPermissions[siteId];
  return {
    ...baseline,
    sections: { ...baseline.sections, "2": rows },
    siteDetails,
    siteAccessPermissions,
  };
}

/** อ่าน ID จริงเฉพาะส่วนที่ PATCH แล้ว โดยคงส่วนอื่นที่แก้ค้างบนหน้าจอ */
function reconcilePatchedIds(
  current: OnPlanReportDraft,
  saved: OnPlanReportDraft,
  changes: PlannedReportChanges,
): OnPlanReportDraft {
  if (saved.guardDutyShift !== current.guardDutyShift) {
    throw new Error("ผลัดของรายงานที่บันทึกไม่ตรงกับฟอร์ม");
  }
  const validId = (id: string | undefined) =>
    typeof id === "string" && /^[1-9]\d*$/.test(id);
  let headcounts = current.headcounts;
  if (changes.headcounts !== undefined) {
    if (saved.headcounts.length !== current.headcounts.length) {
      throw new Error("จำนวนตำแหน่งกำลังพลหลังบันทึกไม่ตรงกับฟอร์ม");
    }
    headcounts = current.headcounts.map((row, index) => {
      const stored = saved.headcounts[index];
      if (!stored || !validId(stored.id) ||
          (row.personnel_position_id != null &&
            stored.personnel_position_id !== row.personnel_position_id) ||
          stored.position.trim() !== row.position.trim() ||
          (stored.unit ?? "คน").trim() !== (row.unit ?? "คน").trim() ||
          stored.total !== row.total || stored.absent !== row.absent) {
        throw new Error("ไม่สามารถจับคู่ ID กำลังพลหลังบันทึกได้");
      }
      return {
        ...row,
        id: stored.id,
        personnel_position_id: stored.personnel_position_id ?? null,
      };
    });
  }

  const siteIdMap = new Map<string, string>();
  const sections = { ...current.sections };
  for (const section of ["2", "3", "4", "5", "6", "7"] as const) {
    const submitted = changes.sections?.[section];
    if (!submitted) continue;
    const stored = saved.sections[section];
    if (!Array.isArray(stored) || submitted.length !== stored.length) {
      throw new Error(`จำนวนรายการหัวข้อ ${section} หลังบันทึกไม่ตรงกับฟอร์ม`);
    }
    const ids = new Map<string, string>();
    submitted.forEach((row, index) => {
      const persisted = stored[index];
      if (!persisted || !validId(persisted.id) ||
          persisted.text.trim() !== row.text.trim() ||
          (persisted.detail ?? "").trim() !== (row.detail ?? "").trim()) {
        throw new Error(`ไม่สามารถจับคู่ ID หัวข้อ ${section} หลังบันทึกได้`);
      }
      ids.set(row.id, persisted.id);
      if (section === "2") siteIdMap.set(row.id, persisted.id);
    });
    sections[section] = current.sections[section].map((row) => ({
      ...row, id: ids.get(row.id) ?? row.id,
    }));
  }

  const siteDetails: OnPlanReportDraft["siteDetails"] = {};
  for (const [clientId, details] of Object.entries(current.siteDetails)) {
    siteDetails[siteIdMap.get(clientId) ?? clientId] = details;
  }
  const permissions: NonNullable<OnPlanReportDraft["siteAccessPermissions"]> = {};
  for (const [clientId, permission] of Object.entries(current.siteAccessPermissions ?? {})) {
    permissions[siteIdMap.get(clientId) ?? clientId] = permission;
  }
  for (const [clientId, submitted] of Object.entries(changes.siteDetails ?? {})) {
    const siteId = siteIdMap.get(clientId) ?? clientId;
    const stored = saved.siteDetails[siteId] ?? { appearance: [], staffing: [] };
    const local = siteDetails[siteId] ?? EMPTY_SITE_DETAILS;
    if (stored.staffing.length !== submitted.staffing.length ||
        stored.appearance.length !== submitted.appearance.length) {
      throw new Error("จำนวนข้อมูลจุดรักษาการณ์หลังบันทึกไม่ตรงกับฟอร์ม");
    }
    siteDetails[siteId] = {
      appearance: local.appearance.map((row, index) => {
        const persisted = stored.appearance[index];
        if (!persisted || !validId(persisted.id)) {
          throw new Error("ไม่สามารถจับคู่ ID ข้อมูลการแต่งกายได้");
        }
        return { ...row, id: persisted.id };
      }),
      staffing: local.staffing.map((row, index) => {
        const persisted = stored.staffing[index];
        if (!persisted || !validId(persisted.id) ||
            persisted.staffName?.trim() !== row.staffName?.trim()) {
          throw new Error("ไม่สามารถจับคู่ ID กำลังพลหลังบันทึกได้");
        }
        return { ...row, id: persisted.id };
      }),
    };
  }
  for (const [clientId, permission] of Object.entries(changes.siteAccessPermissions ?? {})) {
    const siteId = siteIdMap.get(clientId) ?? clientId;
    if ((saved.siteAccessPermissions?.[siteId] ?? null) !== permission) {
      throw new Error("สิทธิ์เข้าจุดรักษาการณ์หลังบันทึกไม่ตรงกับฟอร์ม");
    }
    if (permission === null) delete permissions[siteId];
    else permissions[siteId] = permission;
  }
  return { ...current, headcounts, sections, siteDetails, siteAccessPermissions: permissions };
}

function savedBaselineWithPreviews(
  saved: OnPlanReportDraft,
  previous: OnPlanReportDraft,
  current: OnPlanReportDraft,
  changes: PlannedReportChanges,
): OnPlanReportDraft {
  // ใช้ค่าที่ส่งสำเร็จเป็นฐาน เพื่อให้ค่าที่แก้ค้างในส่วนอื่นยังถูกตรวจพบ
  // อ่าน saved เฉพาะ ID จริงและตรวจการจับคู่ใน reconcilePatchedIds
  const siteIdMap = new Map<string, string>();
  const sections = { ...previous.sections };
  for (const section of ["2", "3", "4", "5", "6", "7"] as const) {
    const submitted = changes.sections?.[section];
    if (!submitted) continue;
    sections[section] = submitted.map((row, index) => {
      const id = saved.sections[section][index].id;
      if (section === "2") siteIdMap.set(row.id, id);
      const oldRow = previous.sections[section].find((item) => item.id === row.id);
      const currentRow = current.sections[section].find((item) => item.id === id);
      return {
        ...row,
        id,
        imageDataUrl: row.imageDataUrl
          ? currentRow?.imageDataUrl ?? null
          : oldRow ? oldRow.imageDataUrl : currentRow?.imageDataUrl,
      };
    });
  }
  const siteDetails = { ...previous.siteDetails };
  const permissions: Record<string, SiteAccessPermission> = {
    ...(previous.siteAccessPermissions ?? {}),
  };
  for (const [clientId, submitted] of Object.entries(changes.siteDetails ?? {})) {
    const siteId = siteIdMap.get(clientId) ?? clientId;
    const oldDetails = previous.siteDetails[clientId];
    const currentDetails = current.siteDetails[siteId];
    const stored = saved.siteDetails[siteId] ?? EMPTY_SITE_DETAILS;
    siteDetails[siteId] = {
      appearance: submitted.appearance.map((row, index) => ({
        ...row,
        id: stored.appearance[index].id,
        imageDataUrl: row.imageDataUrl
          ? currentDetails?.appearance[index]?.imageDataUrl
          : oldDetails?.appearance.find((item) => item.id === row.id)?.imageDataUrl,
      })),
      staffing: submitted.staffing.map((row, index) => ({
        ...row,
        id: stored.staffing[index].id,
        imageDataUrl: row.imageDataUrl
          ? currentDetails?.staffing[index]?.imageDataUrl
          : oldDetails?.staffing.find((item) => item.id === row.id)?.imageDataUrl ??
            currentDetails?.staffing[index]?.imageDataUrl,
      })),
    };
    if (clientId !== siteId) delete siteDetails[clientId];
  }
  for (const [clientId, permission] of Object.entries(changes.siteAccessPermissions ?? {})) {
    const siteId = siteIdMap.get(clientId) ?? clientId;
    if (permission === null) delete permissions[siteId];
    else permissions[siteId] = permission;
    if (clientId !== siteId) delete permissions[clientId];
  }
  const liveSites = new Set(sections["2"].map((row) => row.id));
  for (const siteId of Object.keys(siteDetails)) {
    if (!liveSites.has(siteId)) delete siteDetails[siteId];
  }
  for (const siteId of Object.keys(permissions)) {
    if (!liveSites.has(siteId)) delete permissions[siteId];
  }
  return {
    ...previous,
    headcounts: changes.headcounts ? current.headcounts : previous.headcounts,
    headcountNote: changes.headcountNote !== undefined
      ? current.headcountNote : previous.headcountNote,
    sections,
    siteDetails,
    siteAccessPermissions: permissions,
  };
}

const HEADINGS: Record<SectionNo, string> = {
  "2": "2. การตรวจจุดรักษาการณ์ประจำวัน",
  "3": "3. ตรวจสอบสมุดรายงาน (ระบุสิ่งผิดปกติ)",
  "4": "4. การปฏิบัติหน้าที่ตามข้อปฏิบัติ (ระบุสิ่งที่ผิดปกติ)",
  "5": "5. ทรัพย์สินส่วนกลางของบริษัทฯ (ชำรุด ไม่พร้อมใช้งาน)",
  "6": "6. วิธี (สิ่งที่ให้คำแนะนำและปรับปรุง)",
  "7": "7. สอบถามเหตุการณ์ที่ผ่านมาและอื่น ๆ",
};

/** แสดงเวลาตามประเทศไทย ไม่ใช้เวลาปัจจุบันมาแทนเวลาบันทึกจริง */
function formatPlannedSavedAt(value: string): string {
  const input = value.trim();
  // MySQL DATETIME ไม่มี timezone: ตีความเป็นเวลาไทยตามการตั้งค่าของระบบ ESS
  const iso = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(input)
    ? `${input.replace(" ", "T")}+07:00`
    : input;
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return "ไม่ทราบวันเวลา";
  const timeZone = "Asia/Bangkok";
  const weekday = new Intl.DateTimeFormat("th-TH", {
    timeZone,
    weekday: "long",
  }).format(date).replace(/^วัน/, "");
  const dateText = new Intl.DateTimeFormat("th-TH", {
    timeZone,
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
  const timeText = new Intl.DateTimeFormat("th-TH", {
    timeZone,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
  return `วัน ${weekday} ที่ ${dateText} เวลา ${timeText} น.`;
}

function nextRowId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;
}

function Arrow({ open }: { open: boolean }) {
  return (
    <svg
      className={`${styles.chevron} ${open ? "" : styles.chevronClosed}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M6 9L12 15L18 9" />
    </svg>
  );
}

/** แสดงสิทธิ์เข้าพื้นที่ของแต่ละป้อมในตารางข้อ 2 เท่านั้น */
function SiteAccessStatusIcon({ permission }: { permission?: SiteAccessPermission | null }) {
  if (permission === "allow-entry-photo") {
    return (
      <span className={`${styles.sitePermissionIcon} ${styles.sitePermissionAllowed}`}
        role="img" aria-label="อนุญาตให้เข้าพื้นที่และถ่ายภาพได้"
        title="อนุญาตให้เข้าพื้นที่และถ่ายภาพได้">
        <TbCamera aria-hidden="true" />
      </span>
    );
  }
  if (permission === "allow-entry-no-photo") {
    return (
      <span className={`${styles.sitePermissionIcon} ${styles.sitePermissionNoPhoto}`}
        role="img" aria-label="อนุญาตให้เข้าพื้นที่แต่ไม่ให้ถ่ายภาพ"
        title="อนุญาตให้เข้าพื้นที่แต่ไม่ให้ถ่ายภาพ">
        <TbCameraOff aria-hidden="true" />
      </span>
    );
  }
  if (permission === "deny-entry-photo") {
    return (
      <span className={`${styles.sitePermissionIcon} ${styles.sitePermissionNoEntry}`}
        role="img" aria-label="ไม่อนุญาตให้เข้าพื้นที่และไม่ให้ถ่ายภาพ"
        title="ไม่อนุญาตให้เข้าพื้นที่และไม่ให้ถ่ายภาพ">
        <FaPersonWalking aria-hidden="true" />
      </span>
    );
  }
  return null;
}

type HeadcountNumberInputProps = {
  value: number;
  label: string;
  disabled: boolean;
  invalid?: boolean;
  lockedForConfirmation?: boolean;
  onRequestEdit?: () => void;
  onChange: (value: number) => void;
};

// เก็บข้อความระหว่างพิมพ์ไว้ก่อน เพื่อให้ลบเลขเดิมแล้วกรอกเลขใหม่ได้บนมือถือ
function HeadcountNumberInput({
  value,
  label,
  disabled,
  invalid = false,
  lockedForConfirmation = false,
  onRequestEdit,
  onChange,
}: HeadcountNumberInputProps) {
  const displayedValue = String(value);
  const [inputValue, setInputValue] = useState(displayedValue);

  useEffect(() => {
    setInputValue(displayedValue);
  }, [displayedValue]);

  function commitValue() {
    const next = inputValue === "" ? 0 : Number(inputValue);
    const validNumber = Number.isSafeInteger(next) && next >= 0 ? next : value;
    setInputValue(String(validNumber));
    if (validNumber !== value) onChange(validNumber);
  }

  return (
    <input
      className={styles.headcountInput}
      type="text"
      inputMode="numeric"
      pattern="[0-9]*"
      value={inputValue}
      disabled={disabled}
      readOnly={lockedForConfirmation}
      onFocus={lockedForConfirmation ? onRequestEdit : undefined}
      onClick={lockedForConfirmation ? onRequestEdit : undefined}
      aria-label={label}
      aria-invalid={invalid}
      onChange={(event) => {
        const next = event.target.value;
        if (/^\d{0,6}$/.test(next)) setInputValue(next);
      }}
      onBlur={commitValue}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
      }}
    />
  );
}

export default function WorkRecordReportPlan({
  reportMode = "planned",
  empCode,
  displayName,
  unitCode,
  unitName,
  routeLabel,
  onLoadReportData,
  onLoadSavedShift,
  onPrepareReport,
  onSearchEmployee,
  onBack,
  onSave,
  onLoadSiteDrafts,
  onSaveSiteDraft,
  onDiscardSiteDrafts,
  onReturnToCheckpointAfterSave,
  onSaveAndCheckout,
  onChangeGuardShift,
}: Props) {
  const isSupplemental = reportMode === "supplemental";
  const reportLabel = isSupplemental ? "รายงานเสริม/ซ่อม" : "รายงานตามแผน";
  // Supplemental returns to the existing unplanned form, never Checkpoint.
  const returnAfterSave = isSupplemental ? onBack : onReturnToCheckpointAfterSave;

  // โหลดผลัดที่บันทึกไว้ก่อน หากยังไม่มีข้อมูลจึงให้ผู้ใช้เลือกเอง
  const [draft, setDraft] = useState<OnPlanReportDraft>(() => createEmptyDraft());
  const [checkingSavedShift, setCheckingSavedShift] = useState(Boolean(onLoadSavedShift));
  const [savedShiftError, setSavedShiftError] = useState("");
  const [savedShiftRetry, setSavedShiftRetry] = useState(0);
  const [loadingPrevious, setLoadingPrevious] = useState(false);
  const [previousLoadError, setPreviousLoadError] = useState("");
  // undefined: Backend ยังไม่ส่ง metadata; null: ไม่มีประวัติของผลัดนี้
  const [lastSaved, setLastSaved] = useState<PlannedLastSaved | null | undefined>(undefined);
  const [pendingShift, setPendingShift] = useState<GuardDutyShift | null>(null);
  const [shiftChangeBusy, setShiftChangeBusy] = useState(false);
  const [shiftChangeError, setShiftChangeError] = useState("");
  // แยกการแก้ผลัดของรายงานที่บันทึกผิดออกจากการสลับดูผลัดด้านบน
  const [correctionTargetShift, setCorrectionTargetShift] = useState<GuardDutyShift | null>(null);
  const [correctionBusy, setCorrectionBusy] = useState(false);
  const [correctionError, setCorrectionError] = useState("");
  const [reloadPreviousCount, setReloadPreviousCount] = useState(0);
  const [documentNo, setDocumentNo] = useState<string | null>(null);
  // True only for a persisted current report (Case A), never a B/C template or ensured header.
  const [isCurrentReportSaved, setIsCurrentReportSaved] = useState(false);
  // ผลัดที่รายงานปัจจุบันบันทึกจริง แยกจากผลัดที่ Radio ค้นหา (A/B/C)
  // ไม่ลบค่านี้เมื่อเปิดต้นแบบ B/C ของผลัดอื่น เพื่อป้องกันบันทึกสองผลัด
  const [persistedGuardDutyShift, setPersistedGuardDutyShift] = useState<GuardDutyShift | null>(null);
  // รายงานที่บันทึกแล้วต้องยืนยันหนึ่งครั้งก่อนเริ่มแก้ไขในผลัดที่เลือก
  const [approvedEditShift, setApprovedEditShift] = useState<GuardDutyShift | null>(null);
  const [editConfirmTarget, setEditConfirmTarget] = useState<GuardDutyShift | null>(null);
  const [editConfirmBusy, setEditConfirmBusy] = useState(false);
  const [editConfirmError, setEditConfirmError] = useState("");
  // เก็บเฉพาะ action เปิดหน้าจอ/ลบรายการ หลังยืนยัน ไม่เก็บคำสั่ง save ให้ยิงอัตโนมัติ
  const approvedActionRef = useRef<(() => void) | null>(null);

  // Callback เปลี่ยนตาม render ได้ แต่ห้ามโหลดใหม่ระหว่างผู้ใช้กำลังกรอก
  const loadReportDataRef = useRef(onLoadReportData);
  loadReportDataRef.current = onLoadReportData;
  const loadSavedShiftRef = useRef(onLoadSavedShift);
  loadSavedShiftRef.current = onLoadSavedShift;
  const prepareReportRef = useRef(onPrepareReport);
  prepareReportRef.current = onPrepareReport;
  const loadSiteDraftsRef = useRef(onLoadSiteDrafts);
  loadSiteDraftsRef.current = onLoadSiteDrafts;
  const stageRevisionRef = useRef(0);
  // Separate baseline for site edits saved in IndexedDB; main-report
  // savedDraftRef remains the actual finalized-report baseline for PUT/PATCH.
  const draftBaselineRef = useRef<OnPlanReportDraft | null>(null);
  // null = ฟอร์ม B/C ยังไม่เคยบันทึก ต้องใช้ PUT ครั้งแรก
  const savedDraftRef = useRef<OnPlanReportDraft | null>(null);
  // ใช้แยกข้อมูลต้นแบบ B/C ออกจากข้อมูลที่ผู้ใช้เริ่มแก้เอง
  const loadedDraftRef = useRef<OnPlanReportDraft | null>(null);
  // A target shift that was already fetched/validated must not be fetched again
  // by the ordinary shift-load effect (which could otherwise undo the switch).
  const preparedShiftSwitchRef = useRef<GuardDutyShift | null>(null);

  useEffect(() => {
    const load = loadSavedShiftRef.current;
    if (!load) {
      setCheckingSavedShift(false);
      return;
    }
    let cancelled = false;
    setCheckingSavedShift(true);
    setSavedShiftError("");
    void load()
      .then((shift) => {
        if (cancelled) return;
        if (shift !== null && shift !== "day" && shift !== "night") {
          throw new Error("ผลัด รปภ. ที่บันทึกไว้ไม่ถูกต้อง");
        }
        setPersistedGuardDutyShift(shift);
        if (shift) {
          setLoadingPrevious(true);
          setDraft((current) => current.guardDutyShift
            ? current : createEmptyDraft(shift));
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setSavedShiftError(error instanceof Error ? error.message : "ตรวจผลัดที่บันทึกไว้ไม่สำเร็จ");
        }
      })
      .finally(() => {
        if (!cancelled) setCheckingSavedShift(false);
      });
    return () => { cancelled = true; };
  }, [savedShiftRetry]);

  useEffect(() => {
    const guardDutyShift = draft.guardDutyShift;
    if (!guardDutyShift) return;

    // The switch handlers have already loaded and prepared the target safely.
    if (preparedShiftSwitchRef.current === guardDutyShift) {
      preparedShiftSwitchRef.current = null;
      return;
    }

    let cancelled = false;
    setIsCurrentReportSaved(false);
    setLastSaved(undefined);
    setLoadingPrevious(true);
    setPreviousLoadError("");

    async function loadPrevious() {
      try {
        if (!loadReportDataRef.current) {
          throw new Error(`ยังไม่ได้เชื่อม API โหลด${reportLabel}`);
        }
        const selectedShift = guardDutyShift!;
        // Radio ต้องค้นหา A/B/C ของผลัดที่เลือกจริง ไม่สลับไปโหลดอีกผลัดเมื่อเกิด 409
        const result: PlanReportLoadResult = await loadReportDataRef.current(selectedShift);
        if (cancelled) return;
        // ห้ามมอง API error หรือผลลัพธ์ผิดรูปแบบเป็นกรณี C
        if (!result || !["A", "B", "C"].includes(result.case)) {
          throw new Error("Backend ส่งสถานะรายงานไม่ถูกต้อง");
        }
        const loadedDraft = result.case === "A"
          ? buildDraftFromCurrent(result.report, selectedShift)
          : result.case === "B"
            ? buildDraftFromPrevious(result.report, selectedShift)
            : buildEmptyCaseDraft(selectedShift);

        // Creation is delegated to App/Backend so the B template cannot be
        // lost by creating an empty A report first. Never prepare on a failed
        // lookup; the error is surfaced instead of being treated as case C.
        const prepared = prepareReportRef.current
          ? await prepareReportRef.current({
              case: result.case,
              guardDutyShift: selectedShift,
              draft: loadedDraft,
            })
          : null;
        if (cancelled) return;
        if (prepared && (!prepared.documentNo || !prepared.documentNo.trim())) {
          throw new Error(`Backend ไม่ส่งรหัสอ้างอิงเอกสารของ${reportLabel}`);
        }
        const serverDraft = prepared?.persistedDraft
          ? result.case === "A"
            ? preserveCurrentReportImages(prepared.persistedDraft, loadedDraft)
            : prepared.persistedDraft
          : loadedDraft;
        // Local IndexedDB stage restores only data saved for this time record.
        // It must NOT become the saved baseline for the main report's PATCH diff.
        const siteStage = loadSiteDraftsRef.current
          ? await loadSiteDraftsRef.current(selectedShift)
          : null;
        if (cancelled) return;
        const readyDraft = siteStage?.draft ?? serverDraft;
        if (!readyDraft || readyDraft.guardDutyShift !== selectedShift ||
            (siteStage && (!Array.isArray(siteStage.stagedSiteIds) ||
              !Number.isSafeInteger(siteStage.revision) || siteStage.revision < 0 ||
              !Array.isArray(readyDraft.sections?.["2"]) ||
              siteStage.stagedSiteIds.some((id) =>
                !readyDraft.sections["2"].some((row) => row.id === id))))) {
          throw new Error("ผลัด รปภ. ของข้อมูลที่บันทึกไม่ตรงกับที่เลือก");
        }

        savedDraftRef.current = result.case === "A"
          ? serverDraft
          : (prepared?.persistedDraft ?? null);
        stageRevisionRef.current = siteStage?.revision ?? 0;
        draftBaselineRef.current = readyDraft;
        setStagedSiteIds(siteStage?.stagedSiteIds ?? []);
        setIsCurrentReportSaved(result.case === "A");
        setLastSaved(result.case === "C" ? null : result.last_saved);
        if (result.case === "A") setPersistedGuardDutyShift(selectedShift);
        setApprovedEditShift(null);
        loadedDraftRef.current = readyDraft;
        setDocumentNo(prepared?.documentNo.trim() ?? null);
        setDraft((current) =>
          current.guardDutyShift === guardDutyShift ? readyDraft : current,
        );
      } catch (error) {
        if (cancelled) return;
        setPreviousLoadError(
          error instanceof Error && error.message
            ? error.message
            : "โหลดข้อมูลรายงานเดิมไม่สำเร็จ กรุณาลองใหม่อีกครั้ง",
        );
      } finally {
        if (!cancelled) setLoadingPrevious(false);
      }
    }

    void loadPrevious();
    return () => { cancelled = true; };
    // เปลี่ยนผลัด/หน่วยงานจึงจะโหลดใหม่ ไม่ใช้ Callback เป็น dependency
  }, [draft.guardDutyShift, empCode, unitCode, unitName, routeLabel, reloadPreviousCount]);

  const [openSections, setOpenSections] = useState<Record<SectionId, boolean>>({
    "1": true,
    "2": true,
    "3": false,
    "4": false,
    "5": false,
    "6": false,
    "7": false,
  });
  const [selectedSiteId, setSelectedSiteId] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [manpowerEditor, setManpowerEditor] = useState<{ rowId: string | null } | null>(null);
  const [manpowerPositions, setManpowerPositions] = useState<WorkReportPersonnelPositionResponse[]>([]);
  const [manpowerPositionsLoading, setManpowerPositionsLoading] = useState(false);
  const [manpowerPositionsError, setManpowerPositionsError] = useState("");
  const addingManpower = manpowerEditor !== null && manpowerEditor.rowId === null;

  // โหลด Master เมื่อเปิดหน้าต่างเพิ่มเท่านั้น ไม่กระทบการโหลดรายงาน A/B/C
  useEffect(() => {
    if (!addingManpower) return;
    let cancelled = false;
    setManpowerPositions([]);
    setManpowerPositionsLoading(true);
    setManpowerPositionsError("");

    void workReportService.getWorkReportPersonnelPositions()
      .then((positions) => {
        if (cancelled) return;
        if (!Array.isArray(positions)) {
          throw new Error("Backend ส่งรายการตำแหน่งกำลังพลไม่ถูกต้อง");
        }
        setManpowerPositions(positions
          .filter((item) => item.is_active && !item.mark_flag)
          .sort((a, b) => a.sequence_no - b.sequence_no ||
            a.personnel_position_id - b.personnel_position_id));
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setManpowerPositionsError(error instanceof Error && error.message
            ? error.message : "โหลดรายการตำแหน่งกำลังพลไม่สำเร็จ กรุณาลองใหม่อีกครั้ง");
        }
      })
      .finally(() => {
        if (!cancelled) setManpowerPositionsLoading(false);
      });

    return () => { cancelled = true; };
  }, [addingManpower]);
  const [busy, setBusy] = useState(false);
  const saveInFlightRef = useRef(false);
  const [message, setMessage] = useState("");
  const [saveSuccessOpen, setSaveSuccessOpen] = useState(false);
  // Stage Save ในหน้าย่อยเก็บใน IndexedDB ของเบราว์เซอร์ ไม่ส่งรายงานหลัก
  const [siteDraftSuccess, setSiteDraftSuccess] = useState(false);
  const [stagedSiteIds, setStagedSiteIds] = useState<string[]>([]);
  const [missingGuardPhotoIssues, setMissingGuardPhotoIssues] = useState<MissingGuardPhotoIssue[]>([]);
  const [returnAfterMainSave, setReturnAfterMainSave] = useState(false);
  const [shiftSuccessTarget, setShiftSuccessTarget] = useState<GuardDutyShift | null>(null);
  const [validationOpen, setValidationOpen] = useState(false);
  const [validationMode, setValidationMode] = useState<"save" | "add-personnel" | "select-shift" | "empty-report">("save");
  const [backConfirmOpen, setBackConfirmOpen] = useState(false);
  const [backSaveBusy, setBackSaveBusy] = useState(false);
  // Confirm leaving just the selected site, not the entire planned report.
  const [siteBackConfirmOpen, setSiteBackConfirmOpen] = useState(false);
  const [siteBackSaveBusy, setSiteBackSaveBusy] = useState(false);
  const [siteExitAfterConfirm, setSiteExitAfterConfirm] = useState(false);
  const siteEntrySnapshotRef = useRef<SiteEntrySnapshot | null>(null);
  // PlanSiteDetailModal may call onRenameSite and onClose in the same event.
  // Track the name synchronously, before React applies the state update.
  const sitePendingNameRef = useRef<{ siteId: string; name: string } | null>(null);

  const siteIndex = draft.sections["2"].findIndex((row) => row.id === selectedSiteId);
  const selectedSite = siteIndex >= 0 ? draft.sections["2"][siteIndex] : null;
  const savedForShiftChange = savedDraftRef.current;
  const shiftBaseline = draftBaselineRef.current ?? savedDraftRef.current ?? loadedDraftRef.current;
  const hasUnsavedShiftChanges = shiftBaseline &&
    shiftBaseline.guardDutyShift === draft.guardDutyShift
      ? makePlannedChanges(draft, shiftBaseline) !== null
      : hasPlannedReportContent(draft);
  const unitDisplay = [unitCode, unitName].filter(Boolean).join(" - ");
  // ปุ่ม + เพิ่มข้อมูลต้องกดได้เมื่อยังไม่เลือกผลัด เพื่อแสดง Modal แจ้งเตือน
  // แต่คงการล็อกฟอร์มเมื่อกำลังโหลด/บันทึกหรือพบข้อผิดพลาดเหมือนเดิม
  const addRowLocked = busy || shiftChangeBusy || correctionBusy || checkingSavedShift ||
    Boolean(savedShiftError) || loadingPrevious || Boolean(previousLoadError);
  const formLocked = addRowLocked || !draft.guardDutyShift;
  const radioGuardShift = draft.guardDutyShift;
  const isShiftLoading = checkingSavedShift || loadingPrevious || shiftChangeBusy;

  function validateRequiredGuardPhotos(source: OnPlanReportDraft, siteId?: string): boolean {
    const issues = findMissingGuardPhotos(source, siteId);
    if (!issues.length) return true;
    setMessage("");
    setMissingGuardPhotoIssues(issues);
    return false;
  }
  // ยืนยันเฉพาะกรณีเลือกผลัดต่างจากที่ Backend บันทึกจริงเท่านั้น
  const savedEditNotApproved = Boolean(
    persistedGuardDutyShift && radioGuardShift &&
    persistedGuardDutyShift !== radioGuardShift && approvedEditShift !== radioGuardShift,
  );

  /** ผลัดเดียวกับรายงานที่บันทึกไว้ เพิ่ม/แก้ไขได้ทันที ไม่ต้องถามซ้ำ */
  function requireSavedEditConfirmation(afterConfirm?: () => void): boolean {
    if (!savedEditNotApproved || !radioGuardShift) return false;
    approvedActionRef.current = afterConfirm ?? null;
    setEditConfirmError("");
    setEditConfirmTarget(radioGuardShift);
    return true;
  }

  /** ยืนยันการแก้ผลัดของรายงานเดิมก่อนเปิดแก้ไข ไม่สร้างรายงานอีกฉบับ */
  async function confirmEditSelectedShift(toShift: GuardDutyShift): Promise<void> {
    const originalShift = persistedGuardDutyShift;
    if (!originalShift || originalShift === toShift ||
        toShift !== editConfirmTarget || radioGuardShift !== toShift) {
      setEditConfirmError("ข้อมูลผลัดเปลี่ยนไป กรุณาโหลดรายงานใหม่");
      return;
    }
    if (hasUnsavedShiftChanges) {
      setEditConfirmError("มีข้อมูลแก้ไขค้างอยู่ กรุณาจัดการข้อมูลค้างก่อนเปลี่ยนผลัด");
      return;
    }
    if (!onChangeGuardShift || !loadReportDataRef.current) {
      setEditConfirmError("ยังไม่ได้เชื่อม API แก้ไขผลัดหรือโหลดรายงานเดิม");
      return;
    }
    if (editConfirmBusy || busy || saveInFlightRef.current) return;

    setEditConfirmBusy(true);
    setEditConfirmError("");
    let shiftChanged = false;
    try {
      // เปลี่ยน guard_shift_id ในรายงานเดิม (time_record_id เดิม) ก่อน ไม่ทำจาก Radio
      await onChangeGuardShift(originalShift, toShift);
      shiftChanged = true;
      setPersistedGuardDutyShift(toShift);

      // เมื่อแก้ผลัดสำเร็จ รายงานเดิมจะกลายเป็น A ของผลัดที่เลือก
      // ต้องโหลด A จริง เพื่อรักษา ID และข้อมูลที่บันทึกไว้ ไม่ใช้ ID ต้นแบบ B/C
      const result = await loadReportDataRef.current(toShift);
      if (result.case !== "A") {
        throw new Error("Backend ไม่คืนรายงานที่เปลี่ยนผลัดแล้ว");
      }
      const corrected = buildDraftFromCurrent(result.report, toShift);
      preparedShiftSwitchRef.current = toShift;
      savedDraftRef.current = corrected;
      draftBaselineRef.current = corrected;
      stageRevisionRef.current = 0;
      setStagedSiteIds([]);
      loadedDraftRef.current = corrected;
      setIsCurrentReportSaved(true);
      setLastSaved(result.last_saved);
      setDraft(corrected);
      setApprovedEditShift(toShift);
      setEditConfirmTarget(null);
      setPreviousLoadError("");
      setShiftChangeError("");
      setMessage("");
      setShiftSuccessTarget(toShift);
      // การคลิกครั้งแรกอาจอ้างถึง ID ของต้นแบบ B/C ซึ่งไม่ใช่ ID ของ A
      // จึงให้เลือกแก้ไขรายการอีกครั้งหลังโหลดข้อมูลจริง เพื่อไม่แก้ผิดแถว
      approvedActionRef.current = null;
    } catch (cause) {
      const detail = cause instanceof Error && cause.message
        ? cause.message : "ไม่สามารถยืนยันผลัดที่เลือกได้ กรุณาลองอีกครั้ง";
      if (shiftChanged) {
        // เปลี่ยนผลัดสำเร็จแล้วแต่โหลด A ล้มเหลว: ล็อกฟอร์มจนกว่าจะโหลดใหม่
        setEditConfirmTarget(null);
        approvedActionRef.current = null;
        setPreviousLoadError(
          "เปลี่ยนผลัดในฐานข้อมูลแล้ว แต่โหลดรายงานล่าสุดไม่สำเร็จ " +
          "กรุณากด ‘ลองโหลดอีกครั้ง’ ก่อนแก้ไขหรือบันทึก: " + detail,
        );
      } else {
        setEditConfirmError(detail);
      }
    } finally {
      setEditConfirmBusy(false);
    }
  }

  // ย้อนกลับได้ทันทีเมื่อไม่มีการแก้ไขค้าง มิฉะนั้นใช้ UnsavedChangesModal เดิม
  function handleBackClick() {
    if (busy || shiftChangeBusy || correctionBusy || backSaveBusy ||
        loadingPrevious || checkingSavedShift || saveInFlightRef.current) return;
    // Stage saves remain local in IndexedDB and have not finalized the main report.
    // They must trigger the same confirmation for completed and in_progress.
    if (hasUnsavedShiftChanges || stagedSiteIds.length > 0) {
      setBackConfirmOpen(true);
      return;
    }
    onBack();
  }

  // ใช้การบันทึกเดิมที่รอ Backend และตรวจสอบข้อมูลที่โหลดกลับมาแล้ว
  // จึงย้อนกลับได้เมื่อบันทึกสำเร็จจริงเท่านั้น
  async function handleBackSave(): Promise<void> {
    if (backSaveBusy || busy || shiftChangeBusy || correctionBusy || saveInFlightRef.current) return;
    if (requireSavedEditConfirmation()) {
      setBackConfirmOpen(false);
      return;
    }
    // หน้าใหญ่: สามารถบันทึกเฉพาะชื่อจุดรักษาการณ์ในหัวข้อ 2 ได้
    // แจ้งเตือนเฉพาะกรณีรายงานใหม่ยังไม่มีข้อมูลใด ๆ
    if (!hasPlannedReportContent(draft) && savedDraftRef.current === null) {
      setBackConfirmOpen(false);
      setValidationMode("empty-report");
      setValidationOpen(true);
      return;
    }
    setBackSaveBusy(true);
    try {
      await saveCurrentGuardShiftBeforeSwitch();
      setBackConfirmOpen(false);
      onBack();
    } catch (error) {
      setBackConfirmOpen(false);
      if (!(error instanceof RequiredGuardPhotoError)) {
        setMessage(error instanceof Error && error.message
          ? error.message
          : "บันทึกรายงานไม่สำเร็จ กรุณาลองอีกครั้ง");
      }
    } finally {
      setBackSaveBusy(false);
    }
  }

  /** "ไม่บันทึก" must discard persisted site stages, not just leave the page. */
  async function handleBackDiscard(): Promise<void> {
    if (backSaveBusy || busy || shiftChangeBusy || correctionBusy ||
        saveInFlightRef.current) return;
    setBackSaveBusy(true);
    try {
      if (stagedSiteIds.length > 0) {
        if (!draft.guardDutyShift || !onDiscardSiteDrafts) {
          throw new Error("ยังไม่ได้เชื่อมการล้างแบบร่างในเครื่อง กรุณาตรวจสอบ App.tsx");
        }
        // Wait until IndexedDB confirms deletion before navigating away.
        await onDiscardSiteDrafts(draft.guardDutyShift);
        stageRevisionRef.current = 0;
        setStagedSiteIds([]);
      }
      setBackConfirmOpen(false);
      onBack();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "ไม่สามารถยกเลิกแบบร่างในเครื่องได้");
    } finally {
      setBackSaveBusy(false);
    }
  }

  // The reused UnsavedChangesModal and PlanSiteDetailModal both lock page
  // scrolling. Unmount the confirmation first, then close the site view, so
  // their independent overflow cleanup restores the correct original value.
  useEffect(() => {
    if (!siteExitAfterConfirm || siteBackConfirmOpen) return;
    closeSiteDetail();
    setSiteExitAfterConfirm(false);
  }, [siteExitAfterConfirm, siteBackConfirmOpen]);

  function openSiteDetail(siteId: string) {
    if (formLocked) return;
    if (requireSavedEditConfirmation(() => openSiteDetailNow(siteId))) return;
    openSiteDetailNow(siteId);
  }

  function openSiteDetailNow(siteId: string) {
    const snapshot = snapshotSite(draft, siteId);
    if (!snapshot) return;
    siteEntrySnapshotRef.current = snapshot;
    sitePendingNameRef.current = null;
    setSiteBackConfirmOpen(false);
    setSelectedSiteId(siteId);
    setMessage("");
  }

  function closeSiteDetail() {
    setSiteBackConfirmOpen(false);
    setSelectedSiteId(null);
    siteEntrySnapshotRef.current = null;
    sitePendingNameRef.current = null;
  }

  function handleSiteBackClick() {
    if (!selectedSiteId || siteBackConfirmOpen || siteBackSaveBusy ||
        busy || saveInFlightRef.current || editor !== null) return;
    const pendingName = sitePendingNameRef.current?.siteId === selectedSiteId
      ? sitePendingNameRef.current.name : undefined;
    const now = snapshotSite(draft, selectedSiteId, pendingName);
    const before = siteEntrySnapshotRef.current;
    if (before && now && !sameValue(
      { row: before.row, details: before.details, permission: before.permission },
      { row: now.row, details: now.details, permission: now.permission },
    )) {
      setSiteBackConfirmOpen(true);
      return;
    }
    closeSiteDetail();
  }

  function discardSiteChangesAndClose() {
    const before = siteEntrySnapshotRef.current;
    if (!before || !selectedSiteId || before.siteId !== selectedSiteId) return;
    // Restore the site's values from when this detail view was opened.
    // No save call and no changes to other sites/sections or saved server rows.
    setDraft((current) => {
      const siteDetails = { ...current.siteDetails };
      if (before.hadDetails) {
        siteDetails[before.siteId] = {
          appearance: before.details.appearance.map((item) => ({ ...item })),
          staffing: before.details.staffing.map((item) => ({ ...item })),
        };
      } else {
        delete siteDetails[before.siteId];
      }
      const siteAccessPermissions = { ...(current.siteAccessPermissions ?? {}) };
      if (before.permission === null) delete siteAccessPermissions[before.siteId];
      else siteAccessPermissions[before.siteId] = before.permission;
      return {
        ...current,
        sections: {
          ...current.sections,
          "2": current.sections["2"].map((row) =>
            row.id === before.siteId ? { ...before.row } : row,
          ),
        },
        siteDetails,
        siteAccessPermissions,
      };
    });
    setSiteBackConfirmOpen(false);
    setSiteExitAfterConfirm(true);
    setMessage("");
  }

  async function handleSiteBackSave(): Promise<void> {
    const siteId = selectedSiteId;
    if (!siteId || siteBackSaveBusy || busy || saveInFlightRef.current) return;
    const name = sitePendingNameRef.current?.siteId === siteId
      ? sitePendingNameRef.current.name
      : draft.sections["2"].find((row) => row.id === siteId)?.text;
    if (!name?.trim()) {
      setMessage("กรุณาระบุชื่อจุดรักษาการณ์ก่อนบันทึกรายงาน");
      return;
    }
    setSiteBackSaveBusy(true);
    try {
      // Save only the open site to IndexedDB; do not finalize the main report.
      const saved = await save("save", { siteId, siteName: name });
      if (saved) {
        setSiteBackConfirmOpen(false);
        setSiteExitAfterConfirm(true);
      }
    } finally {
      setSiteBackSaveBusy(false);
    }
  }

  function selectGuardDutyShift(guardDutyShift: GuardDutyShift) {
    if (busy || loadingPrevious || shiftChangeBusy || correctionBusy || checkingSavedShift ||
        savedShiftError || pendingShift || correctionTargetShift || editConfirmTarget) return;
    if (draft.guardDutyShift === guardDutyShift) return;
    // Radio ใช้ค้นหา A/B/C ไม่เปลี่ยนผลัดที่บันทึกไว้ และไม่เปลี่ยนฐานข้อมูล
    if (!draft.guardDutyShift) {
      resetForUnsavedShift(guardDutyShift);
      return;
    }
    setShiftChangeError("");
    if (hasUnsavedShiftChanges) {
      setPendingShift(guardDutyShift);
      return;
    }
    void switchGuardShiftWithoutSaving(guardDutyShift);
  }

  function resetForUnsavedShift(guardDutyShift: GuardDutyShift) {
    setPendingShift(null);
    setDraft(createEmptyDraft(guardDutyShift));
    setLastSaved(undefined);
    savedDraftRef.current = null;
    setIsCurrentReportSaved(false);
    setApprovedEditShift(null);
    loadedDraftRef.current = null;
    draftBaselineRef.current = null;
    setDocumentNo(null);
    setStagedSiteIds([]);
    stageRevisionRef.current = 0;
    setLoadingPrevious(true);
    setPreviousLoadError("");
    setSelectedSiteId(null);
    setEditor(null);
    setManpowerEditor(null);
    setMessage("");
  }

  /**
   * Preload target A/B/C BEFORE clearing the current draft. If Backend refuses
   * (e.g. one saved report per time_record_id), leave the current shift intact.
   * Never call onChangeGuardShift: it changes the stored report's shift.
   */
  async function loadAndSwitchToGuardShift(toShift: GuardDutyShift): Promise<void> {
    const load = loadReportDataRef.current;
    if (!load) throw new Error(`ยังไม่ได้เชื่อม API โหลด${reportLabel}`);

    const result = await load(toShift);
    if (!result || !["A", "B", "C"].includes(result.case)) {
      throw new Error("Backend ส่งสถานะรายงานผลัดปลายทางไม่ถูกต้อง");
    }

    const targetDraft = result.case === "A"
      ? buildDraftFromCurrent(result.report, toShift)
      : result.case === "B"
        ? buildDraftFromPrevious(result.report, toShift)
        : buildEmptyCaseDraft(toShift);

    const prepared = prepareReportRef.current
      ? await prepareReportRef.current({
          case: result.case,
          guardDutyShift: toShift,
          draft: targetDraft,
        })
      : null;

    if (prepared && !prepared.documentNo?.trim()) {
      throw new Error("Backend ไม่ส่งเลขเอกสารของรายงานผลัดปลายทาง");
    }

    const serverDraft = prepared?.persistedDraft
      ? result.case === "A"
        ? preserveCurrentReportImages(prepared.persistedDraft, targetDraft)
        : prepared.persistedDraft
      : targetDraft;
    const siteStage = loadSiteDraftsRef.current
      ? await loadSiteDraftsRef.current(toShift)
      : null;
    const readyDraft = siteStage?.draft ?? serverDraft;
    if (!readyDraft || readyDraft.guardDutyShift !== toShift ||
        (siteStage && (!Array.isArray(siteStage.stagedSiteIds) ||
          !Number.isSafeInteger(siteStage.revision) || siteStage.revision < 0 ||
          !Array.isArray(readyDraft.sections?.["2"]) ||
          siteStage.stagedSiteIds.some((id) =>
            !readyDraft.sections["2"].some((row) => row.id === id))))) {
      throw new Error("ข้อมูลรายงานที่โหลดไม่ตรงกับผลัดปลายทาง");
    }

    // Commit all state changes only after target loading succeeds.
    preparedShiftSwitchRef.current = toShift;
    savedDraftRef.current = result.case === "A" ? serverDraft : null;
    draftBaselineRef.current = readyDraft;
    stageRevisionRef.current = siteStage?.revision ?? 0;
    setIsCurrentReportSaved(result.case === "A");
    setLastSaved(result.case === "C" ? null : result.last_saved);
    if (result.case === "A") setPersistedGuardDutyShift(toShift);
    // ผลัดเดิมที่บันทึกไว้ยังคงอยู่ แม้ขณะค้นหาข้อมูลต้นแบบ B/C
    setApprovedEditShift(null);
    loadedDraftRef.current = readyDraft;
    setDocumentNo(prepared?.documentNo.trim() ?? null);
    setStagedSiteIds(siteStage?.stagedSiteIds ?? []);
    setDraft(readyDraft);
    setSelectedSiteId(null);
    setEditor(null);
    setManpowerEditor(null);
    setPreviousLoadError("");
    setMessage("");
    setSaveSuccessOpen(false);
    setPendingShift(null);
    setShiftChangeError("");
  }

  /** No unsaved edits: load the selected shift without a confirmation modal. */
  async function switchGuardShiftWithoutSaving(toShift: GuardDutyShift): Promise<void> {
    if (shiftChangeBusy || loadingPrevious) return;
    setShiftChangeBusy(true);
    setShiftChangeError("");
    try {
      await loadAndSwitchToGuardShift(toShift);
    } catch (error) {
      // loadAndSwitchToGuardShift preserves the current draft on failure.
      setShiftChangeError(explainShiftSwitchError(error, toShift));
    } finally {
      setShiftChangeBusy(false);
    }
  }

  function shiftNameForMessage(shift: GuardDutyShift | undefined): string {
    return shift === "night" ? "ผลัดกลางคืน" : "ผลัดกลางวัน";
  }

  function explainShiftSwitchError(error: unknown, toShift: GuardDutyShift): string {
    const detail = error instanceof Error ? error.message : "ไม่สามารถโหลดข้อมูลผลัดปลายทางได้";
    if (detail.includes("Current report belongs to a different guard duty shift")) {
      return `ยังไม่สามารถเปิด${shiftNameForMessage(toShift)}ได้ เนื่องจาก Backend ปัจจุบันรองรับรายงานที่บันทึกแล้วเพียงผลัดเดียวต่อรายการเข้าตรวจ ข้อมูลผลัดเดิมยังคงอยู่ ไม่ได้ถูกเปลี่ยนหรือลบ`;
    }
    return detail;
  }

  /** Save only the current shift, WITHOUT changing its guard_duty_shift. */
  async function saveCurrentGuardShiftBeforeSwitch(): Promise<void> {
    if (!draft.guardDutyShift) throw new Error("กรุณาเลือกผลัด รปภ. ก่อนบันทึก");
    if (!onSave) throw new Error(`ยังไม่ได้เชื่อม API บันทึก${reportLabel}`);
    if (saveInFlightRef.current || busy || loadingPrevious || checkingSavedShift ||
        savedShiftError || previousLoadError) {
      throw new Error("ระบบยังไม่พร้อมบันทึกข้อมูล กรุณาลองอีกครั้ง");
    }

    const currentShift = draft.guardDutyShift;
    if (persistedGuardDutyShift && persistedGuardDutyShift !== currentShift) {
      throw new Error("รายงานนี้บันทึกผลัดอื่นไว้แล้ว กรุณายืนยันเปลี่ยนผลัดก่อนบันทึก");
    }
    const previous = savedDraftRef.current;
    if (!hasPlannedReportContent(draft) && previous === null) {
      throw new Error("ไม่มีข้อมูลรายงานให้บันทึก หากต้องการเปลี่ยนผลัดให้เลือก ‘ไม่ต้องการบันทึกข้อมูล’");
    }
    if (draft.headcounts.some((row) => !row.position.trim())) {
      setOpenSections((current) => ({ ...current, "1": true }));
      throw new Error("กรุณาระบุตำแหน่งของกำลังพลให้ครบทุกแถว");
    }
    if (draft.headcounts.some((row) => !row.unit?.trim())) {
      setOpenSections((current) => ({ ...current, "1": true }));
      throw new Error("กรุณาระบุหน่วยของกำลังพลให้ครบทุกแถว");
    }
    const invalidHeadcount = draft.headcounts.find((row) => row.absent > row.total);
    if (invalidHeadcount) {
      setOpenSections((current) => ({ ...current, "1": true }));
      throw new Error(`จำนวนขาดของตำแหน่ง ${invalidHeadcount.position} ต้องไม่มากกว่าจำนวนรวม`);
    }

    if (!validateRequiredGuardPhotos(draft)) {
      throw new RequiredGuardPhotoError();
    }

    assertPlannedPersonnelCodes(draft);
    const changes = previous ? makePlannedChanges(draft, previous) : undefined;
    // Even if the main report has no field changes, explicitly confirm any
    // persisted per-site drafts before leaving this shift.
    if (changes === null && stagedSiteIds.length === 0) return;

    saveInFlightRef.current = true;
    setBusy(true);
    try {
      await onSave(draft, changes);

      // Read fresh server-generated IDs so no temporary IDs leak to later saves.
      const load = loadReportDataRef.current;
      if (!load) throw new Error("บันทึกสำเร็จ แต่ไม่พบ API สำหรับโหลดรายการที่บันทึก");
      const result = await load(currentShift);
      if (result.case !== "A") {
        throw new Error("บันทึกสำเร็จ แต่ Backend ไม่คืนรายงานปัจจุบัน");
      }
      const syncedDraft = previous && changes
        ? reconcilePatchedIds(draft, result.report, changes)
        : reconcileSavedIds(draft, result.report);
      savedDraftRef.current = previous && changes
        ? savedBaselineWithPreviews(result.report, previous, syncedDraft, changes)
        : syncedDraft;
      setIsCurrentReportSaved(true);
      draftBaselineRef.current = syncedDraft;
      setStagedSiteIds([]);
      stageRevisionRef.current = 0;
      setLastSaved(result.last_saved);
      setPersistedGuardDutyShift(currentShift);
      setApprovedEditShift(currentShift);
      loadedDraftRef.current = syncedDraft;
      setDraft((current) => current.guardDutyShift === currentShift ? syncedDraft : current);
    } finally {
      saveInFlightRef.current = false;
      setBusy(false);
    }
  }

  async function handleSaveAndSwitch(toShift: GuardDutyShift): Promise<void> {
    if (!pendingShift || toShift !== pendingShift || shiftChangeBusy) return;
    if (requireSavedEditConfirmation()) {
      setPendingShift(null);
      return;
    }
    if (!hasPlannedReportContent(draft) && savedDraftRef.current === null) {
      setPendingShift(null);
      setValidationMode("empty-report");
      setValidationOpen(true);
      return;
    }
    const fromShift = draft.guardDutyShift;
    setShiftChangeBusy(true);
    setShiftChangeError("");
    let savedSuccessfully = false;
    try {
      await saveCurrentGuardShiftBeforeSwitch();
      savedSuccessfully = true;
      // โหลด A/B/C ของผลัดที่เลือกจริง ไม่แสดงข้อมูลของผลัดที่เพิ่งบันทึก
      await loadAndSwitchToGuardShift(toShift);
    } catch (error) {
      if (error instanceof RequiredGuardPhotoError) {
        setPendingShift(null);
        return;
      }
      const detail = explainShiftSwitchError(error, toShift);
      setShiftChangeError(savedSuccessfully
        ? `ข้อมูล${shiftNameForMessage(fromShift)}ได้รับการบันทึกแล้ว แต่ยังเปลี่ยนผลัดไม่ได้: ${detail}`
        : detail);
    } finally {
      setShiftChangeBusy(false);
    }
  }

  async function handleDiscardAndSwitch(toShift: GuardDutyShift): Promise<void> {
    if (!pendingShift || toShift !== pendingShift || shiftChangeBusy) return;
    setShiftChangeBusy(true);
    setShiftChangeError("");
    try {
      // ไม่บันทึกข้อมูลค้าง และค้นหา A/B/C ของผลัดปลายทางจริง
      // ถ้าโหลดไม่สำเร็จ ให้คงข้อมูลบนหน้าจอเดิมไว้โดยไม่เปลี่ยนฐานข้อมูล
      await loadAndSwitchToGuardShift(toShift);
    } catch (error) {
      setShiftChangeError(explainShiftSwitchError(error, toShift));
    } finally {
      setShiftChangeBusy(false);
    }
  }

  /**
   * Correction is different from switching the selected report.
   * All three choices update the guard_shift_id on the SAME saved report;
   * the discard choice never saves or deletes the unsaved form edits.
   */
  async function performSavedShiftCorrection(
    choice: "confirm" | "save" | "discard",
    requestedToShift?: GuardDutyShift,
  ): Promise<void> {
    const fromShift = savedDraftRef.current?.guardDutyShift;
    const toShift = requestedToShift ?? correctionTargetShift;
    if (!isCurrentReportSaved || !fromShift || !toShift ||
        toShift !== correctionTargetShift || fromShift === toShift) return;

    if (!onChangeGuardShift) {
      setCorrectionError("ยังไม่ได้เชื่อม API สำหรับแก้ไขผลัดที่บันทึกผิด");
      return;
    }
    // The two explicit choices are available when the form has unsaved edits.
    // The ordinary confirm choice must never silently discard those edits.
    if (choice === "confirm" && hasUnsavedShiftChanges) {
      setCorrectionError("มีข้อมูลที่ยังไม่ได้บันทึก กรุณาเลือกวิธีดำเนินการ");
      return;
    }
    if (formLocked || correctionBusy || pendingShift || saveInFlightRef.current) return;
    if (choice === "save" &&
        !hasPlannedReportContent(draft) && savedDraftRef.current === null) {
      setCorrectionTargetShift(null);
      setValidationMode("empty-report");
      setValidationOpen(true);
      return;
    }

    setCorrectionBusy(true);
    setCorrectionError("");
    let latestSaved = false;
    try {
      if (choice === "save") {
        // Save existing report under its CURRENT shift first. This must not
        // change guard_shift_id; only the following correction call may do so.
        await saveCurrentGuardShiftBeforeSwitch();
        latestSaved = true;
      }

      // For "discard", use the last persisted state, NOT the edited draft.
      const persisted = savedDraftRef.current;
      if (!persisted || persisted.guardDutyShift !== fromShift) {
        throw new Error("ไม่พบข้อมูลรายงานที่บันทึกไว้สำหรับแก้ไขผลัด กรุณาโหลดรายงานใหม่");
      }

      // Only change the stored report shift after any requested save succeeds.
      await onChangeGuardShift(fromShift, toShift);

      const corrected: OnPlanReportDraft = { ...persisted, guardDutyShift: toShift };
      savedDraftRef.current = corrected;
      draftBaselineRef.current = corrected;
      stageRevisionRef.current = 0;
      setStagedSiteIds([]);
      loadedDraftRef.current = corrected;
      setIsCurrentReportSaved(true);
      setLastSaved(undefined); // หลังเปลี่ยนผลัด ให้โหลด metadata ของผลัดใหม่อีกครั้ง
      setPersistedGuardDutyShift(toShift);
      setApprovedEditShift(null);
      setDraft(corrected);
      setCorrectionTargetShift(null);
      setPreviousLoadError("");
      setMessage("");
      // แจ้งเปลี่ยนผลัดสำเร็จ หลัง Backend ยืนยันการแก้ผลัดของรายงานเดิมแล้วเท่านั้น
      setShiftSuccessTarget(toShift);
      // The existing load effect will fetch Case A of the corrected shift.
    } catch (cause) {
      if (cause instanceof RequiredGuardPhotoError) {
        setCorrectionTargetShift(null);
        return;
      }
      const detail = cause instanceof Error && cause.message
        ? cause.message : "แก้ไขผลัดที่บันทึกผิดไม่สำเร็จ";
      setCorrectionError(latestSaved
        ? `บันทึกข้อมูลล่าสุดแล้ว แต่ยังแก้ไขผลัดไม่สำเร็จ: ${detail}`
        : detail);
      // On failure, preserve the current shift and the user's form edits.
      // A successful save may already have been committed; never roll it back
      // in the UI by writing an old draft back to the backend.
    } finally {
      setCorrectionBusy(false);
    }
  }

  async function confirmSavedShiftCorrection(): Promise<void> {
    await performSavedShiftCorrection("confirm");
  }

  async function handleSaveAndCorrect(toShift: GuardDutyShift): Promise<void> {
    await performSavedShiftCorrection("save", toShift);
  }

  async function handleDiscardAndCorrect(toShift: GuardDutyShift): Promise<void> {
    await performSavedShiftCorrection("discard", toShift);
  }

  function toggle(section: SectionId) {
    setOpenSections((current) => ({ ...current, [section]: !current[section] }));
  }

  function updateHeadcount(index: number, field: "total" | "absent", value: number) {
    if (savedEditNotApproved) return;
    setDraft((current) => ({
      ...current,
      headcounts: current.headcounts.map((row, rowIndex) =>
        rowIndex === index ? { ...row, [field]: value } : row,
      ),
    }));
    setMessage("");
  }

  function showShiftRequiredModal() {
    setMessage("");
    setValidationMode("select-shift");
    setValidationOpen(true);
  }

  // เพิ่ม/แก้ไข/ลบกำลังพลผ่าน PlanManpowerModal
  function openManpowerEditor(rowId: string | null = null) {
    if (rowId === null && !draft.guardDutyShift && !addRowLocked) {
      showShiftRequiredModal();
      return;
    }
    if (formLocked) return;
    const open = () => {
      if (rowId === null) {
        setManpowerPositions([]);
        setManpowerPositionsError("");
        setManpowerPositionsLoading(true);
      }
      setManpowerEditor({ rowId });
      setMessage("");
    };
    if (requireSavedEditConfirmation(open)) return;
    open();
  }

  function addManpowerPositionsFromModal(values: PlanManpowerModalValue[]) {
    if (!addingManpower || formLocked || manpowerPositionsLoading || manpowerPositionsError) {
      throw new Error("ระบบยังไม่พร้อมเพิ่มตำแหน่งกำลังพล");
    }
    if (!values.length) return;

    const existingIds = new Set(draft.headcounts.map((row) => row.personnel_position_id));
    const existingNames = new Set(draft.headcounts.map((row) => row.position.trim().toLowerCase()));
    const master = new Map(manpowerPositions.map((row) => [row.personnel_position_id, row]));
    const newRows: HeadcountRow[] = [];

    for (const value of values) {
      const id = value.personnel_position_id;
      const position = id == null ? undefined : master.get(id);
      if (!position || !position.is_active || position.mark_flag) {
        throw new Error("ไม่พบตำแหน่งกำลังพลที่เปิดใช้งาน กรุณาเปิดรายการใหม่");
      }
      const name = position.position_name.trim().toLowerCase();
      if (existingIds.has(position.personnel_position_id) || existingNames.has(name)) {
        throw new Error(`มีตำแหน่ง ${position.position_name} ในรายงานแล้ว`);
      }
      existingIds.add(position.personnel_position_id);
      existingNames.add(name);
      newRows.push({
        id: nextRowId(),
        personnel_position_id: position.personnel_position_id,
        position: position.position_name,
        total: 0,
        absent: 0,
        unit: "คน",
      });
    }

    // เพิ่มในฟอร์มเท่านั้น การบันทึกจริงยังใช้ Draft API เดิม
    setDraft((current) => ({
      ...current,
      headcounts: [...current.headcounts, ...newRows],
    }));
    setManpowerEditor(null);
    setMessage("");
  }

  function saveManpowerFromModal(value: PlanManpowerModalValue) {
    if (!manpowerEditor || manpowerEditor.rowId === null) return;

    setDraft((current) => ({
      ...current,
      headcounts: current.headcounts.map((row) =>
        row.id === manpowerEditor.rowId
          ? { ...row, ...value, personnel_position_id: row.personnel_position_id ?? null }
          : row,
      ),
    }));
    setManpowerEditor(null);
    setMessage("");
  }

  function removeHeadcountRow(rowId: string) {
    if (requireSavedEditConfirmation(() => removeHeadcountRowNow(rowId))) return;
    removeHeadcountRowNow(rowId);
  }

  function removeHeadcountRowNow(rowId: string) {
    setDraft((current) => ({
      ...current,
      headcounts: current.headcounts.filter((row) => row.id !== rowId),
    }));
    setMessage("");
  }

  function openEditor(group: GroupNo, rowId: string | null = null) {
    if (rowId === null && !draft.guardDutyShift && !addRowLocked) {
      showShiftRequiredModal();
      return;
    }
    if (formLocked) return;
    if (requireSavedEditConfirmation(() => openEditorNow(group, rowId))) return;
    openEditorNow(group, rowId);
  }

  function openEditorNow(group: GroupNo, rowId: string | null = null) {
    // ข้อ 2: กด "แก้ไข" ของจุดตรวจที่มีอยู่ ต้องเปิด Modal รายละเอียด 2.x.1
    // ส่วน "+ กดเพิ่มข้อมูล" (rowId === null) ยังใช้ PlanSiteModal เหมือนเดิม
    if (group === "2" && rowId !== null) {
      openSiteDetailNow(rowId);
      return;
    }

    if (group === "appearance" || group === "staffing") {
      if (!selectedSiteId) return;
      setEditor({ kind: "detail", detailType: group, siteId: selectedSiteId, rowId });
    } else {
      setEditor({ kind: "item", sectionNo: group, rowId });
    }
  }

  function updateRows(group: GroupNo, transform: (rows: ReportRow[]) => ReportRow[]) {
    setDraft((current) => {
      if (group === "appearance" || group === "staffing") {
        if (!selectedSiteId) return current;
        const details = current.siteDetails[selectedSiteId] ?? { appearance: [], staffing: [] };
        return {
          ...current,
          siteDetails: {
            ...current.siteDetails,
            [selectedSiteId]: { ...details, [group]: transform(details[group]) },
          },
        };
      }
      return {
        ...current,
        sections: { ...current.sections, [group]: transform(current.sections[group]) },
      };
    });
  }

  function saveItemFromModal(value: string) {
    if (!editor || editor.kind !== "item") return;

    updateRows(editor.sectionNo, (rows) =>
      editor.rowId
        ? rows.map((row) => (row.id === editor.rowId ? { ...row, text: value } : row))
        : [...rows, { id: nextRowId(), text: value }],
    );
    setEditor(null);
    setMessage("");
  }

  // หัวข้อ 2: เพิ่ม/แก้ไขจุดรักษาการณ์ พร้อมหมายเหตุและรูปที่ถ่ายในรอบนี้
  function saveSiteFromModal(value: PlanSiteModalValue) {
    if (!editor || editor.kind !== "item" || editor.sectionNo !== "2") return;
    updateRows("2", (rows) =>
      editor.rowId
        ? rows.map((row) => row.id === editor.rowId
          ? { ...row, text: value.text, detail: value.detail, imageDataUrl: value.imageDataUrl }
          : row)
        : [...rows, { id: nextRowId(), text: value.text, detail: value.detail, imageDataUrl: value.imageDataUrl }],
    );
    setEditor(null);
    setMessage("");
  }

  function saveDetailFromModal(value: PlanDetailModalValue) {
    if (!editor || editor.kind !== "detail") return;
    const { siteId, detailType, rowId } = editor;
    const text = detailType === "staffing"
      ? [[value.namePrefix, value.staffName].filter(Boolean).join(" "), value.position]
          .filter(Boolean).join(" - ") +
        (value.detail ? ` (${value.detail})` : "")
      : value.detail;

    setDraft((current) => {
      const details = current.siteDetails[siteId] ?? { appearance: [], staffing: [] };
      const rows = details[detailType];
      const nextRows = rowId
        ? rows.map((row) =>
            row.id === rowId
              ? {
                  ...replacePlannedPersonnelCode(row, value.personnelCode),
                  text,
                  detail: value.detail,
                  staffName: value.staffName,
                  appearanceIssue: value.appearanceIssue,
                  namePrefix: value.namePrefix ?? "",
                  position: value.position,
                  // หากไม่ได้ถ่ายรูปใหม่ขณะแก้ไข ให้คงรูปใน draft เดิม
                  imageDataUrl: value.imageDataUrl ?? row.imageDataUrl ?? null,
                }
              : row,
          )
        : [
            ...rows,
            {
              id: nextRowId(),
              text,
              detail: value.detail,
              staffName: value.staffName,
              personnelCode: value.personnelCode,
              appearanceIssue: value.appearanceIssue,
              namePrefix: value.namePrefix ?? "",
              position: value.position,
              imageDataUrl: value.imageDataUrl,
            },
          ];

      return {
        ...current,
        siteDetails: {
          ...current.siteDetails,
          [siteId]: { ...details, [detailType]: nextRows },
        },
      };
    });
    setEditor(null);
    setMessage("");
  }

  function removeRow(group: GroupNo, rowId: string) {
    if (requireSavedEditConfirmation(() => removeRowNow(group, rowId))) return;
    removeRowNow(group, rowId);
  }

  function removeRowNow(group: GroupNo, rowId: string) {
    // When the last guard is removed from a site that allows entry, require
    // the operator to choose the site-access permission again. Do not reset
    // "deny-entry-photo": a site may legitimately have no guard to inspect.
    if (group === "staffing") {
      setDraft((current) => {
        if (!selectedSiteId) return current;
        const details = current.siteDetails[selectedSiteId];
        if (!details?.staffing.some((row) => row.id === rowId)) return current;

        const remainingStaffing = details.staffing.filter((row) => row.id !== rowId);
        const siteAccessPermissions = { ...(current.siteAccessPermissions ?? {}) };
        if (remainingStaffing.length === 0 &&
            siteAccessPermissions[selectedSiteId] !== "deny-entry-photo") {
          delete siteAccessPermissions[selectedSiteId];
        }

        return {
          ...current,
          siteDetails: {
            ...current.siteDetails,
            [selectedSiteId]: { ...details, staffing: remainingStaffing },
          },
          siteAccessPermissions,
        };
      });
      setMessage("");
      return;
    }

    updateRows(group, (rows) => rows.filter((row) => row.id !== rowId));
    setMessage("");
    if (group === "2") {
      setStagedSiteIds((current) => current.filter((id) => id !== rowId));
      setDraft((current) => {
        const nextDetails = { ...current.siteDetails };
        const nextPermissions = { ...(current.siteAccessPermissions ?? {}) };
        delete nextDetails[rowId];
        delete nextPermissions[rowId];
        return {
          ...current,
          siteDetails: nextDetails,
          siteAccessPermissions: nextPermissions,
        };
      });
    }
  }

  function renderRows(group: GroupNo, rows: ReportRow[]) {
    return (
      <>
        <button className={styles.addRow} type="button" disabled={addRowLocked} onClick={() => openEditor(group)}>
          + กดเพิ่มข้อมูล
        </button>
        <table className={styles.detailTable}>
          <tbody>
            {rows.map((row, index) => (
              <tr key={row.id}>
                <td className={styles.rowNumber}>
                  {group === "appearance" || group === "staffing"
                    ? index + 1
                    : `${group}.${index + 1}`}
                </td>
                <td>
                  {group === "2" ? (
                    <>
                      <div className={styles.siteNameWithPermission}>
                        <button
                          type="button"
                          className={styles.siteLink}
                          onClick={() => openSiteDetail(row.id)}
                        >
                          {row.text}
                        </button>
                        <span
                          style={{
                            display: "inline-flex",
                            flexDirection: "column",
                            alignItems: "center",
                            gap: 2,
                            minWidth: 0,
                          }}
                        >
                          <SiteAccessStatusIcon permission={draft.siteAccessPermissions?.[row.id]} />
                          {draft.siteAccessPermissions?.[row.id] == null ? (
                            <span
                              style={{ color: "#dc2626", fontSize: 11, lineHeight: 1.3, textAlign: "center" }}
                            >
                              ข้อมูลไม่สมบูรณ์
                            </span>
                          ) : draft.siteAccessPermissions[row.id] === "allow-entry-photo" &&
                            findMissingGuardPhotos(draft, row.id).length > 0 ? (
                            <span
                              style={{ color: "#dc2626", fontSize: 11, lineHeight: 1.3, textAlign: "center" }}
                            >
                              ยังไม่ถ่ายรูปรปภ.
                            </span>
                          ) : null}
                        </span>
                      </div>
                      {row.detail && <div className={styles.staffingSummary}>{row.detail}</div>}
                      {row.imageDataUrl && (
                        <img
                          className={styles.staffingThumbnail}
                          src={row.imageDataUrl}
                          alt={`รูปถ่ายจุดรักษาการณ์ ${row.text}`}
                        />
                      )}
                    </>
                  ) : (
                    row.text
                  )}
                </td>
                <td className={styles.actionCell}>
                  <button className={styles.editLink} type="button" onClick={() => openEditor(group, row.id)}>
                    แก้ไข
                  </button>
                </td>
                <td className={styles.actionCell}>
                  <button className={styles.deleteLink} type="button" onClick={() => removeRow(group, row.id)}>
                    ลบ
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </>
    );
  }

  function renderSection(id: SectionId, heading: string, content: ReactNode, color: "blue" | "red" | "yellow" | "gray" = "blue") {
    return (
      <section className={styles.section} key={id}>
        <button
          className={`${styles.sectionHeader} ${color === "red" ? styles.redHeader : color === "yellow" ? styles.yellowHeader : ""}`}
          style={color === "gray" ? { backgroundColor: "#6b6b6b", color: "#fff" } : undefined}
          type="button"
          aria-expanded={openSections[id]}
          onClick={() => toggle(id)}
        >
          <span>{heading}</span>
          <Arrow open={openSections[id]} />
        </button>
        {openSections[id] && <div className={styles.sectionBody}>{content}</div>}
      </section>
    );
  }

  async function save(
    kind: "save" | "checkout",
    siteRename?: { siteId: string; siteName: string },
  ): Promise<boolean> {
    // Supplemental reports must never trigger the planned checkout flow.
    if (isSupplemental && kind === "checkout") return false;
    if (!draft.guardDutyShift) {
      setMessage("กรุณาเลือกผลัดที่รปภ. ปฏิบัติงานก่อนบันทึกรายงาน");
      return false;
    }
    if (formLocked || saveInFlightRef.current) return false;
    // หากค้นหาต่างผลัดหรือเปิดรายงานที่บันทึกแล้ว ต้องยืนยันก่อนบันทึก
    // ห้ามเรียก API save ใน callback ของ Modal อัตโนมัติ (ผู้ใช้ต้องกดบันทึกอีกครั้ง)
    if (requireSavedEditConfirmation()) return false;

    // ชื่อจุดที่แก้ใน modal ยังไม่เข้าถึง state จนกว่าจะ render รอบถัดไป
    const draftToSave = siteRename
      ? {
          ...draft,
          sections: {
            ...draft.sections,
            "2": draft.sections["2"].map((row) =>
              row.id === siteRename.siteId
                ? { ...row, text: siteRename.siteName.trim() }
                : row,
            ),
          },
        }
      : draft;

    // ตรวจรหัสที่ขัดแย้งจากแบบร่างเก่า ก่อนส่งรายงานหลักหรือออกงาน
    // ยังอนุญาตให้เก็บแบบร่างรายป้อมใน IndexedDB โดยไม่ทำข้อมูลที่กรอกไว้หาย
    if (!siteRename) {
      try {
        assertPlannedPersonnelCodes(draftToSave);
      } catch (error) {
        setMessage(error instanceof Error ? error.message : "กรุณาตรวจสอบรหัส รปภ.");
        return false;
      }
    }

    // ปุ่มในหน้าย่อยตรวจเฉพาะป้อมนั้น; ปุ่มบันทึกรายงานหลัก/ออกงานตรวจทุกป้อม
    // รูปจากต้นแบบ Case B ไม่ถูกคัดลอกมา จึงต้องถ่ายจริงในรอบตรวจปัจจุบัน
    if (!validateRequiredGuardPhotos(draftToSave, siteRename?.siteId)) {
      if (siteBackConfirmOpen) setSiteBackConfirmOpen(false);
      return false;
    }

    // หน้ารายละเอียดจุดรักษาการณ์ต้องเลือกสิทธิ์และมีกำลังพล
    // หน้าหลักยังบันทึกชื่อจุดรักษาการณ์ล่วงหน้าได้ หากไม่ใช่กรณีที่บังคับรูป
    if (siteRename && hasIncompleteGuardSite(draftToSave, siteRename.siteId)) {
      if (siteBackConfirmOpen) setSiteBackConfirmOpen(false);
      setMessage("");
      setValidationMode("save");
      setValidationOpen(true);
      return false;
    }

    // ฟอร์มใหม่ที่ว่างทั้งหมดต้องแจ้งเตือน; รายงานที่เคยบันทึกแล้วลบรายการได้
    if (!hasPlannedReportContent(draftToSave) && savedDraftRef.current === null) {
      setMessage("");
      setValidationMode("empty-report");
      setValidationOpen(true);
      return false;
    }
    // Site Stage Save: persist to IndexedDB in this browser, NOT to server report tables.
    // Do not block on other sites' photos; final save still validates all sites.
    if (siteRename) {
      const savedSiteSnapshot = snapshotSite(draftToSave, siteRename.siteId);
      if (!savedSiteSnapshot) {
        setMessage("ไม่พบข้อมูลจุดรักษาการณ์ที่ต้องการบันทึกแบบร่าง");
        return false;
      }
      if (!onSaveSiteDraft) {
        setMessage("ยังไม่ได้เชื่อมการบันทึกแบบร่างด้วย IndexedDB กรุณาตรวจสอบ App.tsx");
        return false;
      }
      saveInFlightRef.current = true;
      setBusy(true);
      setMessage("");
      try {
        const stageBaseline = draftBaselineRef.current ?? savedDraftRef.current ?? loadedDraftRef.current;
        if (!stageBaseline) {
          throw new Error("ไม่พบข้อมูลตั้งต้นสำหรับบันทึกแบบร่าง กรุณาโหลดรายงานใหม่");
        }
        const siteStagePayload = onlySelectedSiteForStage(draftToSave, stageBaseline, siteRename.siteId);
        const persisted = await onSaveSiteDraft(
          siteStagePayload, siteRename.siteId, stageRevisionRef.current,
        );
        if (!persisted ||
            !Array.isArray(persisted.stagedSiteIds) ||
            !persisted.stagedSiteIds.includes(siteRename.siteId) ||
            !Number.isSafeInteger(persisted.revision) ||
            persisted.revision <= stageRevisionRef.current ||
            persisted.draft?.guardDutyShift !== draftToSave.guardDutyShift) {
          throw new Error("IndexedDB ไม่ยืนยันการบันทึกแบบร่างของจุดรักษาการณ์นี้");
        }
        const storedSiteSnapshot = snapshotSite(persisted.draft, siteRename.siteId);
        if (!storedSiteSnapshot || !sameValue(
          {
            row: savedSiteSnapshot.row,
            details: savedSiteSnapshot.details,
            permission: savedSiteSnapshot.permission,
          },
          {
            row: storedSiteSnapshot.row,
            details: storedSiteSnapshot.details,
            permission: storedSiteSnapshot.permission,
          },
        )) {
          throw new Error("ข้อมูลจุดรักษาการณ์ที่เก็บใน IndexedDB ไม่ตรงกับข้อมูลที่กดบันทึก");
        }
        stageRevisionRef.current = persisted.revision;
        draftBaselineRef.current = baselineAfterSiteDraftSave(
          draftBaselineRef.current ?? savedDraftRef.current ?? loadedDraftRef.current ?? draftToSave,
          draftToSave,
          siteRename.siteId,
        );
        setDraft(draftToSave);
        siteEntrySnapshotRef.current = savedSiteSnapshot;
        sitePendingNameRef.current = null;
        setStagedSiteIds(persisted.stagedSiteIds);
        if (!siteBackConfirmOpen) {
          setSiteDraftSuccess(true);
          setReturnAfterMainSave(false);
          setSaveSuccessOpen(true);
        }
        return true;
      } catch (error) {
        setMessage(error instanceof Error ? error.message : "บันทึกแบบร่างลง IndexedDB ในเครื่องไม่สำเร็จ");
        return false;
      } finally {
        saveInFlightRef.current = false;
        setBusy(false);
      }
    }

    // Case B: ข้อมูลต้นแบบใช้สำหรับการบันทึกจากหน้ารายงานหลักเท่านั้น
    // Case C ที่ว่างทั้งฟอร์มยังถูกป้องกันโดย hasPlannedReportContent ด้านบน

    // การบันทึกจากหน้ารายงานหลักยังตรวจข้อมูลหัวข้อ 1 ตามเดิม
    if (!siteRename || savedDraftRef.current === null) {
      const missingPosition = draft.headcounts.find((row) => !row.position.trim());
      if (missingPosition) {
        setOpenSections((current) => ({ ...current, "1": true }));
        setMessage("กรุณาระบุตำแหน่งของกำลังพลให้ครบทุกแถว");
        return false;
      }

      const missingUnit = draft.headcounts.find((row) => !row.unit?.trim());
      if (missingUnit) {
        setOpenSections((current) => ({ ...current, "1": true }));
        setMessage("กรุณาระบุหน่วยของกำลังพลให้ครบทุกแถว");
        return false;
      }

      const invalidRow = draft.headcounts.find((row) => row.absent > row.total);
      if (invalidRow) {
        setOpenSections((current) => ({ ...current, "1": true }));
        setMessage(`จำนวนขาดของตำแหน่ง ${invalidRow.position} ต้องไม่มากกว่าจำนวนรวม`);
        return false;
      }
    }

    const callback = kind === "save" ? onSave : onSaveAndCheckout;
    setSiteDraftSuccess(false);
    if (!callback) {
      setMessage("ต้นแบบ UI: ยังไม่ได้เชื่อมต่อการบันทึกหรือการลงเวลาออกงานกับ Backend");
      return false;
    }
    saveInFlightRef.current = true;
    setBusy(true);
    setMessage("");
    try {
      const previous = savedDraftRef.current;
      // The site-detail save returns above; this branch only saves the main report.
      const changes = previous
        ? makePlannedChanges(draftToSave, previous)
        : undefined;
      // No field differences may remain even when a persisted stage needs finalizing.
      if (changes !== null || kind === "checkout" || stagedSiteIds.length > 0) {
        await callback(draftToSave, changes);
      }
      if (kind === "save") {
        try {
          if (changes === null) {
            // ไม่มีข้อมูลเปลี่ยนจากฐานข้อมูลแล้ว จึงไม่เหลือแบบร่างค้างส่ง
            setStagedSiteIds([]);
            stageRevisionRef.current = 0;
            draftBaselineRef.current = draftToSave;
            // Main-report save only; site-detail stage saves return earlier.
            if (!siteBackConfirmOpen) {
              setReturnAfterMainSave(!siteRename && Boolean(returnAfterSave));
              setSaveSuccessOpen(true);
            }
            return true;
          }
          const load = loadReportDataRef.current;
          if (!load || !draftToSave.guardDutyShift) {
            throw new Error("ไม่พบ API สำหรับโหลด ID รายงานที่บันทึก");
          }
          const saved = await load(draftToSave.guardDutyShift);
          if (saved.case !== "A") {
            throw new Error("Backend ไม่ส่งรายงานปัจจุบันหลังบันทึก");
          }
          const readyDraft = previous && changes
            ? reconcilePatchedIds(draftToSave, saved.report, changes)
            : reconcileSavedIds(draftToSave, saved.report);
          savedDraftRef.current = previous && changes
            ? savedBaselineWithPreviews(saved.report, previous, readyDraft, changes)
            : readyDraft;
          setIsCurrentReportSaved(true);
          draftBaselineRef.current = readyDraft;
          setStagedSiteIds([]);
          stageRevisionRef.current = 0;
          setSiteDraftSuccess(false);
          setLastSaved(saved.last_saved);
          setPersistedGuardDutyShift(readyDraft.guardDutyShift ?? null);
          setDraft((current) =>
            current.guardDutyShift === readyDraft.guardDutyShift ? readyDraft : current,
          );
          // Main-report save completes here; site stage saves return earlier.
          if (!siteBackConfirmOpen) {
            setReturnAfterMainSave(!siteRename && Boolean(returnAfterSave));
            setSaveSuccessOpen(true);
          }
          return true;
        } catch (syncError) {
          // ฐานข้อมูลบันทึกแล้ว แต่ ID ชั่วคราวในฟอร์มยังใช้ซ้ำไม่ได้
          setSelectedSiteId(null);
          setPreviousLoadError(
            "บันทึกรายงานแล้ว แต่โหลด ID รายการล่าสุดไม่สำเร็จ " +
            "กรุณากด ‘ลองโหลดอีกครั้ง’ ก่อนบันทึกซ้ำ: " +
            (syncError instanceof Error ? syncError.message : "ไม่ทราบสาเหตุ"),
          );
          return false;
        }
      }
      return true;
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "บันทึกข้อมูลไม่สำเร็จ");
      return false;
    } finally {
      saveInFlightRef.current = false;
      setBusy(false);
    }
  }

  return (
    <main className="guts-bg">
      <div className="guts-home">
        <section className={`guts-home-card ${styles.pageCard}`} aria-label={`บันทึก${reportLabel}`}>
          {/* ใช้ Header เดิมของ GUTS-ESS Phase 2 เท่านั้น */}
          <Header empCode={empCode} displayName={displayName} />
          <h2 className={styles.pageTitle}>หน้าจอ - บันทึกรายงาน ({isSupplemental ? "เสริม/ซ่อม" : "ตามแผน"})</h2>
          {(unitDisplay || routeLabel) && (
            <div className={styles.unitStatus}>
              {unitDisplay && <div>{unitDisplay}</div>}
              {routeLabel && <div>{routeLabel}</div>}
            </div>
          )}
          {documentNo && (
            <div className={styles.unitStatus} aria-label="รหัสอ้างอิงเอกสาร">
              รหัสอ้างอิงเอกสาร: <strong>{documentNo}</strong>
            </div>
          )}

          <fieldset className={styles.guardShiftFieldset} disabled={busy || loadingPrevious || shiftChangeBusy || correctionBusy || checkingSavedShift || Boolean(savedShiftError)}>
            <legend className={styles.guardShiftLegend}>ค้นหาผลัดรปภ. ที่ต้องการทำรายการก่อนทุกครั้ง</legend>
            <div className={styles.guardShiftChoices}>
              <label className={styles.guardShiftChoice}>
                <input
                  type="radio"
                  name="guardDutyShift"
                  value="day"
                  checked={radioGuardShift === "day"}
                  onChange={() => selectGuardDutyShift("day")}
                />
                ผลัดกลางวัน
              </label>
              <label className={styles.guardShiftChoice}>
                <input
                  type="radio"
                  name="guardDutyShift"
                  value="night"
                  checked={radioGuardShift === "night"}
                  onChange={() => selectGuardDutyShift("night")}
                />
                ผลัดกลางคืน
              </label>
            </div>
          </fieldset>

          {savedShiftError && (
            <div className={styles.status} role="alert">
              {savedShiftError}{" "}
              <button
                type="button"
                onClick={() => {
                  setCheckingSavedShift(true);
                  setSavedShiftRetry((count) => count + 1);
                }}
              >
                ลองโหลดอีกครั้ง
              </button>
            </div>
          )}

          {/* A direct shift switch has no confirmation modal; keep errors visible here. */}
          {shiftChangeError && pendingShift === null && (
            <div className={styles.status} role="alert">{shiftChangeError}</div>
          )}

          {previousLoadError && (
            <div className={styles.status} role="alert">
              {previousLoadError}{" "}
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setLoadingPrevious(true);
                  setPreviousLoadError("");
                  setReloadPreviousCount((count) => count + 1);
                }}
              >
                ลองโหลดอีกครั้ง
              </button>
            </div>
          )}

          {/* ข้อมูลการบันทึกล่าสุดของผลัดที่เลือก: แสดงเป็นข้อความ ไม่มีกรอบ */}
          <div
            role="status"
            aria-live="polite"
            style={{
              margin: "8px 0",
              color: "#16344d",
              fontSize: 13,
              lineHeight: 1.65,
            }}
          >
            {!radioGuardShift ? (
              <div>กรุณาเลือกผลัด รปภ.</div>
            ) : loadingPrevious || shiftChangeBusy || correctionBusy ? (
              <div>กำลังตรวจสอบข้อมูล...</div>
            ) : previousLoadError || shiftChangeError ? (
              <div>ไม่สามารถตรวจสอบข้อมูลการบันทึกล่าสุดได้</div>
            ) : lastSaved === undefined ? (
              <div>ยังไม่ได้รับข้อมูลการบันทึกล่าสุดจาก Backend</div>
            ) : lastSaved === null ? (
              <div>ยังไม่มีข้อมูล</div>
            ) : (
              <>
                <div>
                  {radioGuardShift === "day" ? "ผลัดกลางวัน" : "ผลัดกลางคืน"}{" "}
                  {formatPlannedSavedAt(lastSaved.saved_at)}
                </div>
                <div>
                  บันทึกโดย: {lastSaved.saved_by_code || "ไม่ทราบรหัส"}
                  {lastSaved.saved_by_name?.trim() ? ` - ${lastSaved.saved_by_name.trim()}` : ""}
                </div>
              </>
            )}
          </div>

          <div
            className={styles.formCard}
            style={{ minWidth: 0, margin: 0, padding: 0, boxSizing: "border-box" }}
          >
            {renderSection(
              "1",
              "1. ยอดรวมกำลังพล",
              <>
                {/* แสดงตัวแก้ผลัดเฉพาะรายงานปัจจุบันที่บันทึกแล้ว (Case A) */}
                {isCurrentReportSaved && savedForShiftChange && (
                  <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--plan-border)" }}>
                    <label
                      htmlFor="correct-saved-guard-duty-shift"
                      className={styles.guardShiftEditLabel}
                    >
                      แก้ไขข้อมูลผลัดที่รปภ. ปฏิบัติงาน
                    </label>
                    <select
                      id="correct-saved-guard-duty-shift"
                      name="correctSavedGuardDutyShift"
                      value={savedForShiftChange.guardDutyShift ?? ""}
                      disabled={formLocked || !onChangeGuardShift ||
                        pendingShift !== null || correctionTargetShift !== null}
                      onChange={(event) => {
                        const nextShift = event.currentTarget.value;
                        if ((nextShift === "day" || nextShift === "night") &&
                            nextShift !== savedForShiftChange.guardDutyShift) {
                          setCorrectionError("");
                          setCorrectionTargetShift(nextShift);
                        }
                      }}
                      className={styles.guardShiftEditSelect}
                      aria-label="เลือกผลัดที่ต้องการแก้ไขกรณีบันทึกผลัดผิด"
                    >
                      <option value="" disabled>โปรดเลือก</option>
                      <option value="day">ผลัดกลางวัน</option>
                      <option value="night">ผลัดกลางคืน</option>
                    </select>
                  </div>
                )}
                <fieldset
                  disabled={addRowLocked}
                  style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}
                >
                <button
                  className={styles.addRow}
                  type="button"
                  disabled={addRowLocked}
                  onClick={() => openManpowerEditor()}
                >
                  + กดเพิ่มข้อมูล
                </button>
                <table className={styles.headcountTable}>
                  <thead>
                    <tr>
                      <th>ลำดับ</th>
                      <th>ตำแหน่ง</th>
                      <th>รวม</th>
                      <th className={styles.absentHeader}>ขาดจุด</th>
                      <th>หน่วย</th>
                    </tr>
                  </thead>
                  <tbody>
                    {draft.headcounts.map((row, index) => (
                      <tr key={row.id ?? `${row.position}-${index}`}>
                        <td>1.{index + 1}</td>
                        <td>
                          <button
                            type="button"
                            className={styles.editLink}
                            disabled={formLocked}
                            aria-label={`แก้ไขหรือลบตำแหน่ง ${row.position}`}
                            onClick={() => openManpowerEditor(row.id ?? null)}
                          >
                            {row.position}
                          </button>
                        </td>
                        <td>
                          <HeadcountNumberInput
                            value={row.total}
                            label={`จำนวนรวม ${row.position}`}
                            disabled={formLocked}
                            lockedForConfirmation={savedEditNotApproved}
                            onRequestEdit={() => { void requireSavedEditConfirmation(); }}
                            onChange={(value) => updateHeadcount(index, "total", value)}
                          />
                        </td>
                        <td className={row.absent > 0 ? styles.absentValue : ""}>
                          <HeadcountNumberInput
                            value={row.absent}
                            label={`จำนวนขาด ${row.position}`}
                            disabled={formLocked}
                            lockedForConfirmation={savedEditNotApproved}
                            onRequestEdit={() => { void requireSavedEditConfirmation(); }}
                            invalid={row.absent > row.total}
                            onChange={(value) => updateHeadcount(index, "absent", value)}
                          />
                        </td>
                        <td>{row.unit ?? "คน"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {draft.headcounts.some((row) => row.absent > row.total) && (
                  <p className={styles.headcountError} role="alert">
                    จำนวนขาดต้องไม่มากกว่าจำนวนรวม
                  </p>
                )}
                <div className={styles.note}>
                  <div className={styles.noteHeading}>
                    <label htmlFor="headcount-note" className={styles.headcountNoteLabel}>หมายเหตุ :</label>
                  </div>
                  <textarea
                    id="headcount-note"
                    aria-label="หมายเหตุยอดรวมกำลังพล"
                    placeholder="กรณี ขาด/เพิ่ม/ลด"
                    value={draft.headcountNote}
                    disabled={formLocked}
                    readOnly={savedEditNotApproved}
                    onFocus={savedEditNotApproved ? () => { void requireSavedEditConfirmation(); } : undefined}
                    onClick={savedEditNotApproved ? () => { void requireSavedEditConfirmation(); } : undefined}
                    rows={2}
                    maxLength={500}
                    onChange={(event) => {
                      setDraft((current) => ({ ...current, headcountNote: event.target.value }));
                      setMessage("");
                    }}
                    className={styles.noteInput}
                  />
                  <div className={styles.noteCounter}>
                    {draft.headcountNote.length} / 500 ตัวอักษร
                  </div>
                </div>
                </fieldset>
              </>,
            )}
            <fieldset
              disabled={addRowLocked}
              style={{ border: 0, borderTop: "1px solid var(--plan-border)", padding: 0, margin: 0, minWidth: 0 }}
            >
            {(["2", "3", "4", "5", "6", "7"] as const).map((section) =>
              renderSection(
                section,
                HEADINGS[section],
                renderRows(section, draft.sections[section]),
                section === "7" ? "gray" : section === "6" ? "yellow" : section === "2" ? "blue" : "red",
              ),
            )}
            </fieldset>
          </div>

          <footer className={styles.footer}>
            <button type="button" className={styles.primaryButton} disabled={formLocked} onClick={() => void save("save")}>
              บันทึกรายงาน
            </button>
            {!isSupplemental && onSaveAndCheckout && (
              <button type="button" className={styles.checkoutButton} disabled={formLocked} onClick={() => void save("checkout")}>
                บันทึกและออกงาน
              </button>
            )}
            <button
              type="button"
              className={styles.backButton}
              disabled={busy}
              onClick={handleBackClick}
            >
              ย้อนกลับ
            </button>
          </footer>
        </section>
      </div>

      {selectedSite && (
        <PlanSiteDetailModal
          open
          siteName={selectedSite.text}
          siteNumber={siteIndex + 1}
          onSave={(nextSiteName) => { void save("save", { siteId: selectedSite.id, siteName: nextSiteName }); }}
          onRenameSite={(nextName) => {
            sitePendingNameRef.current = { siteId: selectedSite.id, name: nextName };
            // เปลี่ยนเฉพาะชื่อของจุดรักษาการณ์ที่เลือก โดยคง id, กำลังพล และสิทธิ์เดิม
            setDraft((current) => ({
              ...current,
              sections: {
                ...current.sections,
                "2": current.sections["2"].map((row) =>
                  row.id === selectedSite.id ? { ...row, text: nextName } : row,
                ),
              },
            }));
            setMessage("");
          }}
          staffingRows={draft.siteDetails[selectedSite.id]?.staffing ?? []}
          appearanceRows={draft.siteDetails[selectedSite.id]?.appearance ?? []}
          siteAccessPermission={draft.siteAccessPermissions?.[selectedSite.id] ?? null}
          onSiteAccessPermissionChange={(permission) => {
            setDraft((current) => ({
              ...current,
              siteAccessPermissions: {
                ...current.siteAccessPermissions,
                [selectedSite.id]: permission,
              },
            }));
            setMessage("");
          }}
          busy={formLocked}
          childModalOpen={editor !== null || validationOpen || missingGuardPhotoIssues.length > 0}
          message={message}
          onClose={handleSiteBackClick}
          onAdd={(detailType) => {
            if (!draft.guardDutyShift) {
              showShiftRequiredModal();
              return;
            }
            // Require site permission before opening the personnel entry form.
            if (detailType === "staffing" &&
                draft.siteAccessPermissions?.[selectedSite.id] == null) {
              setMessage("");
              setValidationMode("add-personnel");
              setValidationOpen(true);
              return;
            }
            openEditor(detailType);
          }}
          onEdit={(detailType, rowId) => openEditor(detailType, rowId)}
          onDelete={(detailType, rowId) => removeRow(detailType, rowId)}
          onPhotoCaptured={(rowId, imageDataUrl) => {
            setDraft((current) => {
              const siteDetails = current.siteDetails[selectedSite.id];
              if (!siteDetails?.staffing.some((row) => row.id === rowId)) return current;
              return {
                ...current,
                siteDetails: {
                  ...current.siteDetails,
                  [selectedSite.id]: {
                    ...siteDetails,
                    staffing: siteDetails.staffing.map((row) =>
                      row.id === rowId ? { ...row, imageDataUrl } : row,
                    ),
                  },
                },
              };
            });
          }}
        />
      )}

      <PlanShiftChangeModal
        open={pendingShift !== null}
        mode={savedForShiftChange ? "saved" : "unsaved"}
        from={savedForShiftChange?.guardDutyShift ?? draft.guardDutyShift ?? "day"}
        to={pendingShift ?? "night"}
        documentNo={documentNo}
        hasUnsavedChanges={savedForShiftChange ? hasUnsavedShiftChanges : true}
        busy={shiftChangeBusy || loadingPrevious}
        error={shiftChangeError}
        onCancel={() => { setPendingShift(null); setShiftChangeError(""); }}
        onSaveAndSwitch={handleSaveAndSwitch}
        onDiscardAndSwitch={handleDiscardAndSwitch}
      />

      <PlanShiftChangeModal
        open={correctionTargetShift !== null}
        mode="correction"
        from={savedForShiftChange?.guardDutyShift ?? draft.guardDutyShift ?? "day"}
        to={correctionTargetShift ?? "night"}
        documentNo={documentNo}
        hasUnsavedChanges={hasUnsavedShiftChanges}
        busy={correctionBusy || loadingPrevious}
        error={correctionError}
        onCancel={() => { setCorrectionTargetShift(null); setCorrectionError(""); }}
        onConfirm={confirmSavedShiftCorrection}
        onSaveAndCorrect={handleSaveAndCorrect}
        onDiscardAndCorrect={handleDiscardAndCorrect}
      />

      <PlanShiftChangeModal
        open={editConfirmTarget !== null}
        mode="edit-confirm"
        from={persistedGuardDutyShift ?? draft.guardDutyShift ?? "day"}
        to={editConfirmTarget ?? draft.guardDutyShift ?? "day"}
        documentNo={documentNo}
        hasUnsavedChanges={Boolean(hasUnsavedShiftChanges)}
        busy={editConfirmBusy || busy || loadingPrevious}
        error={editConfirmError}
        onCancel={() => {
          if (editConfirmBusy) return;
          setEditConfirmTarget(null);
          setEditConfirmError("");
          approvedActionRef.current = null;
        }}
        onConfirmEdit={confirmEditSelectedShift}
      />

      <WorkReportSuccessModal
        open={saveSuccessOpen}
        message={siteDraftSuccess || isSupplemental
          ? ""
          : `ข้อมูล${reportLabel}ถูกบันทึกเรียบร้อยแล้ว`}
        onOk={() => {
          setSaveSuccessOpen(false);
          setSiteDraftSuccess(false);
          if (returnAfterMainSave) returnAfterSave?.();
        }}
      />
      <WorkReportSuccessModal
        open={shiftSuccessTarget !== null}
        title="เปลี่ยนผลัดสำเร็จ"
        message="เปลี่ยนผลัดที่ รปภ. ปฏิบัติงานเรียบร้อยแล้ว"
        onOk={() => setShiftSuccessTarget(null)}
      />
      <PlannedValidationModal
        isOpen={validationOpen}
        mode={validationMode}
        onClose={() => {
          setValidationOpen(false);
          setValidationMode("save");
        }}
      />
      <RequiredGuardPhotoModal
        issues={missingGuardPhotoIssues}
        onClose={() => setMissingGuardPhotoIssues([])}
      />
      <PlanSaveWarningModal
        message={message}
        onClose={() => setMessage("")}
      />
      {backConfirmOpen && (
        <UnsavedChangesModal
          busy={backSaveBusy || busy}
          onSave={() => { void handleBackSave(); }}
          onDiscard={() => { void handleBackDiscard(); }}
          onStay={() => {
            if (!backSaveBusy && !busy) setBackConfirmOpen(false);
          }}
        />
      )}
      {siteBackConfirmOpen && selectedSiteId !== null && (
        <UnsavedChangesModal
          busy={siteBackSaveBusy || busy}
          onSave={() => { void handleSiteBackSave(); }}
          onDiscard={() => {
            if (siteBackSaveBusy || busy) return;
            discardSiteChangesAndClose();
          }}
          onStay={() => {
            if (!siteBackSaveBusy && !busy) setSiteBackConfirmOpen(false);
          }}
        />
      )}

      {manpowerEditor && (() => {
        const rowIndex = draft.headcounts.findIndex((row) => row.id === manpowerEditor.rowId);
        const currentRow = rowIndex >= 0 ? draft.headcounts[rowIndex] : null;

        return (
          <PlanManpowerModal
            open
            editing={manpowerEditor.rowId !== null}
            initialValue={currentRow ? {
              position: currentRow.position,
              personnel_position_id: currentRow.personnel_position_id ?? null,
              total: currentRow.total,
              absent: currentRow.absent,
              unit: currentRow.unit ?? "คน",
            } : null}
            disabled={formLocked}
            positions={manpowerPositions}
            existingPositions={draft.headcounts}
            positionsLoading={manpowerPositionsLoading}
            positionsError={manpowerPositionsError}
            onAddPositions={addManpowerPositionsFromModal}
            onClose={() => setManpowerEditor(null)}
            onSave={saveManpowerFromModal}
            onDelete={manpowerEditor.rowId !== null
              ? () => removeHeadcountRow(manpowerEditor.rowId!)
              : undefined}
          />
        );
      })()}

      {editor?.kind === "item" && (() => {
        const rows = draft.sections[editor.sectionNo];
        const rowIndex = rows.findIndex((row) => row.id === editor.rowId);
        const currentRow = rowIndex >= 0 ? rows[rowIndex] : null;
        const itemNumber = `${editor.sectionNo}.${rowIndex >= 0 ? rowIndex + 1 : rows.length + 1}`;

        // ข้อ 2 ใช้ Modal เฉพาะจุดรักษาการณ์ มีรูปถ่ายและข้อมูลย่อ
        if (editor.sectionNo === "2") {
          return (
            <PlanSiteModal
              open
              itemNumber={itemNumber}
              editing={editor.rowId !== null}
              initialValue={{
                text: currentRow?.text ?? "",
                detail: currentRow?.detail ?? "",
                imageDataUrl: currentRow?.imageDataUrl ?? null,
              }}
              disabled={busy}
              onClose={() => setEditor(null)}
              onSave={saveSiteFromModal}
            />
          );
        }

        // ข้อ 3–7: ใช้ PlanItemModal สำหรับเพิ่ม/แก้ไขรายการข้อความ
        // แยกจาก PlanDetailModal ที่ใช้กับข้อมูลย่อยของจุดรักษาการณ์ข้อ 2
        return (
          <PlanItemModal
            open
            sectionNo={editor.sectionNo}
            sectionTitle={HEADINGS[editor.sectionNo].replace(/^\d+\.\s*/, "")}
            editing={editor.rowId !== null}
            initialValue={currentRow?.text ?? ""}
            disabled={busy}
            maxLength={1000}
            onClose={() => setEditor(null)}
            onSave={saveItemFromModal}
          />
        );
      })()}

      {editor?.kind === "detail" && (() => {
        const rows = draft.siteDetails[editor.siteId]?.[editor.detailType] ?? [];
        const rowIndex = rows.findIndex((row) => row.id === editor.rowId);
        const currentRow = rowIndex >= 0 ? rows[rowIndex] : null;
        const siteNumber = draft.sections["2"].findIndex((row) => row.id === editor.siteId) + 1;
        const siteName = draft.sections["2"].find((row) => row.id === editor.siteId)?.text ?? "";

        return (
          <PlanDetailModal
            open
            detailType={editor.detailType}
            siteAccessPermission={draft.siteAccessPermissions?.[editor.siteId] ?? null}
            siteName={siteName}
            itemNumber={`2.${siteNumber}.1.${rowIndex >= 0 ? rowIndex + 1 : rows.length + 1}`}
            sectionTitle={editor.detailType === "appearance"
              ? "การแต่งกาย (ไม่ถูกระเบียบที่กำหนด)"
              : "กำลังพลประจำจุดรักษาการณ์"}
            editing={editor.rowId !== null}
            initialValue={{
              detail: currentRow?.detail ?? (editor.detailType === "appearance" ? currentRow?.text ?? "" : ""),
              staffName: currentRow?.staffName ?? (editor.detailType === "staffing" ? currentRow?.text ?? "" : ""),
              personnelCode: currentRow ? getPlannedPersonnelCode(currentRow) : "",
              appearanceIssue: currentRow?.appearanceIssue ?? "",
              namePrefix: currentRow?.namePrefix ?? "",
              position: currentRow?.position ?? "",
              // เฉพาะรูปที่ถ่ายไว้ใน draft ของรายการกำลังพลที่กำลังแก้ไข
              imageDataUrl: editor.rowId !== null && editor.detailType === "staffing"
                ? (currentRow?.imageDataUrl ?? null)
                : null,
            }}
            disabled={busy}
            maxLength={250}
            onSearchEmployee={onSearchEmployee}
            onClose={() => setEditor(null)}
            onSave={saveDetailFromModal}
          />
        );
      })()}

      <LoadingModal
        isOpen={isShiftLoading}
        message="กำลังโหลดข้อมูล..."
      />
    </main>
  );
}
