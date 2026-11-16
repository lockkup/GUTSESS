import { createPortal } from "react-dom";
import styles from "./RequiredGuardPhotoModal.module.css";

export type MissingGuardPhotoIssue = {
  siteName: string;
  personnel: string[];
};

export type RequiredGuardPhotoModalProps = {
  issues: MissingGuardPhotoIssue[];
  onClose: () => void;
};

/** แสดงครั้งละ 1 จุดรักษาการณ์ โดยไม่แสดงรายชื่อ รปภ. */
function RequiredGuardPhotoDialog({
  issues,
  onClose,
}: RequiredGuardPhotoModalProps) {
  const issue = issues[0];

  if (!issue) return null;

  return (
    <div role="presentation" className={styles.overlay}>
      <section
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="required-guard-photo-title"
        aria-describedby="required-guard-photo-description"
        onKeyDown={(event) => {
          if (event.key === "Escape") onClose();
        }}
        className={styles.dialog}
      >
        <h3 id="required-guard-photo-title" className={styles.title}>
          ไม่สามารถบันทึกรายงานได้
        </h3>
        <div className={styles.content}>
          <p id="required-guard-photo-description" className={styles.description}>
            กรุณาถ่ายภาพ รปภ. ก่อนบันทึกรายงาน
            เนื่องจากเลือก “อนุญาตให้เข้าพื้นที่และถ่ายภาพได้”
          </p>
          <div className={styles.issue} aria-live="polite">
            <strong className={styles.issueTitle}>
              จุดรักษาการณ์: {issue.siteName}
            </strong>
            <div className={styles.missing}>
              ยังถ่ายภาพ รปภ. ไม่ครบ
            </div>
          </div>
        </div>
        <div className={styles.actions}>
          <button
            type="button"
            autoFocus
            onClick={onClose}
            className={styles.confirmButton}
          >
            ตกลง
          </button>
        </div>
      </section>
    </div>
  );
}

/** รับข้อมูลจุดที่รูปยังไม่ครบจาก RecorPlan โดยไม่เปลี่ยนกติกาการตรวจรูป */
export default function RequiredGuardPhotoModal({
  issues,
  onClose,
}: RequiredGuardPhotoModalProps) {
  if (!issues.length || typeof document === "undefined") return null;

  return createPortal(
    <RequiredGuardPhotoDialog issues={issues} onClose={onClose} />,
    document.body,
  );
}
