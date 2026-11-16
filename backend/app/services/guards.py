
# backend/app/services/guards.py
from __future__ import annotations

import re

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.guards import Guards


# ============================================================
# Guards - Existing External Table (Read-only)
#
# ตาราง guards เป็นตารางเดิมที่ระบบนี้ไม่ได้สร้างเอง
# Service นี้อ่านเฉพาะ guards_id, fullname และ position
# ไม่สร้าง แก้ไข หรือลบข้อมูลในตาราง guards
# ไม่เกี่ยวข้องกับ employees.py ของระบบสายตรวจ
# ============================================================


class GuardsService:
    @staticmethod
    def _split_name_prefix(fullname: str) -> tuple[str | None, str]:
        """
        แยกคำนำหน้าที่รู้จักจาก guards.fullname เท่านั้น
        หากรูปแบบไม่ชัดเจน ให้คงชื่อเต็มไว้และไม่เดาคำนำหน้า
        """
        clean_name = fullname.strip()
        match = re.match(r"^(นางสาว|นาย|นาง)\s*(.+)$", clean_name)

        if match:
            name_without_prefix = match.group(2).strip()
            if len(name_without_prefix.split()) >= 2:
                return match.group(1), name_without_prefix

        return None, clean_name

    # ============================================================
    # Get - Guard by ID (Planned Work Report)
    #
    # ใช้กับ GET /api/guards/{guards_id}
    # คืนเฉพาะฟิลด์ที่ GuardLookupResponse รองรับ
    # ============================================================

    @staticmethod
    def get_guard_by_id(
        db: Session,
        guards_id: str,
    ) -> dict[str, str | None]:
        code = guards_id.strip()

        if not code or len(code) > 10:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="รหัสพนักงานไม่ถูกต้อง",
            )

        # เลือกเฉพาะ 3 คอลัมน์ ไม่โหลดข้อมูลส่วนบุคคลอื่น
        stmt = (
            select(
                Guards.guards_id,
                Guards.fullname,
                Guards.position,
            )
            .where(Guards.guards_id == code)
            .limit(2)
        )
        rows = db.execute(stmt).mappings().all()

        if not rows:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="ไม่พบข้อมูลพนักงาน",
            )

        if len(rows) > 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="พบรหัสพนักงานซ้ำในตาราง guards",
            )

        guard = rows[0]
        raw_full_name = str(guard["fullname"] or "").strip()

        if not raw_full_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="ข้อมูลชื่อ-นามสกุลในตาราง guards ไม่สมบูรณ์",
            )

        name_prefix, full_name = GuardsService._split_name_prefix(
            raw_full_name
        )
        raw_position = guard["position"]

        return {
            "employee_code": str(guard["guards_id"]),
            "name_prefix": name_prefix,
            "full_name": full_name,
            "position_name": (
                str(raw_position).strip()
                if raw_position is not None
                else None
            ),
        }
