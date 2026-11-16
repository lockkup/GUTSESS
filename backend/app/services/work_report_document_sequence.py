from __future__ import annotations

from datetime import date
from typing import Literal, cast

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.error_messages import INVALID_REFERENCE_DETAIL
from app.models.work_report_document_sequence import (
    WorkReportDocumentSequence,
)


MAX_DOCUMENT_SEQUENCE = 99
MAX_DOCUMENT_NO_LENGTH = 50

ReportType = Literal["planned", "unplanned"]


class WorkReportDocumentSequenceService:
    @staticmethod
    def _validate_report_type(report_type: str) -> ReportType:
        if report_type not in ("planned", "unplanned"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="report_type must be planned or unplanned",
            )
        return cast(ReportType, report_type)

    @staticmethod
    def _validate_contract_code(contract_code: str) -> str:
        clean_contract_code = contract_code.strip()
        if not clean_contract_code or len(clean_contract_code) > 50:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            )
        return clean_contract_code

    @staticmethod
    def get_by_contract_and_date(
        db: Session,
        contract_code: str,
        document_date: date,
        report_type: ReportType = "unplanned",
    ) -> WorkReportDocumentSequence | None:
        clean_contract_code = (
            WorkReportDocumentSequenceService._validate_contract_code(
                contract_code
            )
        )
        valid_type = WorkReportDocumentSequenceService._validate_report_type(
            report_type
        )

        stmt = select(WorkReportDocumentSequence).where(
            WorkReportDocumentSequence.contract_code == clean_contract_code,
            WorkReportDocumentSequence.document_date == document_date,
            WorkReportDocumentSequence.report_type == valid_type,
        )
        return db.scalar(stmt)

    @staticmethod
    def reserve_next_sequence(
        db: Session,
        contract_code: str,
        document_date: date,
        report_type: ReportType = "unplanned",
    ) -> int:
        """
        จอง running ร่วมกันทั้ง planned และ unplanned สำหรับ
        contract_code + document_date เดียวกัน

        ใช้แถว report_type='unplanned' เป็นจุดล็อกกลาง
        และบันทึก last_sequence ในแถวของประเภทที่ออกเอกสารจริง

        ไม่ commit เอง: ผู้เรียกต้อง commit/rollback พร้อม work_report
        """
        clean_contract_code = (
            WorkReportDocumentSequenceService._validate_contract_code(
                contract_code
            )
        )
        valid_type = WorkReportDocumentSequenceService._validate_report_type(
            report_type
        )

        # Upsert เพื่อสร้างหรือล็อกแถวกลาง โดยไม่รีเซ็ตค่าเดิม
        insert_stmt = mysql_insert(WorkReportDocumentSequence).values(
            contract_code=clean_contract_code,
            document_date=document_date,
            report_type="unplanned",
            last_sequence=0,
        )
        lock_stmt = insert_stmt.on_duplicate_key_update(
            last_sequence=WorkReportDocumentSequence.last_sequence,
        )

        try:
            db.execute(lock_stmt)

            # Locking read ใน InnoDB อ่านค่าล่าสุดหลังได้ล็อกกลาง
            stmt = (
                select(WorkReportDocumentSequence)
                .where(
                    WorkReportDocumentSequence.contract_code
                    == clean_contract_code,
                    WorkReportDocumentSequence.document_date
                    == document_date,
                )
                .with_for_update()
            )
            rows = list(db.scalars(stmt).all())

            current_max = max(
                (row.last_sequence for row in rows),
                default=0,
            )
            next_sequence = current_max + 1

            if next_sequence > MAX_DOCUMENT_SEQUENCE:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Work report document number sequence "
                        "exceeded 99 for this contract and date"
                    ),
                )

            target = next(
                (row for row in rows if row.report_type == valid_type),
                None,
            )
            if target is None:
                db.add(
                    WorkReportDocumentSequence(
                        contract_code=clean_contract_code,
                        document_date=document_date,
                        report_type=valid_type,
                        last_sequence=next_sequence,
                    )
                )
            else:
                target.last_sequence = next_sequence

            db.flush()
            return int(next_sequence)

        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INVALID_REFERENCE_DETAIL,
            ) from exc

    @staticmethod
    def generate_document_no(
        db: Session,
        contract_code: str,
        document_date: date,
        report_type: ReportType = "unplanned",
    ) -> str:
        """
        คงรูปแบบเดิมทั้งสองประเภท:
        {contract_code}_{DDMMBBBB}_{running}
        ตัวอย่าง: ทดสอบ04_27102569_01
        """
        clean_contract_code = (
            WorkReportDocumentSequenceService._validate_contract_code(
                contract_code
            )
        )
        valid_type = WorkReportDocumentSequenceService._validate_report_type(
            report_type
        )

        buddhist_year = document_date.year + 543
        date_part = (
            f"{document_date.day:02d}"
            f"{document_date.month:02d}"
            f"{buddhist_year:04d}"
        )
        prefix = f"{clean_contract_code}_{date_part}"
        if len(f"{prefix}_{MAX_DOCUMENT_SEQUENCE:02d}") > MAX_DOCUMENT_NO_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Generated document number exceeds 50 characters",
            )

        next_sequence = WorkReportDocumentSequenceService.reserve_next_sequence(
            db=db,
            contract_code=clean_contract_code,
            document_date=document_date,
            report_type=valid_type,
        )
        return f"{prefix}_{next_sequence:02d}"
