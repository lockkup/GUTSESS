
from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import DBConstants
from app.models.employees import Employees
from app.models.time_record import TimeRecord
from app.models.time_record_image import TimeRecordImage
from app.models.work_report import WorkReport
from app.models.work_report_plan_item import WorkReportPlanItem
from app.models.work_report_personnel import WorkReportPersonnel
from app.schemas.work_report_personnel import (
    MAX_WORK_REPORT_PERSONNEL_IMAGES,
    WorkReportPersonnelCreate,
    WorkReportPersonnelUpdate,
)
from app.services.image_storage import (
    ImageStorageError,
    ImageStorageService,
)


class WorkReportPersonnelService:
    IMAGE_TYPE = "work_report_plan"

    # ============================================================
    # Common validation
    # ============================================================

    @staticmethod
    def _not_found(detail: str) -> None:
        raise HTTPException(
            status_code=404,
            detail=detail,
        )

    @staticmethod
    def _conflict(detail: str) -> None:
        raise HTTPException(
            status_code=409,
            detail=detail,
        )

    @staticmethod
    def _employee(
        db: Session,
        code: str,
    ) -> Employees:
        employee = db.scalar(
            select(Employees).where(
                Employees.employee_code == code,
            )
        )

        if (
            employee is None
            or bool(getattr(employee, "mark_flag", False))
            or not employee.is_active
        ):
            WorkReportPersonnelService._not_found(
                "Employee not found or inactive"
            )

        return employee

    # ============================================================
    # Guard lookup and automatic field population
    # ============================================================

    @staticmethod
    def lookup_personnel(
        db: Session,
        personnel_code: str,
    ) -> dict[str, str | None]:
        """Read a guard from ESS guards; save its ID as personnel_code.

        No FK is required between work_report_personnel and guards.
        Keep audit users (created_by / updated_by) in employees.
        """
        code = personnel_code.strip()
        if not code or len(code) > 10:
            raise HTTPException(
                status_code=422,
                detail="Invalid personnel_code",
            )

        # Select explicit safe fields only; do not expose sensitive guard data.
        # LIMIT 2 detects ambiguous codes if guards has no unique constraint.
        guards = db.execute(
            text(
                "SELECT guards_id, fullname, position "
                "FROM guards WHERE guards_id = :code LIMIT 2"
            ),
            {"code": code},
        ).mappings().all()

        if not guards:
            WorkReportPersonnelService._not_found(
                "Guard personnel_code not found"
            )
        if len(guards) > 1:
            WorkReportPersonnelService._conflict(
                "Duplicate guards_id; cannot determine personnel"
            )

        guard = guards[0]
        raw_name = (guard["fullname"] or "").strip()
        position = (guard["position"] or "").strip() or None

        # guards.fullname may combine the Thai title with the actual name.
        # Unknown titles are left in full_name rather than discarded.
        prefix = None
        full_name = raw_name
        for title in (
            "นางสาว", "เด็กหญิง", "เด็กชาย", "ด.ญ.", "ด.ช.", "นาย", "นาง",
        ):
            if raw_name.startswith(title) and raw_name[len(title):].strip():
                prefix = title
                full_name = raw_name[len(title):].strip()
                break

        if (
            not full_name
            or len(full_name)
            > DBConstants.WORK_REPORT_PERSONNEL_FULL_NAME_LENGTH
        ):
            raise HTTPException(
                status_code=422,
                detail="Guard full name missing or exceeds personnel field length",
            )

        if (
            prefix is not None
            and len(prefix) > DBConstants.WORK_REPORT_PERSONNEL_NAME_PREFIX_LENGTH
        ):
            raise HTTPException(
                status_code=422,
                detail="Guard prefix exceeds personnel field length",
            )

        if (
            position is not None
            and len(position)
            > DBConstants.WORK_REPORT_PERSONNEL_POSITION_NAME_LENGTH
        ):
            raise HTTPException(
                status_code=422,
                detail="Guard position exceeds personnel field length",
            )

        return {
            "personnel_code": guard["guards_id"],
            "name_prefix": prefix,
            "full_name": full_name,
            "position_name": position,
        }

    @staticmethod
    def lookup_employee(
        db: Session,
        employee_code: str,
    ) -> dict[str, str | None]:
        """Compatibility for legacy lookup endpoints pending API migration.

        The value is a guards_id, NOT an employees.employee_code.
        This alias must not be used to persist an employee_code.
        """
        details = WorkReportPersonnelService.lookup_personnel(
            db, employee_code
        )
        return {
            "employee_code": details["personnel_code"],
            "name_prefix": details["name_prefix"],
            "full_name": details["full_name"],
            "position_name": details["position_name"],
        }

    # ============================================================
    # Validate planned report and section 2 site
    # ============================================================

    @staticmethod
    def _site(
        db: Session,
        item_id: int,
        *,
        for_write: bool = False,
    ) -> WorkReportPlanItem:

        stmt = select(WorkReportPlanItem).where(
            WorkReportPlanItem.work_report_plan_item_id
            == item_id,
        )

        if for_write:
            stmt = stmt.with_for_update()

        site = db.scalar(stmt)

        if (
            site is None
            or site.mark_flag
            or site.section_no != 2
        ):
            WorkReportPersonnelService._not_found(
                "Planned report section 2 site not found"
            )

        report_stmt = select(WorkReport).where(
            WorkReport.work_report_id
            == site.work_report_id,
        )

        if for_write:
            report_stmt = report_stmt.with_for_update()

        report = db.scalar(report_stmt)

        if (
            report is None
            or report.mark_flag
            or report.report_type != "planned"
        ):
            WorkReportPersonnelService._not_found(
                "Planned report not found"
            )

        if for_write and (
            not site.is_active
            or not report.is_active
            or report.report_status != "active"
        ):
            WorkReportPersonnelService._conflict(
                "Planned report or site is not active"
            )

        return site

    # ============================================================
    # Personnel lookup
    # ============================================================

    @staticmethod
    def _personnel(
        db: Session,
        personnel_id: int,
        *,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> WorkReportPersonnel:

        stmt = select(WorkReportPersonnel).where(
            WorkReportPersonnel.work_report_personnel_id
            == personnel_id,
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportPersonnel.mark_flag.is_(False),
            )

        if for_update:
            stmt = stmt.with_for_update()

        personnel = db.scalar(stmt)

        if personnel is None:
            WorkReportPersonnelService._not_found(
                "Planned report personnel not found"
            )

        WorkReportPersonnelService._site(
            db,
            personnel.work_report_plan_item_id,
            for_write=for_update,
        )

        return personnel

    # ============================================================
    # Sequence validation
    # ============================================================

    @staticmethod
    def _ensure_sequence(
        db: Session,
        site_id: int,
        sequence_no: int,
        exclude_id: int | None = None,
    ) -> None:

        stmt = select(
            WorkReportPersonnel.work_report_personnel_id
        ).where(
            WorkReportPersonnel.work_report_plan_item_id
            == site_id,
            WorkReportPersonnel.sequence_no
            == sequence_no,
            WorkReportPersonnel.mark_flag.is_(False),
        )

        if exclude_id is not None:
            stmt = stmt.where(
                WorkReportPersonnel.work_report_personnel_id
                != exclude_id,
            )

        if db.scalar(stmt) is not None:
            WorkReportPersonnelService._conflict(
                "Personnel sequence already exists at this site"
            )

    # ============================================================
    # Commit and refresh
    # ============================================================

    @staticmethod
    def _commit(
        db: Session,
        personnel: WorkReportPersonnel,
    ) -> WorkReportPersonnel:

        try:
            db.commit()
            db.refresh(personnel)
            return personnel

        except IntegrityError as exc:
            db.rollback()

            raise HTTPException(
                status_code=409,
                detail=(
                    "Duplicate sequence or invalid "
                    "personnel reference"
                ),
            ) from exc

    # ============================================================
    # Create
    # ============================================================

    @staticmethod
    def create_work_report_personnel(
        db: Session,
        payload: WorkReportPersonnelCreate,
    ) -> WorkReportPersonnel:

        data = payload.model_dump()

        WorkReportPersonnelService._site(
            db,
            data["work_report_plan_item_id"],
            for_write=True,
        )

        WorkReportPersonnelService._employee(
            db,
            data["created_by"],
        )

        # Use authoritative guards values when linked to a personnel code.
        if data["personnel_code"] is not None:
            data.update(
                WorkReportPersonnelService.lookup_personnel(
                    db,
                    data["personnel_code"],
                )
            )

        WorkReportPersonnelService._ensure_sequence(
            db,
            data["work_report_plan_item_id"],
            data["sequence_no"],
        )

        personnel = WorkReportPersonnel(
            **data,
            mark_flag=False,
        )

        db.add(personnel)

        return WorkReportPersonnelService._commit(
            db,
            personnel,
        )

    # ============================================================
    # Get by ID
    # ============================================================

    @staticmethod
    def get_work_report_personnel_by_id(
        db: Session,
        work_report_personnel_id: int,
        include_deleted: bool = False,
    ) -> WorkReportPersonnel:

        return WorkReportPersonnelService._personnel(
            db,
            work_report_personnel_id,
            include_deleted=include_deleted,
        )

    # ============================================================
    # Get list
    # ============================================================

    @staticmethod
    def get_work_report_personnel(
        db: Session,
        skip: int = DBConstants.DEFAULT_PAGE_SKIP,
        limit: int = DBConstants.DEFAULT_PAGE_LIMIT,
        work_report_plan_item_id: int | None = None,
        is_active: bool | None = None,
        include_deleted: bool = False,
    ) -> list[WorkReportPersonnel]:

        stmt = (
            select(WorkReportPersonnel)
            .join(WorkReportPlanItem)
            .join(
                WorkReport,
                WorkReport.work_report_id
                == WorkReportPlanItem.work_report_id,
            )
            .where(
                WorkReport.report_type == "planned",
                WorkReport.mark_flag.is_(False),
                WorkReportPlanItem.section_no == 2,
                WorkReportPlanItem.mark_flag.is_(False),
            )
        )

        if not include_deleted:
            stmt = stmt.where(
                WorkReportPersonnel.mark_flag.is_(False),
            )

        if work_report_plan_item_id is not None:
            stmt = stmt.where(
                WorkReportPersonnel.work_report_plan_item_id
                == work_report_plan_item_id,
            )

        if is_active is not None:
            stmt = stmt.where(
                WorkReportPersonnel.is_active.is_(is_active),
            )

        stmt = (
            stmt.order_by(
                WorkReportPersonnel.work_report_plan_item_id,
                WorkReportPersonnel.sequence_no,
                WorkReportPersonnel.work_report_personnel_id,
            )
            .offset(skip)
            .limit(limit)
        )

        return list(db.scalars(stmt).all())

    # ============================================================
    # Update
    # ============================================================

    @staticmethod
    def update_work_report_personnel(
        db: Session,
        work_report_personnel_id: int,
        payload: WorkReportPersonnelUpdate,
    ) -> WorkReportPersonnel:

        personnel = WorkReportPersonnelService._personnel(
            db,
            work_report_personnel_id,
            for_update=True,
        )

        changes = payload.model_dump(
            exclude_unset=True,
        )

        updated_by = changes.pop("updated_by")

        WorkReportPersonnelService._employee(
            db,
            updated_by,
        )

        next_sequence = changes.get(
            "sequence_no",
            personnel.sequence_no,
        )

        WorkReportPersonnelService._ensure_sequence(
            db,
            personnel.work_report_plan_item_id,
            next_sequence,
            exclude_id=work_report_personnel_id,
        )

        # Refresh authoritative guard details only when personnel_code changes.
        # Otherwise preserve the historical snapshot recorded in this report.
        if (
            "personnel_code" in changes
            and changes["personnel_code"] != personnel.personnel_code
        ):
            if changes["personnel_code"] is None:
                if not changes.get("full_name"):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "full_name is required when "
                            "removing personnel_code"
                        ),
                    )
            else:
                changes.update(
                    WorkReportPersonnelService.lookup_personnel(
                        db,
                        changes["personnel_code"],
                    )
                )

        elif personnel.personnel_code is not None:
            for field in (
                "name_prefix",
                "full_name",
                "position_name",
            ):
                if (
                    field in changes
                    and changes[field]
                    != getattr(personnel, field)
                ):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"{field} is read-only "
                            "for linked personnel"
                        ),
                    )

        for field, value in changes.items():
            setattr(personnel, field, value)

        personnel.updated_by = updated_by

        return WorkReportPersonnelService._commit(
            db,
            personnel,
        )

    # ============================================================
    # Activate / Deactivate
    # ============================================================

    @staticmethod
    def _set_active(
        db: Session,
        personnel_id: int,
        updated_by: str,
        active: bool,
    ) -> WorkReportPersonnel:

        personnel = WorkReportPersonnelService._personnel(
            db,
            personnel_id,
            for_update=True,
        )

        WorkReportPersonnelService._employee(
            db,
            updated_by,
        )

        personnel.is_active = active
        personnel.updated_by = updated_by

        return WorkReportPersonnelService._commit(
            db,
            personnel,
        )

    @staticmethod
    def activate_work_report_personnel(
        db: Session,
        work_report_personnel_id: int,
        updated_by: str,
    ) -> WorkReportPersonnel:

        return WorkReportPersonnelService._set_active(
            db,
            work_report_personnel_id,
            updated_by,
            True,
        )

    @staticmethod
    def deactivate_work_report_personnel(
        db: Session,
        work_report_personnel_id: int,
        updated_by: str,
    ) -> WorkReportPersonnel:

        return WorkReportPersonnelService._set_active(
            db,
            work_report_personnel_id,
            updated_by,
            False,
        )

    # ============================================================
    # Soft delete
    # ============================================================

    @staticmethod
    def delete_work_report_personnel(
        db: Session,
        work_report_personnel_id: int,
        updated_by: str,
    ) -> WorkReportPersonnel:

        personnel = WorkReportPersonnelService._personnel(
            db,
            work_report_personnel_id,
            for_update=True,
        )

        WorkReportPersonnelService._employee(
            db,
            updated_by,
        )

        personnel.is_active = False
        personnel.mark_flag = True
        personnel.updated_by = updated_by

        # Preserve historical image records and physical files.
        return WorkReportPersonnelService._commit(
            db,
            personnel,
        )

    # ============================================================
    # Get personnel images
    # ============================================================

    @staticmethod
    def _images(
        db: Session,
        personnel: WorkReportPersonnel,
    ) -> list[TimeRecordImage]:

        stmt = (
            select(TimeRecordImage)
            .where(
                TimeRecordImage.work_report_personnel_id
                == personnel.work_report_personnel_id,
                TimeRecordImage.image_type
                == WorkReportPersonnelService.IMAGE_TYPE,
                TimeRecordImage.image_scope_id
                == personnel.work_report_personnel_id,
            )
            .order_by(
                TimeRecordImage.sequence_no,
                TimeRecordImage.time_record_image_id,
            )
        )

        return list(db.scalars(stmt).all())

    @staticmethod
    def get_work_report_personnel_images(
        db: Session,
        work_report_personnel_id: int,
    ) -> list[TimeRecordImage]:

        personnel = WorkReportPersonnelService._personnel(
            db,
            work_report_personnel_id,
        )

        return WorkReportPersonnelService._images(
            db,
            personnel,
        )

    # ============================================================
    # Save planned personnel image file
    # ============================================================

    @staticmethod
    def _save_plan_image(
        *,
        image_base64: str,
        work_date,
        time_record: TimeRecord,
        personnel_id: int,
        sequence_no: int,
    ) -> str:
        """
        Store planned report images under a separate directory.

        The unique filename prevents overwriting existing
        images before a database transaction commits.
        """

        photo_bytes, extension = (
            ImageStorageService._decode_base64_image(
                image_base64
            )
        )

        employee_code = time_record.employee_code

        if not re.fullmatch(
            r"[A-Za-z0-9_-]+",
            employee_code,
        ):
            raise ImageStorageError(
                "Invalid employee code for image path"
            )

        relative = (
            Path("time_record")
            / f"{work_date.year:04d}"
            / f"{work_date.month:02d}"
            / employee_code
            / str(time_record.time_record_id)
            / "work_report_plan"
            / str(personnel_id)
            / f"{sequence_no:03d}_{uuid4().hex}{extension}"
        )

        target = ImageStorageService.UPLOAD_ROOT / relative

        temp = target.with_name(
            f"{target.name}.{uuid4().hex}.tmp"
        )

        try:
            target.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            temp.write_bytes(photo_bytes)
            temp.replace(target)

        except OSError as exc:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

            raise ImageStorageError(
                "Unable to save planned report image"
            ) from exc

        return (
            f"{ImageStorageService.PUBLIC_UPLOAD_PREFIX}/"
            f"{relative.as_posix()}"
        )

    # ============================================================
    # Cleanup image files
    # ============================================================

    @staticmethod
    def _delete_image_files(
        paths: set[str],
    ) -> None:

        if not paths:
            return

        try:
            ImageStorageService.delete_images(
                list(paths)
            )
        except ImageStorageError:
            # Best-effort cleanup.
            pass

    # ============================================================
    # Save / replace / retain personnel images
    # ============================================================

    @staticmethod
    def save_work_report_personnel_images(
        db: Session,
        work_report_personnel_id: int,
        image_base64_values: list[str],
        updated_by: str,
        image_ids: list[int | None] | None = None,
        deleted_image_ids: list[int] | None = None,
    ) -> list[TimeRecordImage]:
        """
        Save images only for planned report personnel.

        Legacy mode:
          - image_ids omitted
          - Non-empty image list replaces existing images
          - Empty image list preserves existing images

        Differential mode:
          - image_ids contains existing IDs or None
          - Existing IDs preserve images and their DB rows
          - None creates a new image
          - Omitted existing images are removed
          - Empty image_ids explicitly removes all images

        Old image files are removed only after successful commit.
        """

        if (
            len(image_base64_values)
            > MAX_WORK_REPORT_PERSONNEL_IMAGES
        ):
            raise HTTPException(
                status_code=422,
                detail="Too many personnel images",
            )

        if (
            image_ids is not None
            and len(image_ids) != len(image_base64_values)
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "image_ids length must match "
                    "image_base64_values"
                ),
            )

        if image_ids is None and deleted_image_ids:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Use image_ids for explicit image deletion"
                ),
            )

        # Editing without a new photo must preserve old photos.
        if image_ids is None and not image_base64_values:
            personnel = WorkReportPersonnelService._personnel(
                db,
                work_report_personnel_id,
            )
            return WorkReportPersonnelService._images(
                db,
                personnel,
            )

        personnel = WorkReportPersonnelService._personnel(
            db,
            work_report_personnel_id,
            for_update=True,
        )

        if not personnel.is_active:
            WorkReportPersonnelService._conflict(
                "Cannot change inactive personnel images"
            )

        WorkReportPersonnelService._employee(
            db,
            updated_by,
        )

        site = WorkReportPersonnelService._site(
            db,
            personnel.work_report_plan_item_id,
        )

        report = db.scalar(
            select(WorkReport).where(
                WorkReport.work_report_id
                == site.work_report_id,
            )
        )

        time_record = db.scalar(
            select(TimeRecord).where(
                TimeRecord.time_record_id
                == report.time_record_id,
            )
        )

        if time_record is None:
            WorkReportPersonnelService._not_found(
                "Time record not found"
            )

        old_images = WorkReportPersonnelService._images(
            db,
            personnel,
        )

        old_by_id = {
            image.time_record_image_id: image
            for image in old_images
        }

        if image_ids is None:
            final_ids = [None] * len(
                image_base64_values
            )
        else:
            final_ids = image_ids

        retained_ids = [
            image_id
            for image_id in final_ids
            if image_id is not None
        ]

        if len(retained_ids) != len(set(retained_ids)):
            raise HTTPException(
                status_code=422,
                detail="Duplicate retained image IDs",
            )

        kept = set(retained_ids)
        removed = set(old_by_id) - kept
        explicitly_deleted = set(
            deleted_image_ids or []
        )

        if (
            not kept.issubset(old_by_id)
            or not explicitly_deleted.issubset(old_by_id)
        ):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Image does not belong "
                    "to this personnel"
                ),
            )

        if kept & explicitly_deleted:
            raise HTTPException(
                status_code=422,
                detail=(
                    "The same image cannot "
                    "be kept and deleted"
                ),
            )

        new_paths: set[str] = set()
        old_paths = {
            old_by_id[image_id].image_path
            for image_id in removed
        }

        try:
            # Remove obsolete DB rows first.
            for image_id in removed:
                db.delete(old_by_id[image_id])

            db.flush()

            # Temporary sequences prevent UNIQUE conflicts
            # when existing images are reordered.
            for position, image_id in enumerate(
                retained_ids,
                start=1,
            ):
                old_by_id[image_id].sequence_no = (
                    20000 + position
                )

            db.flush()

            for sequence_no, (
                image_id,
                image_base64,
            ) in enumerate(
                zip(
                    final_ids,
                    image_base64_values,
                ),
                start=1,
            ):
                if image_id is not None:
                    old_by_id[image_id].sequence_no = (
                        sequence_no
                    )
                    continue

                if (
                    not image_base64
                    or not image_base64.strip()
                ):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "New image must contain "
                            "Base64 data"
                        ),
                    )

                image_path = (
                    WorkReportPersonnelService._save_plan_image(
                        image_base64=image_base64,
                        work_date=time_record.work_date,
                        time_record=time_record,
                        personnel_id=work_report_personnel_id,
                        sequence_no=sequence_no,
                    )
                )

                new_paths.add(image_path)

                db.add(
                    TimeRecordImage(
                        time_record_id=(
                            time_record.time_record_id
                        ),
                        work_report_item_id=None,
                        work_report_personnel_id=(
                            work_report_personnel_id
                        ),
                        assignment_call_id=None,
                        image_type=(
                            WorkReportPersonnelService.IMAGE_TYPE
                        ),
                        image_scope_id=(
                            work_report_personnel_id
                        ),
                        sequence_no=sequence_no,
                        image_path=image_path,
                        created_by=updated_by,
                    )
                )

            personnel.updated_by = updated_by
            db.commit()

        except (
            HTTPException,
            ImageStorageError,
            IntegrityError,
        ) as exc:
            db.rollback()

            WorkReportPersonnelService._delete_image_files(
                new_paths
            )

            if isinstance(exc, ImageStorageError):
                raise HTTPException(
                    status_code=400,
                    detail=str(exc),
                ) from exc

            if isinstance(exc, IntegrityError):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Duplicate image sequence "
                        "or invalid image reference"
                    ),
                ) from exc

            raise

        except Exception:
            db.rollback()

            WorkReportPersonnelService._delete_image_files(
                new_paths
            )
            raise

        # Delete old physical files after DB commit.
        WorkReportPersonnelService._delete_image_files(
            old_paths
        )

        return WorkReportPersonnelService._images(
            db,
            personnel,
        )
