import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent as ReactKeyboardEvent } from "react";
import styles from "./PlanSiteModal.module.css";

/** ฟอร์มจุดรักษาการณ์ของหัวข้อ 2 เท่านั้น (ไม่ใช่ฟอร์มกำลังพลรายคน) */
export type PlanSiteModalValue = {
  text: string;
  detail: string;
  imageDataUrl: string | null;
};

type Props = {
  open: boolean;
  itemNumber: string;
  editing?: boolean;
  initialValue?: Partial<PlanSiteModalValue> | null;
  disabled?: boolean;
  onClose: () => void;
  onSave: (value: PlanSiteModalValue) => void | Promise<void>;
};

/**
 * Modal เพิ่ม/แก้ไขชื่อจุดรักษาการณ์ (ข้อ 2)
 * คงโครงสร้างข้อมูลที่ RecorPlan.tsx รับอยู่ เพื่อไม่ลบรายละเอียด/รูปเดิมโดยไม่ตั้งใจ
 */
export default function PlanSiteModal({
  open,
  editing = false,
  initialValue = null,
  disabled = false,
  onClose,
  onSave,
}: Props) {
  const [name, setName] = useState(initialValue?.text ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const dialogRef = useRef<HTMLDivElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const headingId = useId();
  const descriptionId = useId();
  const busy = disabled || saving;

  useEffect(() => {
    if (!open) return;
    setName(initialValue?.text ?? "");
    setSaving(false);
    setError("");
  }, [open, initialValue?.text]);

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
      previousFocusRef.current?.focus();
    };
  }, [open]);

  useEffect(() => {
    if (open) nameRef.current?.focus();
  }, [open]);

  useEffect(() => {
    if (!open || busy) return;
    function onEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }
    document.addEventListener("keydown", onEscape);
    return () => document.removeEventListener("keydown", onEscape);
  }, [open, busy, onClose]);

  if (!open) return null;

  function close() {
    if (!busy) onClose();
  }

  function trapTab(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Tab") return;
    const nodes = dialogRef.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    if (!nodes?.length) return;
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const text = name.trim();
    if (!text) {
      setError("กรุณาระบุชื่อจุดรักษาการณ์");
      nameRef.current?.focus();
      return;
    }
    setError("");
    setSaving(true);
    try {
      await onSave({
        text,
        detail: initialValue?.detail ?? "",
        imageDataUrl: initialValue?.imageDataUrl ?? null,
      });
      onClose();
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "ไม่สามารถบันทึกข้อมูลได้");
    } finally {
      setSaving(false);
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
        aria-labelledby={headingId}
        aria-describedby={descriptionId}
        onKeyDown={trapTab}
      >
        <header className={styles.header}>
          <h2 className={styles.title} id={headingId}>
            {editing ? "แก้ไขข้อมูล" : "เพิ่มข้อมูล"} ข้อ 2
          </h2>
          <button
            className={styles.closeButton}
            type="button"
            aria-label="ปิดหน้าต่าง"
            disabled={busy}
            onClick={close}
          >
            ×
          </button>
        </header>
        <form className={styles.form} onSubmit={(event) => void submit(event)}>
          <p className={styles.context} id={descriptionId}>
            จัดการข้อมูลจุดรักษาการณ์ย่อย
          </p>
          <label className={styles.label} htmlFor={`${headingId}-name`}>
            ชื่อจุดรักษาการณ์ <span className={styles.required}>*</span>
          </label>
          <input
            ref={nameRef}
            id={`${headingId}-name`}
            className={styles.input}
            value={name}
            maxLength={150}
            required
            disabled={busy}
            placeholder="เช่น ป้อมหน้า"
            onChange={(event) => { setName(event.target.value); setError(""); }}
          />
          {error && <p className={styles.error} role="alert">{error}</p>}
          <div className={styles.actions}>
            <button className={styles.cancelButton} type="button" disabled={busy} onClick={close}>
              ยกเลิก
            </button>
            <button className={styles.saveButton} type="submit" disabled={busy || !name.trim()}>
              {saving ? "กำลังบันทึก..." : "บันทึก"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
