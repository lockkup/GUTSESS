import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import styles from "./PlanShiftChangeModal.module.css";

type GuardDutyShift = "day" | "night";
type ShiftChangeAction =
  | "save"
  | "discard"
  | "correct"
  | "save-correct"
  | "discard-correct"
  | "confirm-edit";

type Props = {
  open: boolean;
  /**
   * saved/unsaved: ยืนยันการบันทึกหรือทิ้งข้อมูลค้างก่อนค้นหาอีกผลัด
   * correction: แก้ผลัดที่บันทึกผิดของรายงานเดิม
   * edit-confirm: ยืนยันก่อนเพิ่ม/แก้ไข/บันทึก เมื่อ Radio เลือกผลัดต่างจากรายงานเดิม
   */
  mode: "saved" | "unsaved" | "correction" | "edit-confirm";
  /** ผลัดของรายงานที่บันทึกไว้หรือกำลังใช้งาน */
  from: GuardDutyShift;
  /** ผลัดที่ผู้ใช้เลือกค้นหาผ่าน Radio */
  to: GuardDutyShift;
  documentNo: string | null;
  hasUnsavedChanges: boolean;
  busy: boolean;
  error: string;
  onCancel: () => void;

  /** บันทึกผลัดปัจจุบัน แล้วสลับไปโหลดข้อมูลอีกผลัด (ไม่แก้ผลัดรายงานเดิม) */
  onSaveAndSwitch?: (toShift: GuardDutyShift) => void | Promise<void>;

  /** ไม่บันทึกการแก้ไขค้าง แล้วสลับไปโหลดอีกผลัด (ไม่ลบข้อมูลที่บันทึกแล้ว) */
  onDiscardAndSwitch?: (toShift: GuardDutyShift) => void | Promise<void>;

  /** แก้ผลัดของรายงานเดิมเมื่อไม่มีการแก้ไขค้าง */
  onConfirm?: () => void | Promise<void>;

  /** บันทึกข้อมูลค้างก่อน แล้วแก้ผลัดที่บันทึกผิดของรายงานเดิม */
  onSaveAndCorrect?: (toShift: GuardDutyShift) => void | Promise<void>;

  /** ทิ้งเฉพาะการแก้ไขค้าง แล้วแก้ผลัดที่บันทึกผิดของรายงานเดิม */
  onDiscardAndCorrect?: (toShift: GuardDutyShift) => void | Promise<void>;

  /**
   * ยืนยันเริ่มแก้ไขข้อมูลของผลัดที่ค้นหา (ไม่ได้เรียก API โดยตัว Modal)
   * Parent ต้องตรวจผลัดที่บันทึกจริง และถ้า from !== to ให้เรียก API
   * เปลี่ยนผลัดของรายงานเดิมให้สำเร็จก่อนอนุญาตให้แก้ไข/บันทึก
   * ห้ามสร้างรายงานอีกฉบับหรือเปลี่ยน guard_shift_id จากการคลิก Radio
   */
  onConfirmEdit?: (toShift: GuardDutyShift) => void | Promise<void>;
};

const shiftName = (shift: GuardDutyShift) =>
  shift === "day" ? "ผลัดกลางวัน" : "ผลัดกลางคืน";

export default function PlanShiftChangeModal({
  open,
  mode,
  from,
  to,
  hasUnsavedChanges,
  busy,
  error,
  onCancel,
  onSaveAndSwitch,
  onDiscardAndSwitch,
  onConfirm,
  onSaveAndCorrect,
  onDiscardAndCorrect,
  onConfirmEdit,
}: Props) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const saveRef = useRef<HTMLButtonElement>(null);
  const discardRef = useRef<HTMLButtonElement>(null);
  const cancelHandler = useRef(onCancel);
  const [pendingAction, setPendingAction] = useState<ShiftChangeAction | null>(null);
  const [actionError, setActionError] = useState("");

  const isBusy = busy || pendingAction !== null;
  // In edit-confirm, allow cancelling an untouched confirmation even if the
  // parent is loading/saving elsewhere. Never cancel an in-flight modal action.
  const cancelDisabled = mode === "edit-confirm" ? pendingAction !== null : isBusy;
  const cancelDisabledRef = useRef(cancelDisabled);
  cancelHandler.current = onCancel;
  cancelDisabledRef.current = cancelDisabled;

  useEffect(() => {
    if (!open) return;

    const previousFocus = document.activeElement as HTMLElement | null;
    cancelRef.current?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        if (!cancelDisabledRef.current) cancelHandler.current();
        return;
      }

      if (event.key !== "Tab") return;

      const buttons = [cancelRef.current, discardRef.current, saveRef.current]
        .filter((button): button is HTMLButtonElement =>
          button !== null && !button.disabled,
        );
      if (buttons.length === 0) {
        event.preventDefault();
        return;
      }

      const first = buttons[0];
      const last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      // The confirmation may have been opened by an input/textarea onFocus.
      // Restoring focus to that field would immediately reopen this modal
      // after Cancel, making the Cancel button appear nonfunctional.
      if (
        mode === "edit-confirm" &&
        (previousFocus instanceof HTMLInputElement ||
         previousFocus instanceof HTMLTextAreaElement)
      ) {
        return;
      }
      previousFocus?.focus();
    };
  }, [open]);

  useEffect(() => {
    if (open) setActionError("");
    else setPendingAction(null);
  }, [open, from, to]);

  async function runAction(
    action: ShiftChangeAction,
    callback: ((toShift: GuardDutyShift) => void | Promise<void>) | undefined,
  ) {
    if (isBusy || !callback) return;

    setActionError("");
    setPendingAction(action);
    try {
      await callback(to);
    } catch (cause) {
      setActionError(
        cause instanceof Error && cause.message
          ? cause.message
          : "ไม่สามารถดำเนินการเปลี่ยนผลัดได้ กรุณาลองอีกครั้ง",
      );
    } finally {
      setPendingAction(null);
    }
  }

  if (!open) return null;

  const isCorrection = mode === "correction";
  const isEditConfirmation = mode === "edit-confirm";
  const needsCorrectionChoice = isCorrection && hasUnsavedChanges;
  const missingCallback = isEditConfirmation
    ? !onConfirmEdit
    : needsCorrectionChoice
      ? !onSaveAndCorrect || !onDiscardAndCorrect
      : isCorrection
        ? !onConfirm
        : !onSaveAndSwitch || !onDiscardAndSwitch;

  const title = isEditConfirmation
    ? from === to
      ? "ยืนยันแก้ไขข้อมูลรายงาน"
      : "ยืนยันเปลี่ยนผลัดก่อนแก้ไขข้อมูล"
    : isCorrection
      ? "ยืนยันเปลี่ยนผลัดปัจจุบัน"
      : "ยืนยันบันทึกข้อมูลผลัดปัจจุบัน";

  const description = isEditConfirmation
    ? from === to
      ? `ต้องการแก้ไขข้อมูลรายงาน${shiftName(to)}ที่บันทึกไว้หรือไม่?`
      : `รายงานนี้บันทึกเป็น${shiftName(from)}แล้ว\nหากต้องการเพิ่ม แก้ไข หรือบันทึกข้อมูล\nโปรดยืนยันการเปลี่ยนผลัด`
    : isCorrection
      ? `รายงานบันทึกเป็น${shiftName(from)}แล้ว ต้องการแก้ไขเป็น${shiftName(to)}หรือไม่?`
      : `ข้อมูลที่ท่านเลือกคือ${shiftName(from)} ต้องการเปลี่ยนเป็น${shiftName(to)}หรือไม่`;

  return createPortal(
    <div className={styles.backdrop}>
      <div
        className={styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="plan-shift-title"
        aria-describedby="plan-shift-description"
      >
        {/* Match the warning icon used by PlannedValidationModal. */}
        <div
          aria-hidden="true"
          style={{
            boxSizing: "border-box",
            width: 48,
            height: 48,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            borderRadius: 12,
            border: "1px solid #f1b7b7",
            backgroundColor: "#fff0f0",
            margin: "0 auto 14px",
          }}
        >
          <span
            style={{
              color: "#d71d1d",
              fontSize: 30,
              lineHeight: 1,
              fontWeight: 700,
            }}
          >
            !
          </span>
        </div>

        <h2 id="plan-shift-title" className={styles.title}>
          {title}
        </h2>

        <p
          id="plan-shift-description"
          className={styles.description}
          style={isEditConfirmation && from !== to ? { whiteSpace: "pre-line" } : undefined}
        >
          {description}
        </p>

        {isEditConfirmation && hasUnsavedChanges && (
          <p className={styles.warning} role="alert">
            ยังมีข้อมูลที่แก้ไขค้างอยู่ กรุณาบันทึกหรือยกเลิกการแก้ไขค้างก่อนเปลี่ยนผลัด
          </p>
        )}

        {missingCallback && (
          <p className={styles.warning}>
            {isEditConfirmation
              ? "ยังไม่ได้เชื่อมการยืนยันก่อนแก้ไขผลัดจากหน้ารายงาน"
              : isCorrection
                ? "ยังไม่ได้เชื่อมการบันทึกและแก้ไขผลัดจากหน้ารายงาน"
                : "ยังไม่ได้เชื่อมการบันทึกและเปลี่ยนผลัดจากหน้ารายงาน"}
          </p>
        )}

        {(error || actionError) && (
          <p className={styles.error} role="alert">
            {actionError || error}
          </p>
        )}

        <div
          className={styles.actions}
          style={{ flexDirection: "column", alignItems: "stretch", gap: 10 }}
        >
          <button
            ref={cancelRef}
            type="button"
            disabled={cancelDisabled}
            className={styles.cancelButton}
            style={{ width: "100%", backgroundColor: "#d00000", color: "#fff", borderColor: "#d00000" }}
            onClick={onCancel}
          >
            ยกเลิก
          </button>

          {isEditConfirmation ? (
            <button
              ref={saveRef}
              type="button"
              disabled={isBusy || hasUnsavedChanges || !onConfirmEdit}
              className={styles.confirmButton}
              style={{ width: "100%" }}
              onClick={() => void runAction("confirm-edit", onConfirmEdit)}
            >
              {pendingAction === "confirm-edit"
                ? "กำลังยืนยันผลัด..."
                : from === to
                  ? "ยืนยันแก้ไขข้อมูล"
                  : "ยืนยัน"}
            </button>
          ) : isCorrection ? (
            needsCorrectionChoice ? (
              <>
                <button
                  ref={discardRef}
                  type="button"
                  disabled={isBusy || !onDiscardAndCorrect}
                  className={styles.cancelButton}
                  style={{ width: "100%" }}
                  onClick={() => void runAction("discard-correct", onDiscardAndCorrect)}
                >
                  {pendingAction === "discard-correct"
                    ? "กำลังแก้ไขผลัด..."
                    : "ไม่บันทึกข้อมูลและแก้ไขผลัด"}
                </button>
                <button
                  ref={saveRef}
                  type="button"
                  disabled={isBusy || !onSaveAndCorrect}
                  className={styles.confirmButton}
                  style={{ width: "100%" }}
                  onClick={() => void runAction("save-correct", onSaveAndCorrect)}
                >
                  {pendingAction === "save-correct"
                    ? "กำลังบันทึกและแก้ไขผลัด..."
                    : "บันทึกข้อมูลและแก้ไขผลัด"}
                </button>
              </>
            ) : (
              <button
                ref={saveRef}
                type="button"
                disabled={isBusy || !onConfirm}
                className={styles.confirmButton}
                style={{ width: "100%" }}
                onClick={() => void runAction("correct", () => onConfirm?.())}
              >
                {pendingAction === "correct" ? "กำลังแก้ไขผลัด..." : "ยืนยัน"}
              </button>
            )
          ) : (
            <>
              <button
                ref={discardRef}
                type="button"
                disabled={isBusy || !onDiscardAndSwitch}
                className={styles.cancelButton}
                style={{ width: "100%" }}
                onClick={() => void runAction("discard", onDiscardAndSwitch)}
              >
                {pendingAction === "discard"
                  ? "กำลังเปลี่ยนผลัด..."
                  : "ไม่ต้องการบันทึกข้อมูล"}
              </button>
              <button
                ref={saveRef}
                type="button"
                disabled={isBusy || !onSaveAndSwitch}
                className={styles.confirmButton}
                style={{ width: "100%" }}
                onClick={() => void runAction("save", onSaveAndSwitch)}
              >
                {pendingAction === "save" ? "กำลังบันทึกข้อมูล..." : "บันทึกข้อมูลล่าสุด"}
              </button>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
