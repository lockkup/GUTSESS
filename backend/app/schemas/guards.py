
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


# ============================================================
# Guards - Existing Database Table (Read-only)
#
# ตาราง guards เป็นตารางที่มีอยู่แล้ว
# Schema ใช้ตรวจสอบและส่งข้อมูลเท่านั้น
# ไม่สร้างหรือแก้ไขตารางฐานข้อมูล
# ============================================================

class GuardsResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    guards_id: str = Field(..., min_length=1, max_length=10)
    fullname: str = Field(..., min_length=1, max_length=40)
    position: str = Field(..., max_length=100)


# ============================================================
# Lookup - Planned Work Report
#
# ใช้สำหรับ GET /api/guards/{guards_id}
# ส่งข้อมูลเฉพาะที่จำเป็นให้หน้าเพิ่มกำลังพล
# ============================================================

class GuardLookupResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    employee_code: str = Field(..., min_length=1, max_length=10)
    name_prefix: str | None = Field(default=None, max_length=20)
    full_name: str = Field(..., min_length=1, max_length=40)
    position_name: str | None = Field(default=None, max_length=100)
