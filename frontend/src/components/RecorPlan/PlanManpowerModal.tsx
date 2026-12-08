import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import styles from "./PlanManpowerModal.module.css";

// ข้อมูลของหนึ่งรายการในหัวข้อ 1: ยอดรวมกำลังพล
// ไม่รวม id ของรายการรายงาน ให้หน้าหลักจัดการเอง
export type PlanManpowerModalValue = {
  position: string;
  personnel_position_id?: number | null;
  total: number;
  absent: number;
  unit: string;
};

export type PlanManpowerPositionOption = {
  personnel_position_id: number;
  position_name: string;
  sequence_no: number;
  is_active: boolean;
  mark_flag: boolean;
};

export type PlanManpowerModalProps = {
  open: boolean;
  editing?: boolean;
  initialValue?: Partial<PlanManpowerModalValue> | null;
  disabled?: boolean;
  positions: readonly PlanManpowerPositionOption[];
  existingPositions: readonly Pick<PlanManpowerModalValue, "position" | "personnel_position_id">[];
  positionsLoading?: boolean;
  positionsError?: string;
  onAddPositions: (values: PlanManpowerModalValue[]) => void | Promise<void>;
  onClose: () => void;
  onSave: (value: PlanManpowerModalValue) => void | Promise<void>;
  onDelete?: () => void | Promise<void>;
};

const MAX_POSITION_LENGTH = 150;
const MAX_UNIT_LENGTH = 20;
// ใช้ความยาว 6 หลักให้สอดคล้องกับช่องกรอกจำนวนเดิมใน RecorPlan
const MAX_COUNT = 999_999;

function initialCount(value: number | undefined): string {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0
    ? String(value)
    : "0";
}

export default function PlanManpowerModal({
  open,
  editing = false,
  initialValue,
  disabled = false,
  positions,
  existingPositions,
  positionsLoading = false,
  positionsError = "",
  onAddPositions,
  onClose,
  onSave,
  onDelete,
}: PlanManpowerModalProps) {
  const [position, setPosition] = useState("");
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [totalText, setTotalText] = useState("0");
  const [absentText, setAbsentText] = useState("0");
  const [unit, setUnit] = useState("คน");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const dialogRef = useRef<HTMLDivElement>(null);
  const positionRef = useRef<HTMLInputElement>(null);
  const selectionRef = useRef<HTMLDivElement>(null);
  const totalRef = useRef<HTMLInputElement>(null);
  const absentRef = useRef<HTMLInputElement>(null);
  const unitRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const errorId = useId();

  useEffect(() => {
    if (!open) return;

    setPosition(initialValue?.position ?? "");
    setSelectedIds([]);
    setTotalText(initialCount(initialValue?.total));
    setAbsentText(initialCount(initialValue?.absent));
    setUnit("คน");
    setError("");
    setSaving(false);
    setConfirmingDelete(false);

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    if (editing) {
      totalRef.current?.focus();
    } else {
      selectionRef.current?.focus();
    }

    return () => previousFocusRef.current?.focus();
  }, [
    open,
    editing,
    initialValue?.personnel_position_id,
    initialValue?.position,
    initialValue?.total,
    initialValue?.absent,
    initialValue?.unit,
  ]);

  const busy = disabled || saving;

  useEffect(() => {
    if (!open || busy) return;

    function handleEscape(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }

    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [open, busy, onClose]);

  if (!open) return null;

  const activePositions = [...positions]
    .filter((item) => item.is_active && !item.mark_flag)
    .sort(
      (a, b) =>
        a.sequence_no - b.sequence_no ||
        a.personnel_position_id - b.personnel_position_id,
    );

  const existingIds = new Set(
    existingPositions.map((item) => item.personnel_position_id),
  );
  const existingNames = new Set(
    existingPositions.map((item) => item.position.trim().toLowerCase()),
  );

  function isAlreadyAdded(item: PlanManpowerPositionOption): boolean {
    return (
      existingIds.has(item.personnel_position_id) ||
      existingNames.has(item.position_name.trim().toLowerCase())
    );
  }

  const availablePositions = activePositions.filter(
    (item) => !isAlreadyAdded(item),
  );
  const selectedPositions = availablePositions.filter((item) =>
    selectedIds.includes(item.personnel_position_id),
  );

  function togglePosition(id: number, checked: boolean) {
    setSelectedIds((previous) =>
      checked
        ? previous.includes(id) ? previous : [...previous, id]
        : previous.filter((value) => value !== id),
    );
    setError("");
  }

  async function handleAddPositions() {
    if (busy || positionsLoading || positionsError || !selectedPositions.length) {
      return;
    }

    setSaving(true);
    setError("");
    try {
      await onAddPositions(
        selectedPositions.map((item) => ({
          personnel_position_id: item.personnel_position_id,
          position: item.position_name,
          total: 0,
          absent: 0,
          unit: "คน",
        })),
      );
      onClose();
    } catch (saveError) {
      setError(
        saveError instanceof Error && saveError.message
          ? saveError.message
          : "เพิ่มตำแหน่งกำลังพลไม่สำเร็จ กรุณาลองอีกครั้ง",
      );
    } finally {
      setSaving(false);
    }
  }

  function close() {
    if (!busy) onClose();
  }

  function updateCount(value: string, update: (next: string) => void) {
    if (/^\d{0,6}$/.test(value)) {
      update(value);
      setError("");
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || confirmingDelete) return;
    if (!editing) {
      await handleAddPositions();
      return;
    }

    const cleanPosition = position.trim();
    const cleanUnit = unit.trim();
    const total = Number(totalText);
    const absent = Number(absentText);

    if (!cleanPosition) {
      setError("กรุณาระบุตำแหน่งกำลังพล");
      positionRef.current?.focus();
      return;
    }

    if (
      totalText === "" ||
      !Number.isSafeInteger(total) ||
      total < 0 ||
      total > MAX_COUNT
    ) {
      setError("จำนวนรวมต้องเป็นจำนวนเต็มตั้งแต่ 0 ถึง 999,999");
      totalRef.current?.focus();
      return;
    }

    if (
      absentText === "" ||
      !Number.isSafeInteger(absent) ||
      absent < 0 ||
      absent > MAX_COUNT
    ) {
      setError("จำนวนขาดต้องเป็นจำนวนเต็มตั้งแต่ 0 ถึง 999,999");
      absentRef.current?.focus();
      return;
    }

    if (absent > total) {
      setError("จำนวนขาดต้องไม่มากกว่าจำนวนรวม");
      absentRef.current?.focus();
      return;
    }

    if (!cleanUnit) {
      setError("กรุณาระบุหน่วยนับ");
      unitRef.current?.focus();
      return;
    }

    setSaving(true);
    setError("");
    try {
      await onSave({
        position: cleanPosition,
        personnel_position_id: initialValue?.personnel_position_id ?? null,
        total,
        absent,
        unit: cleanUnit,
      });
      onClose();
    } catch (saveError) {
      setError(
        saveError instanceof Error && saveError.message
          ? saveError.message
          : "บันทึกข้อมูลกำลังพลไม่สำเร็จ กรุณาลองอีกครั้ง",
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!editing || !onDelete || busy || !confirmingDelete) return;
    setSaving(true);
    setError("");
    try {
      await onDelete();
      onClose();
    } catch (deleteError) {
      setError(
        deleteError instanceof Error && deleteError.message
          ? deleteError.message
          : "ลบข้อมูลกำลังพลไม่สำเร็จ กรุณาลองอีกครั้ง",
      );
    } finally {
      setSaving(false);
    }
  }

  function handleDialogKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Tab") return;

    const elements = dialogRef.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"]):not([disabled])',
    );
    if (!elements?.length) return;

    const first = elements[0];
    const last = elements[elements.length - 1];

    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return (
    <div
      className={styles.backdrop}
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div
        ref={dialogRef}
        className={styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={handleDialogKeyDown}
      >
        <div className={styles.header}>
          <h2 className={styles.title} id={titleId}>
            {editing ? "แก้ไขข้อมูลกำลังพล" : "เลือกตำแหน่งกำลังพล"}
          </h2>
          <button
            className={styles.closeButton}
            type="button"
            aria-label="ปิดหน้าต่าง"
            onClick={close}
            disabled={busy}
          >
            ×
          </button>
        </div>

        <form className={styles.form} onSubmit={(event) => void handleSubmit(event)} noValidate>
          <p className={styles.context}>
            หัวข้อ 1. ยอดรวมกำลังพล
          </p>

          {!editing ? (
            <>
              <p className={styles.hint}>
                <span className={styles.required}>เลือกมากกว่า 1 รายการ</span>
              </p>

              <div
                ref={selectionRef}
                tabIndex={-1}
                role="group"
                aria-label="รายการตำแหน่งกำลังพล"
                aria-busy={positionsLoading}
                className={styles.positionList}
              >
                {positionsLoading ? (
                  <p role="status" className={styles.positionListStatus}>
                    กำลังโหลดรายการตำแหน่ง...
                  </p>
                ) : positionsError ? (
                  <p className={`${styles.error} ${styles.positionListError}`} role="alert">
                    {positionsError}
                  </p>
                ) : !activePositions.length ? (
                  <p role="status" className={styles.positionListStatus}>
                    ไม่พบตำแหน่งกำลังพลที่เปิดใช้งาน
                  </p>
                ) : (
                  activePositions.map((item) => {
                    const alreadyAdded = isAlreadyAdded(item);
                    return (
                      <label
                        key={item.personnel_position_id}
                        className={[
                          styles.positionRow,
                          busy || alreadyAdded ? styles.positionRowDisabled : "",
                          alreadyAdded ? styles.positionRowAdded : "",
                        ].filter(Boolean).join(" ")}
                      >
                        <input
                          type="checkbox"
                          checked={
                            alreadyAdded ||
                            selectedIds.includes(item.personnel_position_id)
                          }
                          disabled={busy || alreadyAdded}
                          onChange={(event) =>
                            togglePosition(
                              item.personnel_position_id,
                              event.target.checked,
                            )
                          }
                          className={styles.positionCheckbox}
                        />
                        <span className={styles.positionName}>
                          {item.position_name}
                          {alreadyAdded && (
                            <span className={styles.positionAddedText}>
                              เพิ่มแล้ว
                            </span>
                          )}
                        </span>
                      </label>
                    );
                  })
                )}
              </div>

              {error && (
                <p className={styles.error} role="alert" id={errorId}>{error}</p>
              )}

              <div
                className={`${styles.actions} ${styles.manpowerActions}`}
              >
                <button
                  type="button"
                  className={styles.cancelButton}
                  disabled={busy}
                  onClick={close}
                >
                  ยกเลิก
                </button>
                <button
                  type="submit"
                  className={styles.saveButton}
                  disabled={
                    busy ||
                    positionsLoading ||
                    Boolean(positionsError) ||
                    !selectedPositions.length
                  }
                >
                  {saving ? "กำลังเพิ่ม..." : "เพิ่มข้อมูล"}
                </button>
              </div>
            </>
          ) : (
            <>
              <label className={styles.label} htmlFor={`${titleId}-position`}>
                ตำแหน่ง <span className={styles.required}>*</span>
              </label>
              <input
                ref={positionRef}
                id={`${titleId}-position`}
                className={styles.input}
                type="text"
                value={position}
                maxLength={MAX_POSITION_LENGTH}
                placeholder="เช่น หัวหน้าหน่วย, รปภ., สายตรวจ"
                disabled
                readOnly
              />

              <div className={styles.countGrid}>
                <div className={styles.countField}>
                  <label className={styles.label} htmlFor={`${titleId}-total`}>
                    จำนวนรวม <span className={styles.required}>*</span>
                  </label>
                  <input
                    ref={totalRef}
                    id={`${titleId}-total`}
                    className={styles.input}
                    type="text"
                    inputMode="numeric"
                    pattern="[0-9]*"
                    value={totalText}
                    maxLength={6}
                    disabled={busy}
                    required
                    onChange={(event) => updateCount(event.target.value, setTotalText)}
                  />
                </div>
                <div className={styles.countField}>
                  <label className={styles.label} htmlFor={`${titleId}-absent`}>
                    จำนวนขาด <span className={styles.required}>*</span>
                  </label>
                  <input
                    ref={absentRef}
                    id={`${titleId}-absent`}
                    className={styles.input}
                    type="text"
                    inputMode="numeric"
                    pattern="[0-9]*"
                    value={absentText}
                    maxLength={6}
                    disabled={busy}
                    required
                    onChange={(event) => updateCount(event.target.value, setAbsentText)}
                  />
                </div>
              </div>
              <p className={styles.hint}>จำนวนขาดต้องไม่มากกว่าจำนวนรวม</p>

              <label className={styles.label} htmlFor={`${titleId}-unit`}>
                หน่วย
              </label>
              <input
                ref={unitRef}
                id={`${titleId}-unit`}
                className={styles.input}
                type="text"
                value={unit}
                maxLength={MAX_UNIT_LENGTH}
                disabled
                readOnly
                placeholder="คน"
              />

              {error && <p className={styles.error} role="alert" id={errorId}>{error}</p>}

              {confirmingDelete ? (
                <div role="alert" className={styles.deleteConfirmation}>
                  <p className={styles.deleteConfirmationTitle}>
                    ยืนยันลบตำแหน่ง “{initialValue?.position ?? position}” หรือไม่?
                  </p>
                  <p className={styles.deleteConfirmationText}>
                    รายการจะถูกนำออกจากฟอร์ม และบันทึกการลบเมื่อกดบันทึกรายงาน
                  </p>
                  <div className={styles.actions}>
                    <button
                      type="button"
                      className={styles.cancelButton}
                      disabled={busy}
                      onClick={() => setConfirmingDelete(false)}
                    >
                      ยกเลิก
                    </button>
                    <button
                      type="button"
                      className={`${styles.saveButton} ${styles.confirmDeleteButton}`}
                      disabled={busy}
                      onClick={() => { void handleDelete(); }}
                    >
                      ยืนยันลบ
                    </button>
                  </div>
                </div>
              ) : (
                <div
                  className={`${styles.actions} ${styles.manpowerActions}`}
                >
                  {editing && onDelete && (
                    <button
                      type="button"
                      className={`${styles.cancelButton} ${styles.deleteButton}`}
                      disabled={busy}
                      onClick={() => setConfirmingDelete(true)}
                    >
                      ลบรายการ
                    </button>
                  )}
                  <button
                    type="button"
                    className={`${styles.cancelButton} ${editing && onDelete ? styles.fullWidthButton : styles.spanAllButton}`}
                    disabled={busy}
                    onClick={close}
                  >
                    ยกเลิก
                  </button>
                  <button
                    type="submit"
                    className={`${styles.saveButton} ${styles.spanAllButton}`}
                    disabled={busy}
                  >
                    {saving ? "กำลังบันทึก..." : "บันทึก"}
                  </button>
                </div>
              )}
            </>
          )}
        </form>
      </div>
    </div>
  );
}
