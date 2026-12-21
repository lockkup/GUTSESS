import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import CameraModal from "@/components/CameraModal";
import type { SiteAccessPermission } from "./PlanSiteDetailModal";
import PlannedReportValidationModal from "./PlannedValidationModal";
import { guardsService } from "@/services/guards.service";
import styles from "./PlanDetailModal.module.css";

const isValidPersonnelCode = (code: string): boolean => /^[A-Z0-9]{6}$/.test(code);

/** กลุ่มรายละเอียดภายในจุดรักษาการณ์ของ RecorPlan */

export type PlanDetailType = "appearance" | "staffing" | "note";

/** รูปภาพที่ส่งกลับเป็นรูปที่เพิ่งถ่ายในรอบนี้เท่านั้น */

export type PlanDetailModalValue = {
  detail: string;
  staffName: string;
  /** รหัสพนักงานในรายการกำลังพล */
  personnelCode: string;
  /** การแต่งกายที่ไม่ถูกระเบียบ (แยกจากหมายเหตุ) */
  appearanceIssue: string;
  namePrefix?: string;
  position: string;
  imageDataUrl: string | null;
};

/** ข้อมูลพนักงานที่ค้นพบจากฐานข้อมูล ESS ผ่าน API ของหน้าหลัก */

export type PlanEmployeeSearchResult = {
  staffName: string;
  namePrefix?: string;
  position?: string;
};

export type PlanDetailModalProps = {
  open: boolean;
  detailType: PlanDetailType;
  /** ชื่อจุดตรวจจากข้อมูลจริงของหน้าหลัก */
  siteName?: string;
  /** สีแถบหัวข้อสำหรับใช้ Modal ร่วมกันในข้อ 3–6 */
  headerColor?: "blue" | "red" | "yellow";
  /** เช่น 2.1.1 หรือ 2.1.1.2 */
  itemNumber?: string;
  /** ชื่อหัวข้อจากหน้าหลัก; ไม่ระบุจะใช้ชื่อมาตรฐานตาม detailType */
  sectionTitle?: string;
  editing?: boolean;
  /** ค่าเดิมของรายการที่กำลังแก้ไข (รวมรูปที่ถ่ายไว้ใน draft ของรายงานนี้) */
  initialValue?: Partial<PlanDetailModalValue> | null;
  disabled?: boolean;
  /** เปิดใช้เมื่อรายการนั้นบังคับให้ต้องถ่ายรูปใหม่ */
  requireNewPhoto?: boolean;
  /** สิทธิ์จุดรักษาการณ์: ใช้ซ่อนรูปเดิมและปิดกล้องเฉพาะกำลังพล */
  siteAccessPermission?: SiteAccessPermission | null;
  maxLength?: number;
  onClose: () => void;
  /** คง prop เดิมเพื่อความเข้ากันได้; การค้นหาใน Modal นี้อ่านจาก guards โดยตรง */
  onSearchEmployee?: (personnelCode: string) => Promise<PlanEmployeeSearchResult | null>;
  /** ส่งค่ากลับหน้าหลักให้เป็นผู้จัดการ state และบันทึกผ่าน API */
  onSave: (value: PlanDetailModalValue) => void | Promise<void>;
};

/**
 * หน้าต่างเพิ่ม/แก้ไขรายละเอียดจุดรักษาการณ์ (ตามแผน)
 * - appearance: ระบุการแต่งกายที่ไม่ถูกระเบียบ
 * - staffing: ระบุชื่อ ตำแหน่ง และรายละเอียดกำลังพล
 * - note: กรอกรายการข้อความของหัวข้อ 3–6 โดยไม่แสดงช่องรูป/ชื่อพนักงาน
 * - ใช้ CameraModal เดิม; แสดงรูปที่ถ่ายไว้ใน draft เฉพาะตอนแก้ไข แต่ไม่ใช้รูปจากรายงานเก่า
 * - ข้อมูลพนักงานแสดงจากผลค้นหา ESS เท่านั้น ไม่ให้กรอกชื่อ/ตำแหน่งเอง
 */

export default function PlanDetailModal({
  open,
  detailType,
  siteName = "",
  headerColor,
  itemNumber,
  sectionTitle,
  editing = false,
  initialValue = null,
  disabled = false,
  requireNewPhoto = false,
  siteAccessPermission = null,
  maxLength = 1000,
  onClose,
  onSave,
}: PlanDetailModalProps) {
  const initialDetail = initialValue?.detail ?? "";
  const initialStaffName = initialValue?.staffName ?? "";
  const initialNamePrefix = initialValue?.namePrefix ?? "";
  const initialPosition = initialValue?.position ?? "";
  const initialCode = initialValue?.personnelCode?.trim().toUpperCase() ?? "";
  // ไม่ตัดรหัสเดิมที่ผิดรูปแบบให้กลายเป็นรหัสของคนอื่นโดยอัตโนมัติ
  const initialPersonnelCode = isValidPersonnelCode(initialCode) ? initialCode : "";
  const initialAppearanceIssue = initialValue?.appearanceIssue ?? "";
  const [detail, setDetail] = useState(initialDetail);
  const [staffName, setStaffName] = useState(initialStaffName);
  const [namePrefix, setNamePrefix] = useState(initialNamePrefix);
  const [position, setPosition] = useState(initialPosition);
  const [personnelCode, setPersonnelCode] = useState(initialPersonnelCode);
  const [appearanceIssue, setAppearanceIssue] = useState(initialAppearanceIssue);
  const [searchingEmployee, setSearchingEmployee] = useState(false);
  const [searchMessage, setSearchMessage] = useState("");
  const [notFoundPersonnelCode, setNotFoundPersonnelCode] = useState("");
  const [employeeAlert, setEmployeeAlert] = useState("");

  // รายการเดิมที่มีรหัสและชื่อแล้ว ยังแก้ไขรายละเอียดอื่นได้โดยไม่ทำข้อมูลเดิมหาย
  const [verifiedPersonnelCode, setVerifiedPersonnelCode] = useState(
    editing && initialPersonnelCode.trim() && initialStaffName.trim() ? initialPersonnelCode.trim() : "",
  );

  // ป้องกันผลค้นหาเก่ากลับมาทับข้อมูลหลังผู้ใช้เปลี่ยนรหัสหรือปิดฟอร์ม
  const searchRequestIdRef = useRef(0);
  const [imageDataUrl, setImageDataUrl] = useState<string | null>(null);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const dialogRef = useRef<HTMLDivElement>(null);
  const personnelCodeInputRef = useRef<HTMLInputElement>(null);
  const detailInputRef = useRef<HTMLTextAreaElement>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const descriptionId = useId();
  const errorId = useId();
  const busy = saving || disabled;
  const isStaffing = detailType === "staffing";
  const photographyProhibited = isStaffing && (
    siteAccessPermission === "allow-entry-no-photo" ||
    siteAccessPermission === "deny-entry-photo"
  );
  const isAppearance = detailType === "appearance";
  const isNote = detailType === "note";
  const headerStyle = headerColor ?? (isStaffing ? "blue" : "red");

  // รูปนี้มีไว้แสดงในหน้าแก้ไขเท่านั้น ไม่ถือเป็นรูปที่ถ่ายใหม่ในครั้งนี้
  const existingPhotoDataUrl = editing && isStaffing ? (initialValue?.imageDataUrl ?? null) : null;
  const displayedPhotoDataUrl = photographyProhibited ? null : (imageDataUrl ?? existingPhotoDataUrl);
  useEffect(() => {
    if (photographyProhibited && cameraOpen) setCameraOpen(false);
  }, [photographyProhibited, cameraOpen]);
  useEffect(() => {
    searchRequestIdRef.current += 1;
    if (!open) return;
    setDetail(initialDetail);
    setStaffName(initialStaffName);
    setNamePrefix(initialNamePrefix);
    setPosition(initialPosition);
    setPersonnelCode(initialPersonnelCode);
    setAppearanceIssue(initialAppearanceIssue);
    setSearchingEmployee(false);
    setSearchMessage("");
    setNotFoundPersonnelCode("");
    setEmployeeAlert("");
    setVerifiedPersonnelCode(
      editing && initialPersonnelCode.trim() && initialStaffName.trim() ? initialPersonnelCode.trim() : "",
    );
    setImageDataUrl(null); // เริ่มโดยยังไม่มีรูปใหม่; รูปเดิมแสดงจาก initialValue โดยไม่แก้ไข
    setError("");
    setSaving(false);
    setCameraOpen(false);
  }, [open, detailType, editing, initialDetail, initialStaffName, initialNamePrefix, initialPosition, initialPersonnelCode, initialAppearanceIssue]);
  useEffect(() => {
    if (!open) return;
    previouslyFocusedRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
      previouslyFocusedRef.current?.focus();
    };
  }, [open]);
  useEffect(() => {
    if (open && !cameraOpen) {
      (isStaffing ? personnelCodeInputRef.current : detailInputRef.current)?.focus();
    }
  }, [open, cameraOpen, detailType]);
  useEffect(() => {
    if (!open || cameraOpen || busy) return;
    function handleEscape(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        // ขณะมี Modal แจ้งเตือน ให้ PlannedValidationModal จัดการ Escape เอง
        if (!employeeAlert) onClose();
      }
    }
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [open, cameraOpen, busy, onClose, employeeAlert]);
  if (!open) return null;
  const title = sectionTitle?.trim() ||
    (isStaffing ? "กำลังพลประจำจุดรักษาการณ์" : isNote ? "รายละเอียดรายงาน" : "การแต่งกาย (ไม่ถูกระเบียบที่กำหนด)");

  // ข้อ 3–6: หัวข้อสั้นในแถบสี และชื่อหัวข้อจริงอยู่ในเนื้อหาฟอร์ม
  const noteSectionNo = isNote
    ? (itemNumber?.match(/^([2-6])(?:\.|$)/)?.[1] ?? title.match(/^([2-6])\s*\./)?.[1])
    : undefined;
  const noteSectionTitle = isNote ? title.replace(/^[2-6]\s*\.\s*/, "") : "";
  const compactModal = isAppearance || isNote;
  async function handlePersonnelSearch() {
    const code = personnelCode.trim();
    // รหัส 1–5 ตัว: แจ้งเตือนด้วย Modal เดิม ไม่เรียก Backend
    if (!isValidPersonnelCode(code)) {
      if (code.length >= 1 && code.length <= 5) {
        setEmployeeAlert("กรุณาระบุรหัสพนักงาน 6 ตัว (ตัวอักษรภาษาอังกฤษหรือตัวเลข)");
      } else {
        personnelCodeInputRef.current?.focus();
      }
      return;
    }
    const requestId = ++searchRequestIdRef.current;
    setVerifiedPersonnelCode("");
    setNotFoundPersonnelCode("");
    setStaffName("");
    setNamePrefix("");
    setPosition("");
    setError("");
    setSearchingEmployee(true);
    setSearchMessage("");
    try {
      // ค้นหาพนักงานจากตาราง guards เท่านั้น ไม่เกี่ยวกับ Lookup รายงานเก่า
      const guard = await guardsService.getGuardById(code);
      if (requestId !== searchRequestIdRef.current) return;
      if (!guard?.full_name?.trim()) {
        setNotFoundPersonnelCode(code);
        setEmployeeAlert("ไม่พบข้อมูลพนักงาน");
        return;
      }
      setStaffName(guard.full_name.trim());
      setNamePrefix(guard.name_prefix?.trim() ?? "");
      setPosition(guard.position_name?.trim() ?? "");
      setVerifiedPersonnelCode(code);
    } catch (searchError) {
      if (requestId !== searchRequestIdRef.current) return;
      // 404 ของข้อมูลพนักงานถูกแปลงเป็น null ใน guardsService แล้ว;
      // ข้อผิดพลาด Backend/Network ต้องแสดงจริง ไม่ตีความว่าไม่พบพนักงาน
      setSearchMessage(
        searchError instanceof Error && searchError.message
          ? searchError.message
          : "ค้นหาข้อมูลพนักงานไม่สำเร็จ",
      );
    } finally {
      if (requestId === searchRequestIdRef.current) setSearchingEmployee(false);
    }
  }
  function handleClose() {
    if (!busy && !cameraOpen && !employeeAlert) onClose();
  }
  function closeEmployeeAlert() {
    setEmployeeAlert("");
  }
  function handleKeyboardTrap(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Tab") return;
    const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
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
  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || cameraOpen || searchingEmployee || employeeAlert) return;
    const cleanDetail = detail.trim();
    const cleanStaffName = staffName.trim();
    const cleanPosition = position.trim();
    if (isStaffing && !isValidPersonnelCode(personnelCode)) {
      personnelCodeInputRef.current?.focus();
      return;
    }
    if (isStaffing && (verifiedPersonnelCode !== personnelCode.trim() || !cleanStaffName)) {
      setEmployeeAlert(notFoundPersonnelCode === personnelCode.trim()
        ? "ไม่พบข้อมูลพนักงาน"
        : "กรุณาค้นหาข้อมูลพนักงานก่อนบันทึก");
      return;
    }
    if (!isStaffing && !cleanDetail) {
      setError("กรุณาระบุรายละเอียด");
      detailInputRef.current?.focus();
      return;
    }
    if (isStaffing && !photographyProhibited && requireNewPhoto && !imageDataUrl) {
      setError("กรุณาถ่ายรูปใหม่ก่อนบันทึก");
      return;
    }
    setError("");
    setSaving(true);
    try {
      await onSave({
        detail: cleanDetail,
        staffName: isStaffing ? cleanStaffName : "",
        personnelCode: isStaffing ? personnelCode.trim() : "",
        appearanceIssue: isStaffing ? appearanceIssue.trim() : "",
        namePrefix: isStaffing ? namePrefix : "",
        position: isStaffing ? cleanPosition : "",
        imageDataUrl: isStaffing && !photographyProhibited ? imageDataUrl : null,
      });
      onClose();
    } catch (saveError) {
      setError(
        saveError instanceof Error && saveError.message
          ? saveError.message
          : "ไม่สามารถบันทึกข้อมูลได้ กรุณาลองอีกครั้ง",
      );
    } finally {
      setSaving(false);
    }
  }
  return (
    <>
      {!cameraOpen && (
        <div
          className={`${styles.backdrop} ${isNote ? styles.noteBackdrop : compactModal ? styles.compactBackdrop : ""}`}
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) handleClose();
          }}
        >
          <div
            ref={dialogRef}
            className={`${styles.dialog} ${isNote ? styles.noteDialog : compactModal ? styles.compactDialog : ""}`}
            role="dialog"
            aria-modal="true"
            aria-hidden={isStaffing && Boolean(employeeAlert)}
            aria-labelledby={titleId}
            aria-describedby={isStaffing ? undefined : descriptionId}
            onKeyDown={handleKeyboardTrap}
          >
            <header className={`${styles.header} ${headerStyle === "red" ? styles.alertHeader : headerStyle === "yellow" ? styles.yellowHeader : ""}`}>
              <h2 id={titleId} className={styles.title}>
                {isNote && noteSectionNo
                  ? `${editing ? "แก้ไขข้อมูล" : "เพิ่มข้อมูล"} ข้อ ${noteSectionNo}`
                  : isStaffing
                    ? (editing ? "แก้ไขข้อมูล" : "เพิ่มข้อมูล")
                    : `${editing ? "แก้ไขข้อมูล" : "เพิ่มข้อมูล"} — ${title}`}
              </h2>
              <button
                type="button"
                className={styles.closeButton}
                aria-label="ปิดหน้าต่าง"
                disabled={busy}
                onClick={handleClose}
              >
                ×
              </button>
            </header>
            <form className={styles.form} onSubmit={(event) => void handleSubmit(event)}>
              {isNote ? (
                <p id={descriptionId} className={styles.noteDescription}>
                  {noteSectionTitle}
                </p>
              ) : !isStaffing && (siteName || itemNumber) ? (
                <p id={descriptionId} className={styles.context}>
                  {siteName && <><strong>จุดรักษาการณ์:</strong> {siteName}</>}
                  {itemNumber ? <span className={styles.itemNumber}>รายการ {itemNumber}</span> : null}
                </p>
              ) : null}
              {isStaffing && (
                <>
                  <label className={styles.label} htmlFor={`${titleId}-employee-code`}>
                    รหัสพนักงาน <span className={styles.required}>*</span>
                  </label>
                  <div className={styles.employeeSearchRow}>
                    <input
                      ref={personnelCodeInputRef}
                      id={`${titleId}-employee-code`}
                      className={styles.input}
                      type="text"
                      inputMode="text"
                      value={personnelCode}
                      maxLength={6}
                      disabled={busy}
                      autoComplete="off"
                      onChange={(event) => {
                        searchRequestIdRef.current += 1;
                        setPersonnelCode(event.target.value.replace(/[^a-zA-Z0-9]/g, "").toUpperCase().slice(0, 6));
                        setVerifiedPersonnelCode("");
                        setNotFoundPersonnelCode("");
                        setStaffName("");
                        setNamePrefix("");
                        setPosition("");
                        setSearchingEmployee(false);
                        setSearchMessage("");
                        setError("");
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          void handlePersonnelSearch();
                        }
                      }}
                    />
                    <button
                      type="button"
                      className={styles.employeeSearchButton}
                      disabled={busy || searchingEmployee}
                      onClick={() => void handlePersonnelSearch()}
                    >
                      {searchingEmployee ? "กำลังค้นหา..." : "ค้นหา"}
                    </button>
                  </div>
                  {searchMessage && <p className={styles.employeeSearchMessage} role="status">{searchMessage}</p>}
                  <div className={styles.employeeNameRow}>
                    <div className={styles.employeeNameField}>
                      <label className={styles.label} htmlFor={`${titleId}-prefix`}>
                        คำนำหน้า
                      </label>
                      <input
                        id={`${titleId}-prefix`}
                        className={styles.input}
                        type="text"
                        value={namePrefix}
                        readOnly
                        maxLength={20}
                        placeholder="แสดงข้อมูลอัตโนมัติ"
                      />
                    </div>
                    <div className={styles.employeeNameField}>
                      <label className={styles.label} htmlFor={`${titleId}-name`}>
                        ชื่อ-นามสกุล <span className={styles.required}>*</span>
                      </label>
                      <input
                        id={`${titleId}-name`}
                        className={styles.input}
                        type="text"
                        value={staffName}
                        maxLength={200}
                        autoComplete="off"
                        readOnly
                        placeholder="แสดงข้อมูลอัตโนมัติ"
                      />
                    </div>
                  </div>
                  <label className={styles.label} htmlFor={`${titleId}-position`}>
                    ตำแหน่ง / หน้าที่
                  </label>
                  <input
                    id={`${titleId}-position`}
                    className={styles.input}
                    type="text"
                    value={position}
                    maxLength={150}
                    readOnly
                    placeholder="แสดงข้อมูลอัตโนมัติ"
                  />
                </>
              )}
              {isStaffing && (
                <>
                  <label className={styles.label} htmlFor={`${titleId}-appearance-issue`}>
                    การแต่งกาย (ไม่ถูกระเบียบที่กำหนด)
                  </label>
                  <textarea
                    id={`${titleId}-appearance-issue`}
                    className={styles.appearanceIssueInput}
                    value={appearanceIssue}
                    rows={2}
                    maxLength={250}
                    disabled={busy}
                    placeholder="ระบุการแต่งกายที่ไม่ถูกระเบียบ (ถ้ามี)"
                    onChange={(event) => { setAppearanceIssue(event.target.value); setError(""); }}
                  />
                </>
              )}
              <label className={styles.label} htmlFor={`${titleId}-detail`}>
                {isStaffing ? "ข้อมูลเพิ่มเติม" : isNote ? "รายละเอียด" : "รายละเอียดสิ่งที่พบ"}
                {!isStaffing && <span className={styles.required}> *</span>}
              </label>
              <textarea
                ref={detailInputRef}
                id={`${titleId}-detail`}
                className={`${styles.textarea} ${isNote ? styles.noteTextarea : ""} ${isStaffing ? styles.specialAgreementInput : ""}`}
                value={detail}
                rows={isAppearance || isNote ? 3 : 4}
                maxLength={maxLength}
                required={!isStaffing}
                disabled={busy}
                placeholder="กรอกรายละเอียด"
                onChange={(event) => { setDetail(event.target.value); setError(""); }}
              />
              <div className={styles.charCount}>{detail.length}/{maxLength} ตัวอักษร</div>
              {isStaffing && !photographyProhibited && <div className={styles.photoSection}>
                <div className={styles.photoHeading}>
                  {imageDataUrl ? "รูปภาพที่ถ่ายใหม่" : existingPhotoDataUrl ? "รูปภาพที่ถ่ายไว้" : "รูปภาพที่ถ่ายใหม่"} {requireNewPhoto ? <span className={styles.required}>*</span> : <span className={styles.optional}>(ถ้ามี)</span>}
                </div>
                <p className={styles.photoHint}>
                  {existingPhotoDataUrl
                    ? requireNewPhoto
                      ? "รูปเดิมใช้สำหรับดูเท่านั้น กรุณาถ่ายรูปใหม่ก่อนบันทึก"
                      : "แสดงรูปที่ถ่ายไว้สำหรับรายการนี้ หากต้องการเปลี่ยนให้ถ่ายรูปใหม่"
                    : "ใช้กล้องถ่ายใหม่เท่านั้น ไม่ดึงรูปภาพจากรายงานเดิม"}
                </p>
                {displayedPhotoDataUrl ? (
                  <div className={styles.photoPreview}>
                    <img
                      src={displayedPhotoDataUrl}
                      alt={imageDataUrl ? "รูปภาพที่เพิ่งถ่าย" : "รูปภาพที่ถ่ายไว้ในรายการนี้"}
                    />
                    {imageDataUrl ? (
                      <div className={styles.photoActions}>
                        <button type="button" className={styles.cameraButton} disabled={busy} onClick={() => setCameraOpen(true)}>ถ่ายใหม่</button>
                        <button type="button" className={styles.removeButton} disabled={busy} onClick={() => setImageDataUrl(null)}>นำรูปใหม่ออก</button>
                      </div>
                    ) : (
                      <button type="button" className={styles.cameraButton} disabled={busy} onClick={() => setCameraOpen(true)}>
                        ถ่ายรูปใหม่
                      </button>
                    )}
                  </div>
                ) : (
                  <button type="button" className={styles.cameraButton} disabled={busy} onClick={() => setCameraOpen(true)}>
                    เปิดกล้องถ่ายรูป
                  </button>
                )}
              </div>}
              {error && <p id={errorId} className={styles.error} role="alert">{error}</p>}
              <div className={styles.actions}>
                <button type="button" className={styles.cancelButton} onClick={handleClose} disabled={busy}>
                  ยกเลิก
                </button>
                <button type="submit" className={styles.saveButton} disabled={busy || searchingEmployee}>
                  {saving ? "กำลังบันทึก..." : "บันทึก"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {isStaffing && !cameraOpen && (
        <PlannedReportValidationModal
          isOpen={Boolean(employeeAlert)}
          onClose={closeEmployeeAlert}
          message={employeeAlert}
        />
      )}
      {isStaffing && <CameraModal
        open={cameraOpen && !photographyProhibited}
        onClose={() => setCameraOpen(false)}
        onCaptured={(dataUrl) => {
          if (photographyProhibited) {
            setCameraOpen(false);
            return;
          }
          if (!/^data:image\/(?:jpeg|jpg|png|webp);base64,/i.test(dataUrl)) {
            setError("รูปภาพจากกล้องไม่ถูกต้อง กรุณาถ่ายใหม่");
            setCameraOpen(false);
            return;
          }
          setImageDataUrl(dataUrl);
          setError("");
          setCameraOpen(false);
        }}
      />}
    </>
  );
}
