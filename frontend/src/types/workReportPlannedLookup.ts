/** Data types for the read-only planned work report A -> B -> C lookup. */

/** Guard duty shift selected in RecorPlan, NOT time_record.shift_id. */
export type GuardDutyShift = "day" | "night";

export type PlannedReportSectionNo = "2" | "3" | "4" | "5" | "6" | "7";

export type PlannedSiteAccessPermission =
  | "allow-entry-photo"
  | "allow-entry-no-photo"
  | "deny-entry-photo";

export type GetPlannedFormDataParams = {
  time_record_id: number;
  guard_duty_shift: GuardDutyShift;
};

/** Saved/planned row. The lookup never returns previous report images. */
export type PlannedReportRow = {
  id: string;
  text: string;
  detail?: string;
  staffName?: string;
  personnelCode?: string;
  appearanceIssue?: string;
  namePrefix?: string;
  position?: string;
  imageDataUrl?: null;
};

export type PlannedHeadcountRow = {
  /** Current item ID, template ID, or new unsaved row ID. */
  id: string;
  position: string;
  personnel_position_id?: number | null;
  total: number;
  absent: number;
  unit?: string;
};

export type PlannedSiteDetails = {
  appearance: PlannedReportRow[];
  staffing: PlannedReportRow[];
};

export type PlannedCurrentReport = {
  headcounts: PlannedHeadcountRow[];
  headcountNote: string;
  guardDutyShift: GuardDutyShift;
  sections: Record<PlannedReportSectionNo, PlannedReportRow[]>;
  siteDetails: Record<string, PlannedSiteDetails>;
  siteAccessPermissions: Record<string, PlannedSiteAccessPermission>;
};

/** Template data from the latest earlier report; only sections 1-2. */
export type PlannedPreviousReport = {
  headcounts: PlannedHeadcountRow[];
  headcountNote: string;
  guardDutyShift: GuardDutyShift;
  sections: { "2": PlannedReportRow[] };
  siteDetails: Record<string, PlannedSiteDetails>;
  siteAccessPermissions: Record<string, PlannedSiteAccessPermission>;
};

/** Last actual save for the selected site and guard-duty shift. */
export type PlannedLastSaved = {
  saved_at: string; // ISO 8601, including timezone (e.g. +07:00)
  saved_by_code: string;
  saved_by_name: string | null;
};

/**
 * FastAPI GET /api/work-reports/planned/form-data response.
 * last_saved: null = no saved report; omitted = older Backend without this field.
 */
export type PlannedFormDataResponse =
  | { case: "A"; report: PlannedCurrentReport; last_saved?: PlannedLastSaved | null }
  | { case: "B"; report: PlannedPreviousReport; last_saved?: PlannedLastSaved | null }
  | { case: "C"; headcounts: PlannedHeadcountRow[]; report?: never; last_saved?: null };
