
# app/services/image_storage.py

from __future__ import annotations

import base64
import binascii
import re
from datetime import date
from pathlib import Path
from typing import Final
from uuid import uuid4

from app.core.config import settings
from app.core.constants import DBConstants


class ImageStorageError(Exception):
    """
    Error สำหรับงานจัดเก็บรูปภาพ
    ให้ Service ที่เรียกใช้งานเป็นผู้แปลงเป็น HTTPException
    ตาม business context ของตัวเอง
    """
    pass


class ImageStorageService:
    """
    จัดการไฟล์รูปภาพของระบบ GUTS ESS
    ประเภทภาพ Time Record:
    - checkin
    - checkout
    - work_report
    - work_report_plan (via save_work_report_plan_image)
    - signature
    รูปบันทึกการโทร:
    - checkpoint_call
    โครงสร้างไฟล์ Time Record:
    uploads/
    └── time_record/
        └── YYYY/
            └── MM/
                └── employee_code/
                    └── time_record_id/
                        ├── checkin/
                        │   ├── 001.jpg
                        │   └── 002.jpg
                        ├── checkout/
                        │   ├── 001.jpg
                        │   └── 002.jpg
                        ├── work_report/
                        │   ├── work_report_item_id/
                        │   │   ├── 001.jpg
                        │   │   └── 002.jpg
                        │   └── ...
                        ├── work_report_plan/
                        │   └── work_report_personnel_id/
                        │       ├── uuid.jpg
                        │       └── uuid.png
                        └── signature/
                            └── 001.png
    โครงสร้างไฟล์ Record Call:
    uploads/
    └── record_call/
        └── YYYY/
            └── MM/
                └── employee_code/
                    └── assignment_call_id/
                        ├── 001.jpg
                        ├── 002.jpg
                        └── 003.jpg
    """

    # ============================================================
    # Paths

    # ============================================================
    # ตัวอย่าง:
    #
    # D:\Projects\guts-ess\\\\
    # ├── backend\\\\
    # ├── frontend\\\\
    # └── uploads\\\\
    #
    # image_storage.py อยู่ที่:
    # backend/app/services/image_storage.py
    PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[3]
    UPLOAD_ROOT: Final[Path] = Path(
        settings.UPLOAD_ROOT.strip()
        or str(PROJECT_ROOT / "uploads")
    ).resolve()
    PUBLIC_UPLOAD_PREFIX: Final[str] = "/uploads"

    # ============================================================
    # Allowed image types

    # ============================================================
    # ใช้เฉพาะ save_time_record_image()
    #
    # checkpoint_call ไม่ใส่ในชุดนี้
    # เพราะไม่ได้บันทึกผ่าน save_time_record_image()
    ALLOWED_IMAGE_TYPES: Final[frozenset[str]] = frozenset(
        {
            "checkin",
            "checkout",
            "work_report",
            "signature",
        }
    )

    # ============================================================
    # Supported image formats

    # ============================================================
    MIME_TO_EXTENSION: Final[dict[str, str]] = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }
    DATA_URI_PATTERN: Final[re.Pattern[str]] = re.compile(
        r"^data:(image/(?:jpeg|jpg|png|webp));base64$",
        re.IGNORECASE,
    )

    # ============================================================
    # Validation

    # ============================================================

    @staticmethod
    def _validate_employee_code(employee_code: str) -> str:
        cleaned_value = employee_code.strip()
        if not cleaned_value:
            raise ImageStorageError("employee_code is required")
        # ป้องกัน path traversal เช่น ../../
        if not re.fullmatch(r"[A-Za-z0-9_-]+", cleaned_value):
            raise ImageStorageError(
                "employee_code contains invalid characters"
            )
        return cleaned_value

    @classmethod
    def _validate_image_type(cls, image_type: str) -> str:
        cleaned_value = image_type.strip().lower()
        if cleaned_value not in cls.ALLOWED_IMAGE_TYPES:
            raise ImageStorageError(
                f"Unsupported image_type: {cleaned_value}"
            )
        return cleaned_value

    @staticmethod
    def _validate_time_record_id(time_record_id: int) -> int:
        if time_record_id <= 0:
            raise ImageStorageError(
                "time_record_id must be greater than 0"
            )
        return time_record_id

    @staticmethod
    def _validate_assignment_call_id(
        assignment_call_id: int,
    ) -> int:
        if assignment_call_id <= 0:
            raise ImageStorageError(
                "assignment_call_id must be greater than 0"
            )
        return assignment_call_id

    @staticmethod
    def _validate_sequence_no(sequence_no: int) -> int:
        if sequence_no <= 0:
            raise ImageStorageError(
                "sequence_no must be greater than 0"
            )
        return sequence_no

    @staticmethod
    def _validate_work_report_item_id(
        work_report_item_id: int | None,
    ) -> int | None:
        if work_report_item_id is None:
            return None
        if work_report_item_id <= 0:
            raise ImageStorageError(
                "work_report_item_id must be greater than 0"
            )
        return work_report_item_id

    # ============================================================
    # Base64

    # ============================================================

    @classmethod
    def _decode_base64_image(
        cls,
        image_base64: str,
    ) -> tuple[bytes, str]:
        """
        รองรับทั้ง:
        data:image/jpeg;base64,/9j/4AAQ...
        และ
        /9j/4AAQ...
        คืนค่า:
        (
            image_bytes,
            extension,
        )
        """
        cleaned_value = image_base64.strip()
        if not cleaned_value:
            raise ImageStorageError("Image data is empty")
        declared_mime_type: str | None = None
        encoded_value = cleaned_value
        # --------------------------------------------------------
        # Data URI
        # --------------------------------------------------------
        if cleaned_value.lower().startswith("data:"):
            try:
                header, encoded_value = cleaned_value.split(",", 1)
            except ValueError as exc:
                raise ImageStorageError(
                    "Invalid image data URI"
                ) from exc
            match = cls.DATA_URI_PATTERN.fullmatch(
                header.strip()
            )
            if match is None:
                raise ImageStorageError(
                    "Unsupported image data URI"
                )
            declared_mime_type = match.group(1).lower()
            if declared_mime_type == "image/jpg":
                declared_mime_type = "image/jpeg"
        # --------------------------------------------------------
        # ลบ whitespace ที่อาจติดมากับ Base64
        # --------------------------------------------------------
        encoded_value = "".join(encoded_value.split())
        if not encoded_value:
            raise ImageStorageError(
                "Image Base64 data is empty"
            )
        # --------------------------------------------------------
        # Decode
        # --------------------------------------------------------
        try:
            image_bytes = base64.b64decode(
                encoded_value,
                validate=True,
            )
        except (ValueError, binascii.Error) as exc:
            raise ImageStorageError(
                "Invalid Base64 image data"
            ) from exc
        if not image_bytes:
            raise ImageStorageError(
                "Decoded image is empty"
            )
        # --------------------------------------------------------
        # ตรวจชนิดไฟล์จาก Binary จริง
        # --------------------------------------------------------
        detected_mime_type = cls._detect_mime_type(
            image_bytes
        )
        if detected_mime_type is None:
            raise ImageStorageError(
                "Unsupported or invalid image file"
            )
        # ถ้ามี MIME จาก data URI ต้องตรงกับ binary จริง
        if (
            declared_mime_type is not None
            and declared_mime_type != detected_mime_type
        ):
            raise ImageStorageError(
                "Image MIME type does not match image data"
            )
        extension = cls.MIME_TO_EXTENSION[
            detected_mime_type
        ]
        return image_bytes, extension

    @staticmethod
    def _detect_mime_type(
        image_bytes: bytes,
    ) -> str | None:
        """
        ตรวจชนิดภาพจาก file signature
        """
        # JPEG
        if image_bytes.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        # PNG
        if image_bytes.startswith(
            b"\x89PNG\r\n\x1a\n"
        ):
            return "image/png"
        # WEBP
        if (
            len(image_bytes) >= 12
            and image_bytes[0:4] == b"RIFF"
            and image_bytes[8:12] == b"WEBP"
        ):
            return "image/webp"
        return None

    # ============================================================
    # Path - Time Record

    # ============================================================

    @classmethod
    def _build_relative_directory(
        cls,
        work_date: date,
        employee_code: str,
        time_record_id: int,
        image_type: str,
        work_report_item_id: int | None = None,
    ) -> Path:
        relative_directory = (
            Path("time_record")
            / f"{work_date.year:04d}"
            / f"{work_date.month:02d}"
            / employee_code
            / str(time_record_id)
            / image_type
        )
        # รูปของข้อ 2.x ต้องแยกตาม work_report_item_id
        # เพื่อไม่ให้ sequence_no เช่น 001.jpg
        # ของแต่ละข้อเขียนทับกัน
        if (
            image_type == "work_report"
            and work_report_item_id is not None
        ):
            relative_directory = (
                relative_directory
                / str(work_report_item_id)
            )
        return relative_directory

    # ============================================================
    # Path - Record Call

    # ============================================================

    @classmethod
    def _build_record_call_relative_directory(
        cls,
        *,
        work_date: date,
        employee_code: str,
        assignment_call_id: int,
    ) -> Path:
        """
        ตัวอย่าง:
        record_call/
        2026/
        09/
        632070/
        125/
        """
        return (
            Path("record_call")
            / f"{work_date.year:04d}"
            / f"{work_date.month:02d}"
            / employee_code
            / str(assignment_call_id)
        )

    @classmethod
    def _build_public_path(
        cls,
        relative_file_path: Path,
    ) -> str:
        """
        Time Record:
        Windows:
        time_record/2026/08/632070/1001/checkin/001.jpg
        DB:
        /uploads/time_record/2026/08/632070/1001/checkin/001.jpg
        Record Call:
        Windows:
        record_call/2026/09/632070/125/001.jpg
        DB:
        /uploads/record_call/2026/09/632070/125/001.jpg
        """
        return (
            f"{cls.PUBLIC_UPLOAD_PREFIX}/"
            f"{relative_file_path.as_posix()}"
        )

    # ============================================================
    # Save - Time Record

    # ============================================================

    @classmethod
    def save_time_record_image(
        cls,
        *,
        image_base64: str,
        work_date: date,
        employee_code: str,
        time_record_id: int,
        image_type: str,
        sequence_no: int,
        work_report_item_id: int | None = None,
    ) -> str:
        """
        บันทึกรูป TimeRecord
        ตัวอย่าง:
        save_time_record_image(
            image_base64=payload.images_checkin_1,
            work_date=date(2026, 8, 19),
            employee_code="632070",
            time_record_id=1001,
            image_type="checkin",
            sequence_no=1,
        )
        คืนค่า checkin / checkout / signature:
        /uploads/time_record/2026/08/632070/1001/checkin/001.jpg
        สำหรับ image_type="work_report"
        และมี work_report_item_id:
        /uploads/time_record/2026/08/632070/1001/work_report/15/001.jpg
        """
        employee_code = cls._validate_employee_code(
            employee_code
        )
        image_type = cls._validate_image_type(
            image_type
        )
        time_record_id = cls._validate_time_record_id(
            time_record_id
        )
        sequence_no = cls._validate_sequence_no(
            sequence_no
        )
        work_report_item_id = (
            cls._validate_work_report_item_id(
                work_report_item_id
            )
        )
        if (
            work_report_item_id is not None
            and image_type != "work_report"
        ):
            raise ImageStorageError(
                "work_report_item_id is only supported "
                "for work_report images"
            )
        image_bytes, extension = (
            cls._decode_base64_image(
                image_base64
            )
        )
        relative_directory = (
            cls._build_relative_directory(
                work_date=work_date,
                employee_code=employee_code,
                time_record_id=time_record_id,
                image_type=image_type,
                work_report_item_id=work_report_item_id,
            )
        )
        absolute_directory = (
            cls.UPLOAD_ROOT / relative_directory
        )
        try:
            absolute_directory.mkdir(
                parents=True,
                exist_ok=True,
            )
        except OSError as exc:
            raise ImageStorageError(
                "Unable to create image directory"
            ) from exc
        filename = f"{sequence_no:03d}{extension}"
        relative_file_path = (
            relative_directory / filename
        )
        absolute_file_path = (
            cls.UPLOAD_ROOT / relative_file_path
        )
        # --------------------------------------------------------
        # Atomic-ish write
        #
        # เขียน .tmp ก่อน แล้วค่อย replace เป็นไฟล์จริง
        # ลดโอกาสได้ไฟล์ไม่สมบูรณ์
        # หากเขียนไฟล์ล้มเหลวกลางทาง
        # --------------------------------------------------------
        temporary_file_path = (
            absolute_file_path.with_name(
                f"{absolute_file_path.name}.tmp"
            )
        )
        try:
            temporary_file_path.write_bytes(
                image_bytes
            )
            temporary_file_path.replace(
                absolute_file_path
            )
        except OSError as exc:
            try:
                if temporary_file_path.exists():
                    temporary_file_path.unlink()
            except OSError:
                pass
            raise ImageStorageError(
                "Unable to save image file"
            ) from exc
        return cls._build_public_path(
            relative_file_path
        )

    # ============================================================
    # Save - Planned Work Report Personnel

    # ============================================================

    @classmethod
    def save_work_report_plan_image(
        cls,
        *,
        image_base64: str,
        work_date: date,
        employee_code: str,
        time_record_id: int,
        work_report_personnel_id: int,
    ) -> str:
        """
        บันทึกรูปกำลังพลของรายงานตามแผน โดยไม่กระทบ
        save_time_record_image() ที่ใช้สำหรับรูปประเภทเดิม

        เก็บภายใต้:
        /uploads/time_record/YYYY/MM/employee_code/time_record_id/
        work_report_plan/work_report_personnel_id/<uuid>.<extension>

        ชื่อไฟล์ UUID ไม่ผูกกับ sequence_no เพราะการเรียงลำดับ
        จัดการใน time_record_image และต้องไม่เขียนทับรูปเก่า

        คืนค่า image_path สำหรับบันทึกในฐานข้อมูล
        ไม่จัดการ transaction, record หรือการจำกัดจำนวนรูป
        """
        employee_code = cls._validate_employee_code(employee_code)
        time_record_id = cls._validate_time_record_id(time_record_id)

        if work_report_personnel_id <= 0:
            raise ImageStorageError(
                "work_report_personnel_id must be greater than 0"
            )

        image_bytes, extension = cls._decode_base64_image(image_base64)

        relative_directory = (
            cls._build_relative_directory(
                work_date=work_date,
                employee_code=employee_code,
                time_record_id=time_record_id,
                image_type="work_report_plan",
            )
            / str(work_report_personnel_id)
        )
        absolute_directory = cls.UPLOAD_ROOT / relative_directory

        try:
            absolute_directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ImageStorageError(
                "Unable to create image directory"
            ) from exc

        # Exclusive create ('xb') ป้องกันการเขียนทับไฟล์เดิม
        # รวมถึงกรณีเกิด UUID ซ้ำโดยไม่คาดคิด
        try:
            for _ in range(3):
                filename = f"{uuid4().hex}{extension}"
                relative_file_path = relative_directory / filename
                absolute_file_path = cls.UPLOAD_ROOT / relative_file_path

                try:
                    with absolute_file_path.open("xb") as image_file:
                        image_file.write(image_bytes)
                    return cls._build_public_path(relative_file_path)
                except FileExistsError:
                    continue
                except OSError:
                    # ล้างไฟล์ที่อาจถูกสร้างแต่เขียนไม่ครบ
                    try:
                        absolute_file_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
        except OSError as exc:
            raise ImageStorageError(
                "Unable to save image file"
            ) from exc

        raise ImageStorageError(
            "Unable to allocate unique image filename"
        )

    # ============================================================
    # Save - Record Call

    # ============================================================

    @classmethod
    def save_checkpoint_call_image(
        cls,
        *,
        image_bytes: bytes,
        work_date: date,
        employee_code: str,
        assignment_call_id: int,
        sequence_no: int,
    ) -> str:
        """
        บันทึกรูปจากหน้าบันทึกรายละเอียดการโทร
        รูปจากบันทึกการโทร:
        - ไม่ใช้ time_record_id
        - ใช้ assignment_call_id
        - จำกัดจำนวนรูปตาม DBConstants.CHECKPOINT_CALL_MAX_IMAGES
        ตัวอย่าง:
        save_checkpoint_call_image(
            image_bytes=image_bytes,
            work_date=date(2026, 9, 30),
            employee_code="632070",
            assignment_call_id=125,
            sequence_no=1,
        )
        คืนค่า:
        /uploads/record_call/2026/09/632070/125/001.jpg
        """
        employee_code = cls._validate_employee_code(
            employee_code
        )
        assignment_call_id = (
            cls._validate_assignment_call_id(
                assignment_call_id
            )
        )
        sequence_no = cls._validate_sequence_no(
            sequence_no
        )
        # บันทึกการโทรจำกัดจำนวนรูปตาม DBConstants.CHECKPOINT_CALL_MAX_IMAGES
        if sequence_no > DBConstants.CHECKPOINT_CALL_MAX_IMAGES:
            raise ImageStorageError(
                f"record_call supports a maximum of "
                f"{DBConstants.CHECKPOINT_CALL_MAX_IMAGES} images"
            )
        if not image_bytes:
            raise ImageStorageError(
                "Image data is empty"
            )
        # --------------------------------------------------------
        # ตรวจชนิดไฟล์จาก Binary จริง
        # --------------------------------------------------------
        detected_mime_type = cls._detect_mime_type(
            image_bytes
        )
        if detected_mime_type is None:
            raise ImageStorageError(
                "Unsupported or invalid image file"
            )
        extension = cls.MIME_TO_EXTENSION[
            detected_mime_type
        ]
        # --------------------------------------------------------
        # Path
        # --------------------------------------------------------
        relative_directory = (
            cls._build_record_call_relative_directory(
                work_date=work_date,
                employee_code=employee_code,
                assignment_call_id=assignment_call_id,
            )
        )
        absolute_directory = (
            cls.UPLOAD_ROOT / relative_directory
        )
        try:
            absolute_directory.mkdir(
                parents=True,
                exist_ok=True,
            )
        except OSError as exc:
            raise ImageStorageError(
                "Unable to create image directory"
            ) from exc
        filename = f"{sequence_no:03d}{extension}"
        relative_file_path = (
            relative_directory / filename
        )
        absolute_file_path = (
            cls.UPLOAD_ROOT / relative_file_path
        )
        # --------------------------------------------------------
        # Atomic-ish write
        #
        # เขียน .tmp ก่อน แล้วค่อย replace เป็นไฟล์จริง
        # --------------------------------------------------------
        temporary_file_path = (
            absolute_file_path.with_name(
                f"{absolute_file_path.name}.tmp"
            )
        )
        try:
            temporary_file_path.write_bytes(
                image_bytes
            )
            temporary_file_path.replace(
                absolute_file_path
            )
        except OSError as exc:
            try:
                if temporary_file_path.exists():
                    temporary_file_path.unlink()
            except OSError:
                pass
            raise ImageStorageError(
                "Unable to save image file"
            ) from exc
        return cls._build_public_path(
            relative_file_path
        )

    # ============================================================
    # Resolve DB path → physical path

    # ============================================================

    @classmethod
    def resolve_image_path(
        cls,
        image_path: str,
    ) -> Path:
        """
        ตัวอย่าง Time Record:
        /uploads/time_record/2026/08/632070/1001/checkin/001.jpg
        ตัวอย่าง Record Call:
        /uploads/record_call/2026/09/632070/125/001.jpg
        เป็น physical path ภายใต้:
        D:/Projects/guts-ess/uploads/...
        """
        cleaned_value = image_path.strip()
        expected_prefix = (
            f"{cls.PUBLIC_UPLOAD_PREFIX}/"
        )
        if not cleaned_value.startswith(
            expected_prefix
        ):
            raise ImageStorageError(
                "Invalid upload image path"
            )
        relative_value = cleaned_value[
            len(expected_prefix):
        ]
        relative_path = Path(relative_value)
        upload_root = cls.UPLOAD_ROOT.resolve()
        absolute_path = (
            upload_root / relative_path
        ).resolve()
        # ป้องกัน ../ หลุดออกจาก uploads
        if (
            absolute_path != upload_root
            and upload_root not in absolute_path.parents
        ):
            raise ImageStorageError(
                "Invalid upload image path"
            )
        return absolute_path

    # ============================================================
    # Delete

    # ============================================================

    @classmethod
    def delete_image(
        cls,
        image_path: str,
    ) -> None:
        """
        ใช้สำหรับ rollback / cleanup รูปที่บันทึกแล้ว
        """
        absolute_path = cls.resolve_image_path(
            image_path
        )
        try:
            if absolute_path.is_file():
                absolute_path.unlink()
        except OSError as exc:
            raise ImageStorageError(
                "Unable to delete image file"
            ) from exc

    @classmethod
    def delete_images(
        cls,
        image_paths: list[str],
    ) -> None:
        """
        ลบหลายรูป
        ใช้กรณี DB transaction ล้มเหลว
        หลังจากบันทึกไฟล์แล้ว
        """
        errors: list[Exception] = []
        for image_path in image_paths:
            try:
                cls.delete_image(
                    image_path
                )
            except ImageStorageError as exc:
                errors.append(exc)
        if errors:
            raise ImageStorageError(
                "Unable to delete one or more image files"
            )
