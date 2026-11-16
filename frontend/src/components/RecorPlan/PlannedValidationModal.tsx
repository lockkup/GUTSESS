import { useEffect, useId, useRef } from 'react';
import styles from './PlannedValidationModal.module.css';

interface PlannedReportValidationModalProps {
  isOpen: boolean;
  onClose: () => void;
  mode?: "save" | "add-personnel" | "select-shift" | "empty-report";
  /** ข้อความแจ้งเตือนจากฟอร์มอื่น (ถ้ามี); รองรับขึ้นบรรทัดใหม่ด้วย \n */
  message?: string;
}

/**
 * Validation modal for the Planned Work Report > Section 2 (guard posts).
 *
 * The parent must check these conditions before saving:
 * - A site-entry permission status is selected.
 * - At least one personnel entry is present.
 *
 * Personnel photos are OPTIONAL. This component only displays the warning;
 * it does not save data or call an API.
 */
export default function PlannedReportValidationModal({
  isOpen,
  onClose,
  mode = "save",
  message,
}: PlannedReportValidationModalProps) {
  const messageId = useId();
  const confirmButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!isOpen) return;

    const previouslyFocusedElement = document.activeElement as HTMLElement | null;
    confirmButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }

      // This dialog only contains one focusable control.
      if (event.key === 'Tab') {
        event.preventDefault();
        confirmButtonRef.current?.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);

    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      previouslyFocusedElement?.focus();
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div className={styles.overlay}>
      <div
        role="alertdialog"
        aria-modal="true"
        aria-label="แจ้งเตือนข้อมูลรายงานตามแผน"
        aria-describedby={messageId}
        className={styles.dialog}
      >
        <div className={styles.iconBox} aria-hidden="true">
          <span className={styles.iconText}>!</span>
        </div>

        <p id={messageId} className={styles.message}>
          {message !== undefined ? (
            message.split('\n').map((line, index) => (
              <span key={index}>{index > 0 && <br />}{line}</span>
            ))
          ) : mode === "select-shift" ? (
            <>
              กรุณาเลือกผลัดที่รปภ. ปฏิบัติงานก่อนเพิ่มข้อมูล
            </>
          ) : mode === "add-personnel" ? (
            <>
              กรุณาเลือกสถานะการอนุญาตเข้าพื้นที่
              <br />
              ก่อนเพิ่มข้อมูลกำลังพล
            </>
          ) : mode === "empty-report" ? (
            <>
              กรุณาระบุข้อมูล
              <br />
              ก่อนทำการบันทึกรายงาน
            </>
          ) : (
            <>
              กรุณาเลือกสถานะการอนุญาตเข้าพื้นที่
              <br />
              และเพิ่มข้อมูลกำลังพล
              <br />
              ก่อนบันทึกรายงาน
            </>
          )}
        </p>

        <button
          ref={confirmButtonRef}
          type="button"
          onClick={onClose}
          className={styles.confirmButton}
        >
          ตกลง
        </button>
      </div>
    </div>
  );
}
