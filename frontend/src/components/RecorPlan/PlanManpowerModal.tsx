import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import styles from "./PlanSiteModal.module.css";

// ข้อมูลของหนึ่งรายการในหัวข้อ 1: ยอดรวมกำลังพล
// ไม่รวม id เพื่อให้หน้าหลักเป็นผู้จัดการ id เดิม/ใหม่เอง
export type PlanManpowerModalValue = {
  position: string;
  total: number;
  absent: number;
  unit: string;
};

export type PlanManpowerModalProps = {
  open: boolean;
  editing?: boolean;
  itemNumber?: string;
  initialValue?: Partial<PlanManpowerModalValue> | null;
  disabled?: boolean;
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
  itemNumber,
  initialValue,
  disabled = false,
  onClose,
  onSave,
  onDelete,
}: PlanManpowerModalProps) {
  const [position, setPosition] = useState("");
  const [totalText, setTotalText] = useState("0");
  const [absentText, setAbsentText] = useState("0");
  const [unit, setUnit] = useState("คน");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const dialogRef = useRef<HTMLDivElement>(null);
  const positionRef = useRef<HTMLInputElement>(null);
  const totalRef = useRef<HTMLInputElement>(null);
  const absentRef = useRef<HTMLInputElement>(null);
  const unitRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const errorId = useId();

  useEffect(() => {
    if (!open) return;

    setPosition(initialValue?.position ?? "");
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
    positionRef.current?.focus();

    return () => previousFocusRef.current?.focus();
  }, [
    open,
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
      'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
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
            {editing ? "แก้ไขข้อมูลกำลังพล" : "เพิ่มข้อมูลกำลังพล"}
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
            หัวข้อ 1. ยอดรวมกำลังพล{itemNumber ? ` — รายการ ${itemNumber}` : ""}
          </p>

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
            disabled={busy}
            required
            onChange={(event) => {
              setPosition(event.target.value);
              setError("");
            }}
          />

          <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 12 }}>
            <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0 }}>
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
            <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0 }}>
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
            หน่วย <span className={styles.required}>*</span>
          </label>
          <input
            ref={unitRef}
            id={`${titleId}-unit`}
            className={styles.input}
            type="text"
            value={unit}
            maxLength={MAX_UNIT_LENGTH}
            disabled={busy}
            readOnly
            required
            placeholder="คน"
          />

          {error && <p className={styles.error} role="alert" id={errorId}>{error}</p>}

          {confirmingDelete ? (
            <div role="alert" style={{ padding: "10px 0" }}>
              <p style={{ margin: "0 0 12px", color: "#b42318", fontWeight: 700 }}>
                ยืนยันลบตำแหน่ง “{initialValue?.position ?? position}” หรือไม่?
              </p>
              <p style={{ margin: "0 0 12px" }}>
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
                  className={styles.saveButton}
                  style={{ backgroundColor: "#c00000" }}
                  disabled={busy}
                  onClick={() => { void handleDelete(); }}
                >
                  ยืนยันลบ
                </button>
              </div>
            </div>
          ) : (
            <div
              className={styles.actions}
              style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 10 }}
            >
              {editing && onDelete && (
                <button
                  type="button"
                  className={styles.cancelButton}
                  style={{ color: "#ffffff", backgroundColor: "#c00000", borderColor: "#c00000", width: "100%" }}
                  disabled={busy}
                  onClick={() => setConfirmingDelete(true)}
                >
                  ลบรายการ
                </button>
              )}
              <button
                type="button"
                className={styles.cancelButton}
                style={{ width: "100%", gridColumn: editing && onDelete ? undefined : "1 / -1" }}
                disabled={busy}
                onClick={close}
              >
                ยกเลิก
              </button>
              <button
                type="submit"
                className={styles.saveButton}
                style={{ gridColumn: "1 / -1", width: "100%" }}
                disabled={busy}
              >
                {saving ? "กำลังบันทึก..." : "บันทึก"}
              </button>
            </div>
          )}
        </form>
      </div>
    </div>
  );
}
