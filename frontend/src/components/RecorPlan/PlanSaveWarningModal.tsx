import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

import styles from "./PlanSaveWarningModal.module.css";

// Match the original warning emitted by the verified RecorPlan.tsx.
const ORIGINAL_EMPTY_REPORT_MESSAGE =
  "กรุณาระบุจำนวนกำลังพล หมายเหตุ หรือเพิ่มรายการรายงานก่อนบันทึก";
const EMPTY_REPORT_DISPLAY_MESSAGE = "กรุณาระบุข้อมูล\nก่อนทำการบันทึกรายงาน";

type Props = {
  message: string;
  onClose: () => void;
  /** Optional confirmation mode. Existing message-only warnings remain unchanged. */
  title?: string;
  cancelLabel?: string;
  confirmLabel?: string;
  onConfirm?: () => void;
};

export default function PlanSaveWarningModal({
  message,
  onClose,
  title,
  cancelLabel = "อยู่หน้านี้",
  confirmLabel = "ยืนยัน",
  onConfirm,
}: Props) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const onConfirmRef = useRef(onConfirm);
  onConfirmRef.current = onConfirm;
  const hasConfirmation = Boolean(onConfirm);
  const isEmptyReportWarning = !hasConfirmation &&
    message === ORIGINAL_EMPTY_REPORT_MESSAGE;

  useEffect(() => {
    if (!message) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== "Tab") return;

      const first = closeRef.current;
      const last = hasConfirmation ? confirmRef.current : first;
      if (!first || !last) return;
      if (first === last) {
        event.preventDefault();
        first.focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previousFocus?.focus();
    };
  }, [message, hasConfirmation]);

  if (!message) return null;

  return createPortal(
    <div className={styles.backdrop}>
      <div
        className={styles.dialog}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={isEmptyReportWarning ? undefined : "plan-save-warning-title"}
        aria-label={isEmptyReportWarning ? "แจ้งเตือนข้อมูลรายงานตามแผน" : undefined}
        aria-describedby="plan-save-warning-message"
      >
        <div
          className={`${styles.icon} ${isEmptyReportWarning ? styles.emptyReportIcon : ""}`}
          aria-hidden="true"
        >!</div>
        {!isEmptyReportWarning && (
          <h2 id="plan-save-warning-title" className={styles.title}>
            {title ?? "กรุณาตรวจสอบข้อมูล"}
          </h2>
        )}
        <p
          id="plan-save-warning-message"
          className={`${styles.description} ${isEmptyReportWarning ? styles.emptyReportDescription : ""}`}
        >
          {isEmptyReportWarning ? EMPTY_REPORT_DISPLAY_MESSAGE : message}
        </p>
        {hasConfirmation ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <button
              ref={closeRef}
              type="button"
              className={styles.confirmButton}
              style={{ backgroundColor: "#fff", border: "1px solid #00577d", color: "#00577d" }}
              onClick={onClose}
            >
              {cancelLabel}
            </button>
            <button
              ref={confirmRef}
              type="button"
              className={styles.confirmButton}
              style={{ backgroundColor: "#c00000", color: "#fff" }}
              onClick={() => onConfirmRef.current?.()}
            >
              {confirmLabel}
            </button>
          </div>
        ) : (
          <button
            ref={closeRef}
            type="button"
            className={styles.confirmButton}
            onClick={onClose}
          >
            ตกลง
          </button>
        )}
      </div>
    </div>,
    document.body,
  );
}
