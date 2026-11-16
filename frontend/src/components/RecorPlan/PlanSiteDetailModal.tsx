import { useEffect, useId, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, ReactNode } from "react";
import { createPortal } from "react-dom";
import { TbCamera, TbCameraOff } from "react-icons/tb";
import { FaPersonWalking } from "react-icons/fa6";
import CameraModal from "@/components/CameraModal";
import styles from "./PlanSiteDetailModal.module.css";
import iconStyles from "./PlanSiteModal.module.css";

/** ข้อมูลที่หน้ารายงานส่งมาเพื่อแสดงใน Modal รายละเอียดของข้อ 2 */
export type PlanSiteDetailRow = {
  id: string;
  text: string;
  detail?: string;
  staffName?: string;
  namePrefix?: string;
  position?: string;
  imageDataUrl?: string | null;
};

type DetailGroup = "staffing" | "appearance";

/** สิทธิ์เข้าพื้นที่สำหรับจุดรักษาการณ์ที่เลือก */
export type SiteAccessPermission =
  | "allow-entry-photo"
  | "allow-entry-no-photo"
  | "deny-entry-photo";

export type PlanSiteDetailModalProps = {
  open: boolean;
  siteName: string;
  siteNumber: number;
  staffingRows: PlanSiteDetailRow[];
  appearanceRows: PlanSiteDetailRow[];
  siteAccessPermission?: SiteAccessPermission | null;
  onSiteAccessPermissionChange: (value: SiteAccessPermission) => void;
  /** เปลี่ยนชื่อจุดรักษาการณ์ในรายการหลัก โดยคงรหัสและข้อมูลย่อยเดิม */
  onRenameSite: (nextName: string) => void;
  /** บันทึกข้อมูลของรายงานผ่าน callback จากหน้ารายงานหลัก */
  onSave: (nextSiteName: string) => void | Promise<void>;
  busy?: boolean;
  /** หยุด Escape / การดัก Tab ของ Modal ชั้นนอกขณะเปิด Modal เพิ่มหรือแก้ไข */
  childModalOpen?: boolean;
  message?: string;
  onClose: () => void;
  onAdd: (group: DetailGroup) => void;
  onEdit: (group: DetailGroup, rowId: string) => void;
  onDelete: (group: DetailGroup, rowId: string) => void;
  /** ถ่ายรูปใหม่ให้กำลังพลในแถวที่เลือก โดยไม่เปิดฟอร์มแก้ไขข้อมูล */
  onPhotoCaptured: (rowId: string, imageDataUrl: string) => void;
};

function Chevron({ open }: { open: boolean }) {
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

/** หน้าต่างรายละเอียดจุดรักษาการณ์ 2.x.1 — แยก UI / CSS จาก RecorPlan */
export default function PlanSiteDetailModal({
  open,
  siteName,
  siteNumber,
  staffingRows,
  siteAccessPermission = null,
  onSiteAccessPermissionChange,
  onRenameSite,
  onSave,
  busy = false,
  childModalOpen = false,
  message = "",
  onClose,
  onAdd,
  onEdit,
  onDelete,
  onPhotoCaptured,
}: PlanSiteDetailModalProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const headingId = useId();
  const photographyProhibited = siteAccessPermission === "allow-entry-no-photo" ||
    siteAccessPermission === "deny-entry-photo";
  const [photoRowId, setPhotoRowId] = useState<string | null>(null);
  const [previewPhoto, setPreviewPhoto] = useState<{ src: string; alt: string } | null>(null);
  const previewCloseRef = useRef<HTMLButtonElement>(null);
  const [editedSiteName, setEditedSiteName] = useState(siteName);
  const [openGroups, setOpenGroups] = useState<Record<DetailGroup, boolean>>({
    staffing: true,
    appearance: true,
  });

  // Hide any open photo viewer/camera when this site prohibits photography.
  // Keep existing image data unchanged for the report history.
  useEffect(() => {
    if (!photographyProhibited) return;
    setPhotoRowId(null);
    setPreviewPhoto(null);
  }, [photographyProhibited]);

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialogRef.current?.focus();

    return () => {
      document.body.style.overflow = oldOverflow;
      previousFocusRef.current?.focus();
    };
  }, [open]);

  // ซิงก์ชื่อเมื่อเปิดจุดรักษาการณ์หรือเมื่อเปลี่ยนชื่อจากหน้าหลัก
  useEffect(() => {
    if (!open) return;
    setEditedSiteName(siteName);
  }, [open, siteName]);

  useEffect(() => {
    if (!previewPhoto) return;
    previewCloseRef.current?.focus();
    function handlePreviewEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        setPreviewPhoto(null);
      }
    }
    document.addEventListener("keydown", handlePreviewEscape);
    return () => document.removeEventListener("keydown", handlePreviewEscape);
  }, [previewPhoto]);

  useEffect(() => {
    if (!open || busy || childModalOpen || photoRowId !== null || previewPhoto !== null) return;
    function handleEscape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      // ถ้าชื่อถูกแก้ ให้ส่งชื่อใหม่กลับหน้าหลักก่อนปิด Modal
      const nextName = editedSiteName.trim();
      if (nextName && nextName !== siteName) onRenameSite(nextName);
      onClose();
    }
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [open, busy, childModalOpen, photoRowId, previewPhoto, editedSiteName, siteName, onRenameSite, onClose]);

  if (!open) return null;

  const siteLabel = `2.${siteNumber}`;

  function commitSiteName() {
    if (busy || childModalOpen) return;
    const nextName = editedSiteName.trim();
    if (!nextName) {
      setEditedSiteName(siteName);
      return;
    }
    if (nextName !== siteName) onRenameSite(nextName);
  }

  function closeSiteModal() {
    if (busy || childModalOpen) return;
    commitSiteName();
    onClose();
  }

  function saveSiteModal() {
    if (busy || childModalOpen) return;
    const nextName = editedSiteName.trim();
    if (!nextName) {
      setEditedSiteName(siteName);
      return;
    }
    // ให้หน้ารายงานหลักสร้าง draft ล่าสุดและบันทึกผ่าน onSave
    void onSave(nextName);
  }

  function toggle(group: DetailGroup) {
    setOpenGroups((current) => ({ ...current, [group]: !current[group] }));
  }

  function handleFocusTrap(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Tab" || childModalOpen || photoRowId !== null || previewPhoto !== null) return;
    const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], input:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    if (!focusable?.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function renderGroup(group: DetailGroup, heading: string, content: ReactNode) {
    return (
      <section className={styles.section}>
        <button
          type="button"
          className={`${styles.sectionHeader} ${group === "appearance" ? styles.redHeader : ""}`}
          aria-expanded={openGroups[group]}
          onClick={() => toggle(group)}
        >
          <span>{heading}</span>
          <Chevron open={openGroups[group]} />
        </button>
        {openGroups[group] && <div className={styles.sectionBody}>{content}</div>}
      </section>
    );
  }

  function renderStaffing() {
    return (
      <>
        <button type="button" className={styles.addRow} onClick={() => onAdd("staffing")}>
          + กดเพิ่มข้อมูล
        </button>
        <table className={`${styles.detailTable} ${styles.staffingTable}`}>
          <colgroup>
            <col className={styles.staffingNumberColumn} />
            <col className={styles.staffingInfoColumn} />
            <col className={styles.staffingPreviewColumn} />
            <col className={styles.staffingAttachColumn} />
            <col className={styles.staffingEditColumn} />
            <col className={styles.staffingDeleteColumn} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">ลำดับ</th>
              <th scope="col">ข้อมูลกำลังพล</th>
              <th scope="colgroup" colSpan={2}>รูปภาพ</th>
              <th scope="colgroup" colSpan={2}>ดำเนินการ</th>
            </tr>
          </thead>
          <tbody>
            {staffingRows.map((row, index) => {
              const staffName = [row.namePrefix, row.staffName || row.text]
                .filter(Boolean)
                .join(" ");
              return (
                <tr key={row.id}>
                  <td className={styles.rowNumber}>{index + 1}</td>
                  <td className={styles.staffingPerson}>
                    <div className={styles.staffingName}>{staffName || "-"}</div>
                    {row.position && (
                      <div className={styles.staffingPosition}>ตำแหน่ง: {row.position}</div>
                    )}
                  </td>
                  <td className={styles.staffingPhotoCell}>
                    {!photographyProhibited && row.imageDataUrl ? (
                      <button
                        type="button"
                        className={styles.thumbnailButton}
                        disabled={busy || childModalOpen}
                        aria-label={`ดูรูปถ่ายขนาดใหญ่ของ ${staffName || "พนักงาน"}`}
                        onClick={() => setPreviewPhoto({
                          src: row.imageDataUrl!,
                          alt: `รูปถ่ายของ ${staffName || "พนักงาน"}`,
                        })}
                      >
                        <img
                          className={styles.staffingThumbnail}
                          src={row.imageDataUrl}
                          alt={`รูปถ่ายของ ${staffName || "พนักงาน"}`}
                        />
                      </button>
                    ) : (
                      <span
                        className={styles.noPhoto}
                        aria-label={photographyProhibited ? "ไม่อนุญาตให้แสดงรูปภาพ" : "ยังไม่มีรูปภาพ"}
                      >
                        -
                      </span>
                    )}
                  </td>
                  <td className={styles.staffingAttachCell}>
                    <button
                      type="button"
                      className={`${styles.photoLink} ${iconStyles.photoButton}`}
                      disabled={busy || childModalOpen || photographyProhibited}
                      onClick={() => {
                        if (!photographyProhibited) setPhotoRowId(row.id);
                      }}
                      aria-label={siteAccessPermission === "deny-entry-photo"
                        ? `ไม่อนุญาตให้เข้าพื้นที่และไม่ให้ถ่ายภาพของ ${staffName || "พนักงาน"}`
                        : siteAccessPermission === "allow-entry-no-photo"
                          ? `อนุญาตให้เข้าพื้นที่แต่ไม่ให้ถ่ายภาพของ ${staffName || "พนักงาน"}`
                          : `${row.imageDataUrl ? "ถ่ายรูปใหม่" : "ถ่ายรูป"}ของ ${staffName || "พนักงาน"}`}
                    >
                      {siteAccessPermission === "deny-entry-photo" ? (
                        <span className={iconStyles.noEntryIcon} aria-hidden="true">
                          <FaPersonWalking className={iconStyles.noEntryPerson} />
                        </span>
                      ) : siteAccessPermission === "allow-entry-no-photo" ? (
                        <TbCameraOff className={`${iconStyles.photoIcon} ${iconStyles.photoIconProhibited}`} aria-hidden="true" />
                      ) : (
                        <TbCamera className={iconStyles.photoIcon} aria-hidden="true" />
                      )}
                      {!photographyProhibited && (
                        <span>{row.imageDataUrl ? "ถ่ายใหม่" : "ถ่ายรูป"}</span>
                      )}
                    </button>
                  </td>
                  <td className={styles.actionCell}>
                    <button type="button" className={styles.editLink} onClick={() => onEdit("staffing", row.id)}>
                      แก้ไข
                    </button>
                  </td>
                  <td className={styles.actionCell}>
                    <button type="button" className={styles.deleteLink} onClick={() => onDelete("staffing", row.id)}>
                      ลบ
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!photographyProhibited && (
          <p className={styles.photoNote}>
            หมายเหตุ : ในการตรวจทุกครั้ง ต้องถ่ายรูปรปภ. จริงจากหน้างานเท่านั้น
          </p>
        )}
      </>
    );
  }

  return (
    <>
      {photoRowId === null && createPortal(
    <div
      className={styles.siteModalBackdrop}
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) closeSiteModal();
      }}
    >
      <div
        ref={dialogRef}
        className={styles.siteModalDialog}
        role="dialog"
        aria-modal={!childModalOpen}
        aria-hidden={childModalOpen || undefined}
        aria-labelledby={headingId}
        tabIndex={-1}
        onKeyDown={handleFocusTrap}
      >
        <header className={styles.siteModalHeader}>
          <h3 id={headingId} className={styles.siteModalTitle}>ข้อมูลจุดรักษาการณ์</h3>
          <button
            type="button"
            className={styles.siteModalClose}
            aria-label="ปิดรายละเอียดจุดรักษาการณ์"
            disabled={busy || childModalOpen}
            onClick={closeSiteModal}
          >
            ×
          </button>
        </header>
        <div className={styles.siteModalBody}>
          <div className={styles.siteNameEditArea}>
              <label className={styles.siteNameEditLabel} htmlFor={`${headingId}-edit-name`}>
                แก้ไขชื่อจุดรักษาการณ์:
              </label>
              <input
                id={`${headingId}-edit-name`}
                className={styles.siteNameEditInput}
                type="text"
                value={editedSiteName}
                maxLength={150}
                required
                disabled={busy || childModalOpen}
                onChange={(event) => setEditedSiteName(event.target.value)}
                onBlur={commitSiteName}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    event.currentTarget.blur();
                  }
                }}
              />
          </div>
          <fieldset
            className={styles.permissionFieldset}
            disabled={busy || childModalOpen}
          >
            <legend className={styles.permissionLegend}>การได้รับอนุญาตเข้าพื้นที่ตรวจหน่วยงาน</legend>
            <label className={`${styles.permissionOption} ${styles.permissionAllowed}`}>
              <input
                type="radio"
                name={`site-permission-${siteNumber}`}
                checked={siteAccessPermission === "allow-entry-photo"}
                onChange={() => onSiteAccessPermissionChange("allow-entry-photo")}
              />
              อนุญาตให้เข้าพื้นที่และถ่ายภาพได้
            </label>
            <label className={`${styles.permissionOption} ${iconStyles.permissionLimited}`}>
              <input
                type="radio"
                name={`site-permission-${siteNumber}`}
                checked={siteAccessPermission === "allow-entry-no-photo"}
                onChange={() => onSiteAccessPermissionChange("allow-entry-no-photo")}
              />
              อนุญาตให้เข้าพื้นที่แต่ไม่ให้ถ่ายภาพ
            </label>
            <label className={`${styles.permissionOption} ${styles.permissionDenied}`}>
              <input
                type="radio"
                name={`site-permission-${siteNumber}`}
                checked={siteAccessPermission === "deny-entry-photo"}
                onChange={() => onSiteAccessPermissionChange("deny-entry-photo")}
              />
              ไม่อนุญาตให้เข้าพื้นที่และไม่ให้ถ่ายภาพ
            </label>
          </fieldset>
          {renderGroup("staffing", `${siteLabel}.1 ตรวจสอบกำลังพล`, renderStaffing())}
          {message && <div className={styles.status} role="status">{message}</div>}
        </div>
        <footer className={styles.siteModalFooter}>
          <button type="button" className={styles.primaryButton} disabled={busy || childModalOpen} onClick={saveSiteModal}>
            บันทึกรายงาน
          </button>
          <button type="button" className={styles.backButton} disabled={busy || childModalOpen} onClick={closeSiteModal}>
            ย้อนกลับ
          </button>
        </footer>
      </div>
    </div>,
    document.body,
      )}
      {!photographyProhibited && previewPhoto && createPortal(
        <div
          className={styles.previewBackdrop}
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setPreviewPhoto(null);
          }}
        >
          <div
            className={styles.previewDialog}
            role="dialog"
            aria-modal="true"
            aria-label="ดูรูปภาพกำลังพล"
          >
            <button
              ref={previewCloseRef}
              type="button"
              className={styles.previewClose}
              aria-label="ปิดรูปภาพขยาย"
              onClick={() => setPreviewPhoto(null)}
            >
              ×
            </button>
            <img className={styles.previewImage} src={previewPhoto.src} alt={previewPhoto.alt} />
          </div>
        </div>,
        document.body,
      )}
      <CameraModal
        open={photoRowId !== null && !photographyProhibited}
        onClose={() => setPhotoRowId(null)}
        onCaptured={(dataUrl) => {
          if (photoRowId !== null && !photographyProhibited) {
            onPhotoCaptured(photoRowId, dataUrl);
          }
          setPhotoRowId(null);
        }}
      />
    </>
  );
}
