#backend/app/services/patrol_report_pdf_service.py
from __future__ import annotations

import base64
import binascii
import html
import io
import logging
import re
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

import pyvips
from pythainlp.tokenize import word_tokenize
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Image as PdfImage,
    Flowable,
    KeepTogether,
    PageBreak,
    CondPageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.constants import PatrolReportConstants
from app.schemas.patrol_report_export import (
    PatrolReportExportFilter,
    PatrolReportPlanMode,
)
from app.services.image_storage import ImageStorageService
from app.services.patrol_report_service import (
    _attach_assignment_call_images,
    _filter_planned_rows_by_rule_state,
    get_patrol_report_rows,
)


logger = logging.getLogger(__name__)


class PatrolReportPdfBuildError(Exception):
    """เกิดข้อผิดพลาดระหว่างสร้างไฟล์ PDF."""


class PatrolReportPdfCancelledError(Exception):
    """ผู้ใช้หรือผู้ดูแลระบบยกเลิก Job ระหว่างสร้าง PDF."""


class PatrolReportPdfNoDataError(Exception):
    """ไม่พบข้อมูลรายงานตามเงื่อนไขที่บันทึกไว้ใน Export Job."""


class PatrolReportPdfPlannedColumns(Flowable):
    """Lay out ONLY a saved planned report in two columns.

    The remaining frame height is supplied by ReportLab at build time.  This
    is essential on the first detail page, where the visit/photo table has
    already consumed part of the A4 page.  A report can then continue on the
    following page without imposing a fixed-height, unbreakable two-column
    band.  Outside-plan report flowables are deliberately untouched.
    """

    def __init__(
        self,
        blocks: list[Any],
        *,
        column_width: float,
        column_gap: float,
        continuation_title_space: float = 0.0,
    ) -> None:
        super().__init__()
        self.blocks = list(blocks)
        self.column_width = column_width
        self.column_gap = column_gap
        self.continuation_title_space = max(0.0, continuation_title_space)
        self._draw_table: Table | None = None

    def _table_for(self, left: list[Any], right: list[Any]) -> Table:
        table = Table(
            [[left, "", right]],
            colWidths=[self.column_width, self.column_gap, self.column_width],
            hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        return table

    def _split_site_at_staff_row(
        self, block: Any, remaining_height: float,
    ) -> tuple[Any, Any] | None:
        """Split a planned site only BETWEEN personnel rows, if space allows.

        Repeat the site title with '(ต่อ)' on the other column/page.  Do not
        split an individual photo, name, appearance, or note across columns.
        Outside-plan tables are never passed to this flowable.
        """
        if not getattr(block, "_planned_site_card", False):
            return None
        if remaining_height <= 0:
            return None

        fragments = block.split(self.column_width, remaining_height)
        if len(fragments) != 2:
            return None
        first, continuation = fragments
        if (
            not isinstance(first, Table)
            or not isinstance(continuation, Table)
            or len(first._cellvalues) < 2  # header + at least one person
            or len(continuation._cellvalues) < 2
        ):
            return None
        staff_count = block._planned_site_staff_count
        consumed_staff = len(first._cellvalues) - 1
        # Split only between staff.  Do not strand a note/site photo by itself
        # under a repeated site heading in the next column.
        if consumed_staff >= staff_count:
            return None
        if first.wrap(self.column_width, 100000)[1] > remaining_height:
            return None

        # Table.split(repeatRows=1) repeats the title.  Mark the second part
        # clearly, while keeping the original site name and its saved order.
        site_title = block._planned_site_title
        site_style = block._planned_site_style
        # ReportLab reuses the SAME header row list in both fragments.
        # Copy it before editing; otherwise the left/original header also
        # becomes '(ต่อ)' and may corrupt later layout measurements.
        continuation._cellvalues[0] = list(continuation._cellvalues[0])
        continuation._cellvalues[0][0] = Paragraph(
            html.escape(f"{site_title} (ต่อ)"), site_style,
        )
        continuation._planned_site_staff_count = staff_count - consumed_staff
        continuation._planned_site_card = (
            continuation._planned_site_staff_count > 1
        )
        continuation._planned_site_title = site_title
        continuation._planned_site_style = site_style
        return first, continuation

    def _plan(self, available_height: float) -> tuple[list[Any], list[Any], list[Any]]:
        """Fill left-to-bottom first, then right, using the actual frame height.

        A complete site stays together whenever it fits.  Only when a site
        has multiple staff and won't fit does it split at a personnel row.
        """
        limit = max(0.0, available_height - 0.5)
        pending = list(self.blocks)
        left: list[Any] = []
        right: list[Any] = []

        for column in (left, right):
            height_used = 0.0
            while pending:
                block = pending[0]
                block_height = block.wrap(self.column_width, 100000)[1]
                if height_used + block_height <= limit:
                    column.append(pending.pop(0))
                    height_used += block_height
                    continue

                # Avoid leaving a large hole when the next site contains
                # several personnel.  Preserve each person's image/text row.
                split_parts = self._split_site_at_staff_row(
                    block, limit - height_used,
                )
                if split_parts is not None:
                    first, continuation = split_parts
                    column.append(first)
                    pending[0] = continuation
                break

        return left, right, pending

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self.width = self.column_width * 2 + self.column_gap
        self._draw_table = None
        if not self.blocks:
            self.height = 0
            return self.width, self.height

        left, right, pending = self._plan(availHeight)
        if pending:
            # Let ReportLab call split() with the actual remaining frame.
            self.height = max(1, availHeight + 1)
            return self.width, self.height

        self._draw_table = self._table_for(left, right)
        _, self.height = self._draw_table.wrap(self.width, availHeight)
        return self.width, self.height

    def split(self, availWidth: float, availHeight: float) -> list[Any]:
        left, right, pending = self._plan(availHeight)
        if not left and not right:
            # Neither a whole block nor a person row can fit here.
            return []

        first = self._table_for(left, right)
        if not pending:
            return [first]
        # A planned unit's continuation title is drawn by the canvas when
        # the total page count is known. Reserve room for wrapped titles on
        # continuation pages only, without changing outside-plan flowables.
        continuation: list[Any] = [first, PageBreak()]
        if self.continuation_title_space > 0:
            continuation.append(Spacer(1, self.continuation_title_space))
        continuation.append(type(self)(
            pending,
            column_width=self.column_width,
            column_gap=self.column_gap,
            continuation_title_space=self.continuation_title_space,
        ))
        return continuation

    def draw(self) -> None:
        if self._draw_table is not None:
            self._draw_table.drawOn(self.canv, 0, 0)


class PatrolReportPdfUnitStart(Flowable):
    """Invisible page marker for a detail row (planned or outside-plan).

    These markers let the numbered canvas find where each unit ends without
    changing the existing page breaks or outside-plan PDF presentation.
    """

    def __init__(self, *, unit_key: int, title: str, is_planned: bool) -> None:
        super().__init__()
        self.unit_key = unit_key
        self.title = title
        self.is_planned = is_planned
        self.width = 0
        self.height = 0

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        return 0, 0

    def drawOn(self, canv: Canvas, x: float, y: float, _sW: float = 0) -> None:
        if isinstance(canv, PatrolReportPdfNumberedCanvas):
            canv.register_unit_start(
                unit_key=self.unit_key,
                title=self.title,
                is_planned=self.is_planned,
            )


class PatrolReportPdfPlannedUnitTitle(Paragraph):
    """Reserve title space now; draw the final per-unit page count at save().

    A unit's total PDF pages are only known after ReportLab has laid out all
    of its planned sections. The actual title is drawn during canvas replay.
    """

    def __init__(
        self, *, unit_key: int, title: str, style: ParagraphStyle,
    ) -> None:
        self.unit_key = unit_key
        self.unit_title = title
        self._reserved_height = 0.0
        # Long enough for realistic totals without changing layout on replay.
        sample = f"{title} (รายงานมีทั้งหมด 9999 หน้า) ข้อมูลหน้าที่ 9999"
        super().__init__(html.escape(sample), style)

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        width, height = super().wrap(availWidth, availHeight)
        self._reserved_height = height
        return width, height

    def drawOn(self, canv: Canvas, x: float, y: float, _sW: float = 0) -> None:
        if isinstance(canv, PatrolReportPdfNumberedCanvas):
            canv.register_planned_title(
                unit_key=self.unit_key,
                x=x,
                y=y,
                width=self.width,
                reserved_height=self._reserved_height,
                style=self.style,
            )
        else:
            # Fallback when rendered outside the report's numbered canvas.
            Paragraph(html.escape(self.unit_title), self.style).drawOn(canv, x, y)


@dataclass(frozen=True)
class PatrolReportPdfBuildResult:
    """ข้อมูลที่ Worker ต้องใช้เมื่อสร้างไฟล์ PDF สำเร็จ."""

    download_filename: str
    file_size_bytes: int
    report_row_count: int


@dataclass(frozen=True)
class PatrolReportPdfWorkItem:
    """หัวข้องานย่อย 2.x ของรายงานติดตาม / มอบหมาย."""

    sequence_no: int
    work_item_name: str
    work_item_detail: str
    work_item_code: str = ""
    image_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class PatrolReportPdfWorkReport:
    """รายละเอียด work_report ที่ใช้แสดงต่อท้ายรายการนอกแผน."""

    additional_note: str = ""
    items: tuple[PatrolReportPdfWorkItem, ...] = ()


@dataclass(frozen=True)
class PatrolReportPdfPlannedPerson:
    """A saved section-2 staff member, never a copied A/B/C template."""

    sequence_no: int
    name_prefix: str
    full_name: str
    position_name: str
    appearance_issue: str
    item_note: str
    image_path: str | None = None


@dataclass(frozen=True)
class PatrolReportPdfPlannedItem:
    """A saved heading 1–7 and its optional section-2 children."""

    item_id: int
    section_no: int
    sequence_no: int
    section_item: str
    item_note: str
    total_personnel: int | None
    absent_personnel: int | None
    unit: str
    access_permission: str | None = None
    site_image_path: str | None = None
    people: tuple[PatrolReportPdfPlannedPerson, ...] = ()


@dataclass(frozen=True)
class PatrolReportPdfPlannedWorkReport:
    """Saved planned work report, linked by time_record_id to this visit."""

    work_report_id: int
    additional_note: str
    items: tuple[PatrolReportPdfPlannedItem, ...]


@dataclass(frozen=True)
class PatrolReportPdfRow:
    """รูปแบบข้อมูลภายในสำหรับวาดรายงาน PDF."""

    number: int
    plan_mode: PatrolReportPlanMode
    time_record_id: int | None
    workday: date | None
    check_in_datetime: datetime | None
    check_out_datetime: datetime | None
    contract_code: str
    location_name: str
    department_name: str
    division_name: str
    route_id: int | None
    route_name: str
    shift_label: str
    display_status: str
    plan_date_text: str
    check_in_text: str
    check_out_text: str
    operator_text: str
    contact_detail: str
    call_status: int | None
    call_note: str
    check_in_image: str | None
    check_out_image: str | None
    work_report: PatrolReportPdfWorkReport | None = None
    call_image_paths: tuple[str, ...] = ()
    planned_work_report: PatrolReportPdfPlannedWorkReport | None = None
    planned_include_images: bool = False
    is_supplemental: bool = False


@dataclass(frozen=True)
class PatrolReportPdfScope:
    """ชื่อ ภาค / เขต / เส้นทาง สำหรับแสดงในหัวรายงาน PDF."""

    department_name: str = ""
    division_name: str = ""
    route_name: str = ""


ProgressCallback = Callable[[int, int], None]
CancelledCallback = Callable[[], bool]


class PatrolReportPdfNumberedCanvas(Canvas):
    """Canvas สำหรับแสดงเลขหน้าแบบ X/จำนวนหน้าทั้งหมด."""

    def __init__(
        self,
        *args: Any,
        footer_right_margin: float,
        footer_y: float,
        font_name: str,
        font_size: float,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)

        self._saved_page_states: list[dict[str, Any]] = []
        self._footer_right_margin = footer_right_margin
        self._footer_y = footer_y
        self._font_name = font_name
        self._font_size = font_size
        # Per-unit page ranges and first-page title locations. These are
        # collected during layout, then resolved after all pages are known.
        self._unit_starts: list[tuple[int, int, str, bool]] = []
        self._planned_title_positions: dict[int, tuple[float, float, float, float, ParagraphStyle]] = {}

    def register_unit_start(
        self, *, unit_key: int, title: str, is_planned: bool,
    ) -> None:
        if any(record[1] == unit_key for record in self._unit_starts):
            return
        self._unit_starts.append((self._pageNumber, unit_key, title, is_planned))

    def register_planned_title(
        self, *, unit_key: int, x: float, y: float, width: float,
        reserved_height: float, style: ParagraphStyle,
    ) -> None:
        self._planned_title_positions[unit_key] = (
            x, y, width, reserved_height, style,
        )

    def showPage(self) -> None:
        # เก็บ state ของแต่ละหน้าก่อน เพื่อทราบจำนวนหน้าทั้งหมดใน save()
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        # Every detail row starts on a separate page. The next row's start
        # therefore determines the previous unit's last page, independent of
        # the PDF's summary page count or the number of planned site blocks.
        starts = sorted(self._unit_starts, key=lambda value: value[0])
        planned_pages: dict[int, tuple[int, str, int, int, int]] = {}
        for index, (first, unit_key, title, is_planned) in enumerate(starts):
            last = (starts[index + 1][0] - 1
                    if index + 1 < len(starts) else total_pages)
            if not is_planned or last < first:
                continue
            count = last - first + 1
            for page_no in range(first, last + 1):
                planned_pages[page_no] = (
                    unit_key, title, page_no - first + 1, count, first,
                )

        # The canvas already buffers pages for the existing X/total footer.
        # Reuse that same replay; do not introduce a second PDF pass or worker.
        for page_state in self._saved_page_states:
            self.__dict__.update(page_state)
            entry = planned_pages.get(self._pageNumber)
            if entry is not None:
                unit_key, title, part_no, part_total, first_page = entry
                heading = (
                    f"{title} (รายงานมีทั้งหมด {part_total} หน้า) "
                    f"ข้อมูลหน้าที่ {part_no}"
                    if part_total > 1 else title
                )
                position = self._planned_title_positions.get(unit_key)
                if position is not None:
                    if self._pageNumber == first_page:
                        self._draw_first_planned_unit_title(heading, position)
                    else:
                        self._draw_continued_planned_unit_title(heading, position)
            self._draw_page_number(total_pages)
            super().showPage()

        super().save()

    def _draw_first_planned_unit_title(
        self, heading: str,
        position: tuple[float, float, float, float, ParagraphStyle],
    ) -> None:
        x, y, width, reserved_height, style = position
        paragraph = Paragraph(html.escape(heading), style)
        _, actual_height = paragraph.wrap(width, 100000)
        # Align tops even when the actual count uses fewer lines than the
        # conservative placeholder used during the initial page layout.
        paragraph.drawOn(self, x, y + reserved_height - actual_height)

    def _draw_continued_planned_unit_title(
        self,
        heading: str,
        position: tuple[float, float, float, float, ParagraphStyle],
    ) -> None:
        """Use the exact same PLANNED heading style on every unit page.

        Outside-plan headings keep using section_title in their old flow.
        """
        x, _y, width, _reserved_height, style = position
        paragraph = Paragraph(html.escape(heading), style)
        _, height = paragraph.wrap(width, 100000)
        # Continuations print in the top margin, above their columns.
        paragraph.drawOn(self, x, A4[1] - 2.5 * mm - height)

    def _draw_page_number(self, total_pages: int) -> None:
        self.saveState()
        self.setFont(self._font_name, self._font_size)
        self.setFillColor(colors.HexColor("#64748B"))
        self.drawRightString(
            self._pagesize[0] - self._footer_right_margin,
            self._footer_y,
            f"{self._pageNumber}/{total_pages}",
        )
        self.restoreState()


class PatrolReportPdfService:
    """
    สร้าง PDF รายงานการเข้าตรวจหน่วยงานจาก vw_checkin_report

    หมายเหตุ:
    - Service นี้ไม่เปลี่ยนสถานะ report_export_job
      งานนั้นเป็นหน้าที่ของ patrol_report_export_worker.py
    - Filter จะถูกนำมาจาก filters_json ของ Job ที่สร้างจากหน้า Patrol Report
    - ใช้ MySQL view เดิมของระบบ เพื่อให้ข้อมูล Export ตรงกับข้อมูลหน้าเว็บ
    """

    VIEW_NAME = PatrolReportConstants.VIEW_NAME
    MAX_IMAGE_BYTES = 10 * 1024 * 1024

    # หน้ารายละเอียด A4 แนวตั้ง:
    # จัดหลายรายการในหน้าเดียวกันได้ตามปริมาณเนื้อหา
    # โดยใช้หน่วยประมาณพื้นที่ เพื่อไม่ทิ้งพื้นที่ว่างมากเกินจำเป็น
    DETAIL_PAGE_CAPACITY_UNITS = 7.0
    IMAGE_MAX_WIDTH_MM = 52
    IMAGE_MAX_HEIGHT_MM = 38

    # เฉพาะตารางรูปเวลาเข้า-ออกของรายงานตามแผน
    # รายงานนอกแผนคงแถว 42 mm และรูปสูงสุด 38 mm ตามเดิม
    PLANNED_VISIT_IMAGE_ROW_HEIGHT_MM = 32
    PLANNED_VISIT_IMAGE_MAX_HEIGHT_MM = 27

    # ย่อและบีบอัดเฉพาะสำเนารูปที่ฝังใน PDF โดยไม่แก้ไขไฟล์รูปต้นฉบับ
    # 180 DPI เพียงพอสำหรับรูปบุคคลบนพื้นที่แสดงผลของ A4 แนวตั้ง
    PDF_IMAGE_DPI = 180
    PDF_IMAGE_JPEG_QUALITY = 20

    # เก็บโลโก้ PNG ไว้ที่ backend/app/resources/images/logoguts.png
    # ใช้ PNG เพื่อให้ ReportLab แสดงผลได้เสถียรโดยไม่ต้องเพิ่ม dependency SVG.
    LOGO_FILE_NAME = "logoguts.png"
    LOGO_MAX_WIDTH_MM = 30
    LOGO_MAX_HEIGHT_MM = 18

    # ===== ฟอนต์ PDF =====
    # วางไฟล์ไว้ที่ backend/app/resources/fonts/
    # - Sarabun-Regular.ttf
    # - Sarabun-SemiBold.ttf
    FONT_REGULAR_NAME = "Sarabun"
    FONT_BOLD_NAME = "Sarabun-SemiBold"
    FONT_REGULAR_FILE = "Sarabun-Regular.ttf"
    FONT_BOLD_FILE = "Sarabun-SemiBold.ttf"

    # ===== ขนาดฟอนต์ / ระยะบรรทัด PDF: ปรับจากส่วนนี้ =====
    FONT_SIZE_TITLE = 16
    FONT_LEADING_TITLE = 18

    FONT_SIZE_SCOPE = 9
    FONT_LEADING_SCOPE = 12

    FONT_SIZE_SUBTITLE = 8
    FONT_LEADING_SUBTITLE = 11

    FONT_SIZE_HEADER_INFO = 8
    FONT_LEADING_HEADER_INFO = 11

    FONT_SIZE_APPENDIX_TITLE = 13
    FONT_LEADING_APPENDIX_TITLE = 17

    FONT_SIZE_DETAIL = 7
    FONT_LEADING_DETAIL = 9

    FONT_SIZE_IMAGE_SECTION = 9
    FONT_LEADING_IMAGE_SECTION = 11

    FONT_SIZE_SECTION_TITLE = 10
    FONT_LEADING_SECTION_TITLE = 16

    # Independent heading for planned-report unit pages only.
    # Outside-plan keeps the original section_title style unchanged.
    PLANNED_UNIT_TITLE_FONT_SIZE = 10
    PLANNED_UNIT_TITLE_LEADING = 16

    # ตารางสรุป A4 แนวตั้งมี 9 คอลัมน์
    FONT_SIZE_TABLE_HEADER = 5.4
    FONT_LEADING_TABLE_HEADER = 6.8

    FONT_SIZE_TABLE_CELL = 5.2
    FONT_LEADING_TABLE_CELL = 6.6

    FONT_SIZE_OPERATOR_CELL = 4.9
    FONT_LEADING_OPERATOR_CELL = 6.2

    FONT_SIZE_IMAGE_LABEL = 8
    FONT_LEADING_IMAGE_LABEL = 10

    FONT_SIZE_IMAGE_EMPTY = 8
    FONT_LEADING_IMAGE_EMPTY = 10

    FONT_SIZE_FOOTER = 7

    # ===== รายละเอียดบันทึกตามแผน (สองคอลัมน์): ปรับขนาดจากตรงนี้ =====
    PLANNED_COLUMN_WIDTH_MM = 92.5
    PLANNED_COLUMN_GAP_MM = 3
    PLANNED_FONT_SIZE = 7
    PLANNED_FONT_LEADING = 11
    PLANNED_HEADING_FONT_SIZE = 8
    PLANNED_SUBHEADING_FONT_SIZE = 7.5
    PLANNED_HEADING_LEADING = 12
    PLANNED_STAFF_IMAGE_WIDTH_MM = 14
    PLANNED_STAFF_IMAGE_HEIGHT_MM = 18

    # Main headings 1–7 of PLANNED work reports only (UI reference palette).
    # Outside-plan headings deliberately keep their existing colors.
    PLANNED_SECTION_HEADING_COLORS = {
        1: "#004A70",  # dark blue
        2: "#004A70",  # dark blue
        3: "#C00000",  # red
        4: "#C00000",  # red
        5: "#C00000",  # red
        6: "#FFC107",  # yellow
        7: "#6B6B6B",  # gray
    }

    # ===== ตารางสรุป: ชื่อจุดรักษาการณ์ =====
    # คงความกว้างไว้ที่ 29 mm แล้วใช้ Thai word wrapping ช่วยจัดบรรทัด
    # เพื่อไม่ต้องขยายคอลัมน์ตามชื่อหน่วยงานที่ยาวขึ้น.
    LOCATION_NAME_COLUMN_WIDTH = 28 * mm

    # TableStyle ใช้ LEFTPADDING / RIGHTPADDING อย่างละ 3 pt.
    TABLE_CELL_HORIZONTAL_PADDING = 6

    _fonts_registered = False

    @staticmethod
    def build_patrol_report_pdf(
        *,
        db: Session,
        filters: PatrolReportExportFilter,
        include_images: bool,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        is_cancelled: CancelledCallback | None = None,
    ) -> PatrolReportPdfBuildResult:
        """
        สร้าง PDF หนึ่งไฟล์ตาม filter ของ Job

        Worker จะเรียก method นี้ใน process แยกต่างหาก และรับผิดชอบ
        การ update status/progress/final file metadata กลับไปยัง MySQL.
        """

        output_path = Path(output_path)

        try:
            PatrolReportPdfService._raise_if_cancelled(is_cancelled)

            selected_plan_modes = (
                PatrolReportPdfService._get_selected_plan_modes(filters)
            )

            planned_rows: list[PatrolReportPdfRow] = []
            outside_plan_rows: list[PatrolReportPdfRow] = []

            if "planned" in selected_plan_modes:
                planned_rows = PatrolReportPdfService._fetch_report_rows(
                    db=db,
                    filters=filters,
                    include_images=include_images,
                )

            if "outside_plan" in selected_plan_modes:
                outside_plan_rows = (
                    PatrolReportPdfService._fetch_outside_plan_rows(
                        db=db,
                        filters=filters,
                        include_images=include_images,
                    )
                )

            # เมื่อเลือกเส้นทาง "ทั้งหมด" scope.route_name จะว่างตาม filter
            # จึงเติม route_name ของแต่ละแถวจาก routes เพื่อใช้แบ่งส่วนรายละเอียด
            # เป็น เส้นทาง 1 / เส้นทาง 2 / ... โดยไม่กระทบตาราง Summary.
            planned_rows = PatrolReportPdfService._attach_route_names(
                db=db,
                rows=planned_rows,
            )
            outside_plan_rows = PatrolReportPdfService._attach_route_names(
                db=db,
                rows=outside_plan_rows,
            )

            total_rows = len(planned_rows) + len(outside_plan_rows)

            if total_rows <= 0:
                raise PatrolReportPdfNoDataError(
                    "ไม่พบข้อมูลรายงานตามเงื่อนไขที่เลือก"
                )

            # vw_checkin_report อาจไม่มีชื่อ ภาค/เขต/เส้นทาง
            # จึงอ่านชื่อจริงจากตาราง master ตาม filter ที่เลือกไว้
            scope = PatrolReportPdfService._fetch_scope_names(
                db=db,
                filters=filters,
            )

            output_path.parent.mkdir(parents=True, exist_ok=True)
            PatrolReportPdfService._register_thai_fonts()

            if progress_callback:
                progress_callback(0, total_rows)

            document = SimpleDocTemplate(
                str(output_path),
                pagesize=A4,
                leftMargin=8 * mm,
                rightMargin=8 * mm,
                topMargin=7 * mm,
                bottomMargin=14 * mm,
                title="รายงานการเข้าตรวจหน่วยงาน",
                author="GUTS-ESS",
            )

            story = PatrolReportPdfService._build_story(
                planned_rows=planned_rows,
                outside_plan_rows=outside_plan_rows,
                filters=filters,
                scope=scope,
                include_images=include_images,
                progress_callback=progress_callback,
                is_cancelled=is_cancelled,
            )

            PatrolReportPdfService._raise_if_cancelled(is_cancelled)

            document.build(
                story,
                canvasmaker=PatrolReportPdfService._create_numbered_canvas,
            )

            PatrolReportPdfService._raise_if_cancelled(is_cancelled)

            # ให้ Progress เป็น 100% หลัง ReportLab เขียนไฟล์เสร็จจริงเท่านั้น
            # เพื่อไม่ให้หน้าเว็บแสดง 100% ค้างระหว่างกำลังสร้างไฟล์ PDF.
            if progress_callback:
                progress_callback(total_rows, total_rows)

            if not output_path.is_file():
                raise PatrolReportPdfBuildError(
                    "ไม่พบไฟล์ PDF หลังจากสร้างรายงาน"
                )

            file_size_bytes = output_path.stat().st_size

            if file_size_bytes <= 0:
                raise PatrolReportPdfBuildError(
                    "ไฟล์ PDF ที่สร้างมีขนาด 0 byte"
                )

            generated_at = datetime.now()

            # ใช้ชื่อฝ่าย/ภาคที่ผู้ใช้เลือกจากตาราง departments
            # ตัวอย่าง: "ฝ่ายปฏิบัติการ ภาค 1"
            report_scope_name = (
                scope.department_name.strip()
                if scope.department_name and scope.department_name.strip()
                else "ฝ่ายปฏิบัติการ"
            )

            # ป้องกันอักขระที่ Windows ไม่อนุญาตให้ใช้ในชื่อไฟล์
            report_scope_name = re.sub(
                r'[\\/:*?"<>|]+',
                "-",
                report_scope_name,
            ).strip()

            download_filename = (
                f"รายงานประจำวัน{report_scope_name}_"
                f"{generated_at:%d%m%Y_%H%M%S}.pdf"
            )

            return PatrolReportPdfBuildResult(
                download_filename=download_filename,
                file_size_bytes=file_size_bytes,
                report_row_count=total_rows,
            )

        except PatrolReportPdfCancelledError:
            PatrolReportPdfService._remove_partial_file(output_path)
            raise

        except PatrolReportPdfNoDataError:
            PatrolReportPdfService._remove_partial_file(output_path)
            raise

        except PatrolReportPdfBuildError:
            PatrolReportPdfService._remove_partial_file(output_path)
            raise

        except Exception as exc:
            PatrolReportPdfService._remove_partial_file(output_path)
            raise PatrolReportPdfBuildError(
                "ไม่สามารถสร้างไฟล์ PDF รายงานได้"
            ) from exc

    @staticmethod
    def _fetch_report_rows(
        *,
        db: Session,
        filters: PatrolReportExportFilter,
        include_images: bool,
    ) -> list[PatrolReportPdfRow]:
        available_columns = PatrolReportPdfService._get_view_columns(db=db)

        if not available_columns:
            raise PatrolReportPdfBuildError(
                f"ไม่สามารถอ่านโครงสร้าง view {PatrolReportPdfService.VIEW_NAME} ได้"
            )

        sql, params = PatrolReportPdfService._build_report_query(
            filters=filters,
            available_columns=available_columns,
            include_images=include_images,
        )

        logger.info(
            "Patrol PDF query | filters=%s | params=%s | sql=%s",
            filters.model_dump(mode="json"),
            params,
            sql,
        )

        db_rows = [
            dict(row)
            for row in db.execute(text(sql), params).mappings().all()
        ]

        cross_day_columns = {
            "assignment_id",
            "parent_assignment_id",
            "schedule_rule_run_id",
            "recheck_reason",
            "assignment_started_at",
            "assignment_completed_at",
        }

        if cross_day_columns.issubset(available_columns):
            db_rows = _filter_planned_rows_by_rule_state(
                db=db,
                rows=db_rows,
                report_start=filters.workday_start,
                report_end=filters.workday_end,
            )

        logger.info("Patrol PDF result count=%s", len(db_rows))

        # รายการตรวจแล้ว(โทร) ไม่มี time_record จึงอาจไม่มี employee_code / ชื่อผู้ปฏิบัติงาน
        # จาก vw_checkin_report ให้ใช้ผู้ที่บันทึกการโทรจาก checkpoint_assignment_call.created_by
        # เป็นค่า "บันทึกโดย" ของ PDF แทน
        PatrolReportPdfService._attach_call_recorders(
            db=db,
            rows=db_rows,
        )

        if include_images:
            PatrolReportPdfService._attach_time_record_images(
                db=db,
                rows=db_rows,
            )
            _attach_assignment_call_images(
                db=db,
                rows=db_rows,
            )

        pdf_rows = [
            PatrolReportPdfService._map_pdf_row(
                mapping=row,
                number=index,
                plan_mode="planned",
                include_images=include_images,
            )
            for index, row in enumerate(db_rows, start=1)
        ]
        # Text details are always included, even when photos are disabled.
        # Keep the base view at 1 time_record = 1 row.
        return PatrolReportPdfService._attach_planned_work_reports(
            db=db,
            rows=pdf_rows,
            include_images=include_images,
        )

    @staticmethod
    def _attach_call_recorders(
        *,
        db: Session,
        rows: list[dict[str, Any]],
    ) -> None:
        """
        เติมผู้บันทึกสำหรับรายการ "ตรวจแล้ว(โทร)" จาก checkpoint_assignment_call.

        รายการโทรอาจยังไม่มี time_record ทำให้ employee_code / first_name / last_name
        ใน vw_checkin_report เป็น NULL ทั้งหมด หากใช้ข้อมูลจาก view อย่างเดียว
        แถว "บันทึกโดย" ใน PDF จึงแสดงเป็น "-".

        แหล่งข้อมูลที่ถูกต้องสำหรับงานโทรคือ checkpoint_assignment_call.created_by
        แล้ว JOIN employees เพื่อได้ชื่อผู้บันทึก.
        """
        assignment_ids = sorted(
            {
                assignment_id
                for row in rows
                if (
                    PatrolReportPdfService._to_positive_int(
                        row.get("call_status")
                    )
                    in {1, 2, 3}
                    and (
                        assignment_id := PatrolReportPdfService._to_positive_int(
                            row.get("assignment_id")
                        )
                    )
                    is not None
                )
            }
        )

        if not assignment_ids:
            return

        call_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="checkpoint_assignment_call",
        )
        if not {"assignment_id", "created_by"}.issubset(call_columns):
            logger.warning(
                "ไม่สามารถเติมผู้บันทึกการโทรใน PDF: "
                "checkpoint_assignment_call ไม่มี assignment_id/created_by"
            )
            return

        params: dict[str, Any] = {}
        placeholders: list[str] = []
        for index, assignment_id in enumerate(assignment_ids):
            key = f"call_recorder_assignment_id_{index}"
            placeholders.append(f":{key}")
            params[key] = assignment_id

        where_parts = [
            f"cac.assignment_id IN ({', '.join(placeholders)})"
        ]
        if "is_active" in call_columns:
            where_parts.append("COALESCE(cac.is_active, 1) = 1")
        if "mark_flag" in call_columns:
            where_parts.append("COALESCE(cac.mark_flag, 0) = 0")

        order_parts = ["cac.assignment_id ASC"]
        if "assignment_call_id" in call_columns:
            order_parts.append("cac.assignment_call_id DESC")
        elif "created_at" in call_columns:
            order_parts.append("cac.created_at DESC")

        assignment_call_id_select = (
            "cac.assignment_call_id"
            if "assignment_call_id" in call_columns
            else "NULL AS assignment_call_id"
        )
        statement = text(
            f"""
            SELECT
                cac.assignment_id,
                {assignment_call_id_select},
                cac.created_by,
                e.first_name,
                e.last_name
            FROM checkpoint_assignment_call cac
            LEFT JOIN employees e
                ON e.employee_code = cac.created_by
            WHERE {' AND '.join(where_parts)}
            ORDER BY {', '.join(order_parts)}
            """
        )

        try:
            call_rows = db.execute(statement, params).mappings().all()
        except Exception:
            # การเติมชื่อผู้บันทึกเป็นข้อมูลประกอบ ไม่ควรทำให้ Export ทั้งไฟล์ล้ม
            logger.exception(
                "ไม่สามารถโหลดผู้บันทึกการโทรสำหรับ PDF"
            )
            return

        recorder_by_assignment: dict[int, tuple[str, str, str]] = {}
        recorder_by_call: dict[int, tuple[str, str, str]] = {}
        for call_row in call_rows:
            assignment_id = PatrolReportPdfService._to_positive_int(
                call_row.get("assignment_id")
            )
            created_by = PatrolReportPdfService._text(
                call_row.get("created_by"),
                "",
            )
            if assignment_id is None or not created_by:
                continue

            recorder = (
                created_by,
                PatrolReportPdfService._text(
                    call_row.get("first_name"),
                    "",
                ),
                PatrolReportPdfService._text(
                    call_row.get("last_name"),
                    "",
                ),
            )
            # ORDER BY ล่าสุดก่อน จึงเก็บรายการแรกของ assignment นั้น
            recorder_by_assignment.setdefault(assignment_id, recorder)

            assignment_call_id = PatrolReportPdfService._to_positive_int(
                call_row.get("assignment_call_id")
            )
            if assignment_call_id is not None:
                recorder_by_call[assignment_call_id] = recorder

        for row in rows:
            if (
                PatrolReportPdfService._to_positive_int(row.get("call_status"))
                not in {1, 2, 3}
            ):
                continue

            assignment_id = PatrolReportPdfService._to_positive_int(
                row.get("assignment_id")
            )
            if assignment_id is None:
                continue

            assignment_call_id = PatrolReportPdfService._to_positive_int(
                row.get("assignment_call_id")
            )
            recorder = (
                recorder_by_call.get(assignment_call_id)
                if assignment_call_id is not None
                else recorder_by_assignment.get(assignment_id)
            )
            if recorder is None:
                continue

            employee_code, first_name, last_name = recorder
            row["employee_code"] = employee_code
            row["first_name"] = first_name
            row["last_name"] = last_name

    @staticmethod
    def _attach_time_record_images(
        *,
        db: Session,
        rows: list[dict[str, Any]],
    ) -> None:
        """
        โหลดรูป TimeRecord ระบบใหม่จาก time_record_image แบบ batch
        สำหรับ PDF ตามแผน

        ลำดับการเลือก:
        1. time_record_image.image_path (ระบบใหม่)
        2. รูปจาก view / Base64 เดิม (fallback โดยไม่เขียนทับ)

        ใช้รูป sequence_no แรกของแต่ละ image_type ใน Phase 1
        และไม่ทำ N+1 query
        """
        image_table_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="time_record_image",
        )
        required_image_columns = {
            "time_record_id",
            "image_type",
            "sequence_no",
            "image_path",
        }

        # รองรับช่วง migration: ถ้ายังไม่มีตารางใหม่ใน environment นี้
        # ให้ PDF ใช้รูปจาก view / Base64 เดิมต่อไปโดยไม่ล้มทั้ง Job
        if not required_image_columns.issubset(image_table_columns):
            return

        time_record_ids = sorted(
            {
                time_record_id
                for row in rows
                if (
                    time_record_id := PatrolReportPdfService._to_positive_int(
                        row.get("time_record_id")
                    )
                )
                is not None
            }
        )

        if not time_record_ids:
            return

        params: dict[str, Any] = {}
        placeholders: list[str] = []

        for index, time_record_id in enumerate(time_record_ids):
            key = f"time_record_id_{index}"
            placeholders.append(f":{key}")
            params[key] = time_record_id

        image_sql = text(
            f"""
            SELECT
                tri.time_record_id,
                tri.image_type,
                tri.sequence_no,
                tri.image_path
            FROM time_record_image tri
            WHERE tri.time_record_id IN ({', '.join(placeholders)})
              AND tri.image_type IN ('checkin', 'checkout')
            ORDER BY
                tri.time_record_id ASC,
                tri.image_type ASC,
                tri.sequence_no ASC,
                tri.time_record_image_id ASC
            """
        )

        image_rows = db.execute(
            image_sql,
            params,
        ).mappings().all()

        images_by_time_record_id: dict[int, dict[str, str]] = {}

        for image_row in image_rows:
            time_record_id = PatrolReportPdfService._to_positive_int(
                image_row.get("time_record_id")
            )
            image_type = PatrolReportPdfService._text(
                image_row.get("image_type"),
                "",
            )
            image_path = PatrolReportPdfService._text(
                image_row.get("image_path"),
                "",
            )

            if (
                time_record_id is None
                or image_type not in {"checkin", "checkout"}
                or not image_path
            ):
                continue

            image_values = images_by_time_record_id.setdefault(
                time_record_id,
                {},
            )

            # SQL เรียง sequence_no จากน้อยไปมากแล้ว
            # จึงเก็บเฉพาะรูปแรกของแต่ละประเภทสำหรับ PDF Phase 1
            image_values.setdefault(image_type, image_path)

        for row in rows:
            time_record_id = PatrolReportPdfService._to_positive_int(
                row.get("time_record_id")
            )

            if time_record_id is None:
                continue

            image_values = images_by_time_record_id.get(time_record_id)

            if not image_values:
                continue

            checkin_path = image_values.get("checkin")
            checkout_path = image_values.get("checkout")

            # ใช้ path ใหม่เป็นลำดับแรก
            # ถ้าไม่มี จึงปล่อยค่าเดิมจาก view / Base64 ให้เป็น fallback
            if checkin_path:
                row["checkin_image_url"] = checkin_path

            if checkout_path:
                row["checkout_image_url"] = checkout_path

    @staticmethod
    def _attach_planned_work_reports(
        *,
        db: Session,
        rows: list[PatrolReportPdfRow],
        include_images: bool,
        supplemental: bool = False,
    ) -> list[PatrolReportPdfRow]:
        """Batch load saved sections 1–7, never lookup Case B templates.

        Planned and committed supplemental reports share the section tables.
        Do not join these rows into the summary view or change plan_mode.
        """
        time_record_ids = sorted({
            row.time_record_id for row in rows if row.time_record_id is not None
        })
        if not time_record_ids:
            return rows

        keys = {f"planned_tr_{index}": value
                for index, value in enumerate(time_record_ids)}
        placeholders = ", ".join(f":{key}" for key in keys)
        report_type_filter = "wr.report_type = 'planned'"
        if supplemental:
            # Older deployments may not yet have the supplemental schema.
            required_columns = {
                "work_report": {"report_type", "guard_shift_id"},
                "work_report_item": {"work_report_id", "work_item_type_id", "is_active", "mark_flag"},
                "work_report_item_type": {"work_item_type_id", "work_item_code", "is_active", "mark_flag"},
            }
            if any(
                not columns.issubset(PatrolReportPdfService._get_view_columns(
                    db=db, view_name=table_name,
                ))
                for table_name, columns in required_columns.items()
            ):
                return rows
            # Same committed-save marker as the supplemental lookup service.
            # EXISTS keeps one header per time_record even if there are items.
            report_type_filter = """
                wr.report_type = 'unplanned'
                AND wr.guard_shift_id IS NOT NULL
                AND EXISTS (
                    SELECT 1
                    FROM work_report_item marker
                    JOIN work_report_item_type marker_type
                      ON marker_type.work_item_type_id = marker.work_item_type_id
                    WHERE marker.work_report_id = wr.work_report_id
                      AND marker_type.work_item_code = 'supplemental_inspection'
                      AND marker.is_active = 1 AND marker.mark_flag = 0
                      AND marker_type.is_active = 1 AND marker_type.mark_flag = 0
                )
            """
        report_rows = db.execute(text(f"""
            SELECT wr.work_report_id, wr.time_record_id, wr.additional_note
            FROM work_report wr
            WHERE wr.time_record_id IN ({placeholders})
              AND ({report_type_filter})
              AND COALESCE(wr.is_active, 1) = 1
              AND COALESCE(wr.mark_flag, 0) = 0
              AND COALESCE(wr.report_status, 'active') <> 'cancelled'
            ORDER BY wr.time_record_id, wr.work_report_id DESC
        """), keys).mappings().all()

        # The newest active saved report wins if historical duplicates exist.
        selected: dict[int, Mapping[str, Any]] = {}
        for result in report_rows:
            record_id = int(result["time_record_id"])
            selected.setdefault(record_id, result)
        if not selected:
            return rows
        report_ids = [int(result["work_report_id"]) for result in selected.values()]
        report_keys = {f"planned_wr_{index}": value
                       for index, value in enumerate(report_ids)}
        report_placeholders = ", ".join(f":{key}" for key in report_keys)
        items_db = db.execute(text(f"""
            SELECT pi.work_report_id, pi.work_report_plan_item_id,
                   pi.section_no, pi.sequence_no, pi.section_item, pi.item_note,
                   pi.total_personnel, pi.absent_personnel, pi.unit
            FROM work_report_plan_item pi
            WHERE pi.work_report_id IN ({report_placeholders})
              AND COALESCE(pi.is_active, 1) = 1
              AND COALESCE(pi.mark_flag, 0) = 0
              AND pi.section_no BETWEEN 1 AND 7
            ORDER BY pi.work_report_id, pi.section_no, pi.sequence_no,
                     pi.work_report_plan_item_id
        """), report_keys).mappings().all()
        site_ids = [int(it["work_report_plan_item_id"])
                    for it in items_db if int(it["section_no"]) == 2]
        personnel: dict[int, list[Mapping[str, Any]]] = {}
        permissions: dict[int, str] = {}
        person_ids: set[int] = set()
        if site_ids:
            site_keys = {f"planned_site_{index}": value
                         for index, value in enumerate(site_ids)}
            site_placeholders = ", ".join(f":{key}" for key in site_keys)
            person_rows = db.execute(text(f"""
                SELECT p.work_report_personnel_id, p.work_report_plan_item_id,
                       p.sequence_no, p.name_prefix, p.full_name,
                       p.position_name, p.appearance_issue, p.item_note
                FROM work_report_personnel p
                WHERE p.work_report_plan_item_id IN ({site_placeholders})
                  AND COALESCE(p.is_active, 1) = 1
                  AND COALESCE(p.mark_flag, 0) = 0
                ORDER BY p.work_report_plan_item_id, p.sequence_no,
                         p.work_report_personnel_id
            """), site_keys).mappings().all()
            for person in person_rows:
                site_id = int(person["work_report_plan_item_id"])
                personnel.setdefault(site_id, []).append(person)
                person_ids.add(int(person["work_report_personnel_id"]))

            permission_rows = db.execute(text(f"""
                SELECT sa.work_report_plan_item_id, sa.access_permission
                FROM work_report_site_access sa
                WHERE sa.work_report_plan_item_id IN ({site_placeholders})
                  AND COALESCE(sa.is_active, 1) = 1
                  AND COALESCE(sa.mark_flag, 0) = 0
            """), site_keys).mappings().all()
            for permission_row in permission_rows:
                permission_id = int(permission_row["work_report_plan_item_id"])
                if permission_id not in permissions and permission_row["access_permission"]:
                    permissions[permission_id] = str(permission_row["access_permission"])

        # Stored image owner is image_scope_id: a plan item (site) or person ID.
        # Images are optional and use the same secure local upload path reader
        # already used for the existing check-in/out and unplanned reports.
        stored_images: dict[tuple[str, int], str] = {}
        if include_images and (site_ids or person_ids):
            image_rows = db.execute(text(f"""
                SELECT tri.image_type, tri.image_scope_id, tri.image_path,
                       tri.sequence_no, tri.time_record_id
                FROM time_record_image tri
                WHERE tri.time_record_id IN ({placeholders})
                  AND tri.image_type IN ('work_report_site', 'work_report_plan')
                ORDER BY tri.time_record_id, tri.image_type,
                         tri.image_scope_id, tri.sequence_no,
                         tri.time_record_image_id
            """), keys).mappings().all()
            site_owners = set(site_ids)
            for image_row in image_rows:
                image_type = str(image_row["image_type"])
                scope_id = int(image_row["image_scope_id"] or 0)
                if (image_type == 'work_report_site' and scope_id not in site_owners) or (
                    image_type == 'work_report_plan' and scope_id not in person_ids
                ):
                    continue
                image_path = str(image_row["image_path"] or "").strip()
                if image_path:
                    stored_images.setdefault((image_type, scope_id), image_path)

        items_by_report: dict[int, list[PatrolReportPdfPlannedItem]] = {}
        for item in items_db:
            item_id = int(item["work_report_plan_item_id"])
            section_no = int(item["section_no"])
            people = tuple(
                PatrolReportPdfPlannedPerson(
                    sequence_no=int(person["sequence_no"] or i),
                    name_prefix=str(person["name_prefix"] or "").strip(),
                    full_name=str(person["full_name"] or "").strip(),
                    position_name=str(person["position_name"] or "").strip(),
                    appearance_issue=str(person["appearance_issue"] or "").strip(),
                    item_note=str(person["item_note"] or "").strip(),
                    image_path=stored_images.get((
                        'work_report_plan', int(person["work_report_personnel_id"])
                    )),
                )
                for i, person in enumerate(personnel.get(item_id, []), start=1)
            )
            items_by_report.setdefault(int(item["work_report_id"]), []).append(
                PatrolReportPdfPlannedItem(
                    item_id=item_id,
                    section_no=section_no,
                    sequence_no=int(item["sequence_no"] or 0),
                    section_item=str(item["section_item"] or "").strip(),
                    item_note=str(item["item_note"] or "").strip(),
                    total_personnel=(int(item["total_personnel"])
                                     if item["total_personnel"] is not None else None),
                    absent_personnel=(int(item["absent_personnel"])
                                      if item["absent_personnel"] is not None else None),
                    unit=str(item["unit"] or "").strip(),
                    access_permission=permissions.get(item_id),
                    site_image_path=stored_images.get(('work_report_site', item_id)),
                    people=people,
                )
            )

        report_by_time_record = {
            time_record_id: PatrolReportPdfPlannedWorkReport(
                work_report_id=int(selected_row["work_report_id"]),
                additional_note=str(selected_row["additional_note"] or "").strip(),
                items=tuple(items_by_report.get(int(selected_row["work_report_id"]), [])),
            )
            for time_record_id, selected_row in selected.items()
        }
        return [
            replace(
                row,
                planned_work_report=report_by_time_record.get(row.time_record_id),
                planned_include_images=include_images,
                is_supplemental=(
                    supplemental and row.time_record_id in report_by_time_record
                ),
                display_status=(
                    "เรียบร้อย(สุ่มตรวจ)"
                    if supplemental and row.time_record_id in report_by_time_record
                    and row.display_status == "เรียบร้อย(ติดตาม/มอบหมาย)"
                    else row.display_status
                ),
            )
            for row in rows
        ]

    @staticmethod
    def _fetch_outside_plan_rows(
        *,
        db: Session,
        filters: PatrolReportExportFilter,
        include_images: bool,
    ) -> list[PatrolReportPdfRow]:
        """
        ดึงรายงานงานอื่น ๆ จาก vw_checkin_unplanned ผ่าน service เดียวกับหน้าเว็บ
        เพื่อให้เงื่อนไขและข้อมูลที่แสดงใน PDF ตรงกับตารางนอกแผน.
        """
        selected_status = str(
            PatrolReportPdfService._get_filter_value(filters, "status")
            or "all"
        )
        status_filter = (
            selected_status
            if selected_status in {
                "completed",
                "in_progress",
                "pending",
                "pending_reserved",
                "pending_takeover",
            }
            else None
        )

        report_rows = get_patrol_report_rows(
            db=db,
            plan_modes=["outside_plan"],
            workday_start=filters.workday_start,
            workday_end=filters.workday_end,
            shift_id=PatrolReportPdfService._resolve_shift_id(
                db=db,
                filters=filters,
            ),
            department_id=filters.department_id,
            division_id=filters.division_id,
            route_id=filters.route_id,
            location_id=filters.location_id,
            employee_code=filters.employee_code,
            status_filter=status_filter,
            keyword=filters.keyword or None,
        )

        # completed_call เป็นตัวกรองเฉพาะรายการที่มีผลการติดต่อ
        if selected_status == "completed_call":
            report_rows = [
                row
                for row in report_rows
                if PatrolReportPdfService._model_value(
                    row,
                    "callStatus",
                    "call_status",
                )
                is not None
            ]

        reservation_status = str(
            PatrolReportPdfService._get_filter_value(
                filters,
                "reservation_status",
                "reservationStatus",
            )
            or "all"
        )

        if selected_status == "pending" and reservation_status != "all":
            report_rows = [
                row
                for row in report_rows
                if bool(
                    PatrolReportPdfService._model_value(
                        row,
                        "reservedBy",
                        "reserved_by",
                    )
                )
                == (reservation_status == "reserved")
            ]

        pdf_rows = [
            PatrolReportPdfService._map_report_response_to_pdf_row(
                row=row,
                number=index,
                shift_type=filters.shift_type,
                include_images=include_images,
            )
            for index, row in enumerate(report_rows, start=1)
        ]

        # Saved supplemental sections are text details, not just photo details.
        # Keep them available even when the export excludes photos.
        pdf_rows = PatrolReportPdfService._attach_planned_work_reports(
            db=db, rows=pdf_rows, include_images=include_images, supplemental=True,
        )

        # รายละเอียด 2.x ใช้เฉพาะหน้าแนบรูปของงานนอกแผน
        # จึงโหลดเมื่อผู้ใช้เลือก include_images เพื่อลด query ที่ไม่จำเป็น
        if include_images and pdf_rows:
            pdf_rows = PatrolReportPdfService._attach_outside_plan_work_reports(
                db=db,
                rows=pdf_rows,
            )

        return pdf_rows

    @staticmethod
    def _attach_outside_plan_work_reports(
        *,
        db: Session,
        rows: list[PatrolReportPdfRow],
    ) -> list[PatrolReportPdfRow]:
        """
        โหลดรายละเอียด work_report แบบ batch สำหรับงานติดตาม / มอบหมาย

        โครงสร้างข้อมูล:
        work_report -> work_report_item -> work_report_item_type
                    -> time_record_image(image_type='work_report')

        ไม่ JOIN เข้า vw_checkin_unplanned เพื่อคงหลัก 1 time_record = 1 row
        และหลีกเลี่ยง N+1 query.
        """
        time_record_ids = sorted(
            {
                row.time_record_id
                for row in rows
                if row.time_record_id is not None
            }
        )

        if not time_record_ids:
            return rows

        work_report_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="work_report",
        )
        work_item_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="work_report_item",
        )
        work_item_type_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="work_report_item_type",
        )
        image_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="time_record_image",
        )

        required_work_report_columns = {"work_report_id", "time_record_id"}
        required_work_item_columns = {
            "work_report_item_id",
            "work_report_id",
            "work_item_type_id",
            "sequence_no",
        }
        required_work_item_type_columns = {
            "work_item_type_id",
            "work_item_name",
        }

        if (
            not required_work_report_columns.issubset(work_report_columns)
            or not required_work_item_columns.issubset(work_item_columns)
            or not required_work_item_type_columns.issubset(
                work_item_type_columns
            )
        ):
            logger.warning(
                "ข้ามรายละเอียด work_report ใน PDF: โครงสร้างตารางไม่ครบ"
            )
            return rows

        params: dict[str, Any] = {}
        placeholders: list[str] = []

        for index, time_record_id in enumerate(time_record_ids):
            key = f"work_report_time_record_id_{index}"
            placeholders.append(f":{key}")
            params[key] = time_record_id

        wr_filters = [
            f"wr.time_record_id IN ({', '.join(placeholders)})"
        ]
        wri_join_filters = [
            "wri.work_report_id = wr.work_report_id"
        ]
        wit_join_filters = [
            "wit.work_item_type_id = wri.work_item_type_id"
        ]

        if "is_active" in work_report_columns:
            wr_filters.append("COALESCE(wr.is_active, 1) = 1")
        if "mark_flag" in work_report_columns:
            wr_filters.append("COALESCE(wr.mark_flag, 0) = 0")
        if "report_status" in work_report_columns:
            wr_filters.append(
                "COALESCE(NULLIF(TRIM(wr.report_status), ''), 'active') <> 'cancelled'"
            )

        if "is_active" in work_item_columns:
            wri_join_filters.append("COALESCE(wri.is_active, 1) = 1")
        if "mark_flag" in work_item_columns:
            wri_join_filters.append("COALESCE(wri.mark_flag, 0) = 0")

        if "is_active" in work_item_type_columns:
            wit_join_filters.append("COALESCE(wit.is_active, 1) = 1")
        if "mark_flag" in work_item_type_columns:
            wit_join_filters.append("COALESCE(wit.mark_flag, 0) = 0")

        additional_note_select = (
            "wr.additional_note"
            if "additional_note" in work_report_columns
            else "NULL AS additional_note"
        )
        work_item_detail_select = (
            "wri.work_item_detail"
            if "work_item_detail" in work_item_columns
            else "NULL AS work_item_detail"
        )
        work_item_code_select = (
            "wit.work_item_code"
            if "work_item_code" in work_item_type_columns
            else "NULL AS work_item_code"
        )

        required_image_columns = {
            "time_record_image_id",
            "time_record_id",
            "work_report_item_id",
            "image_type",
            "sequence_no",
            "image_path",
        }
        supports_work_report_images = required_image_columns.issubset(
            image_columns
        )

        if supports_work_report_images:
            tri_join_filters = [
                "tri.work_report_item_id = wri.work_report_item_id",
                "tri.time_record_id = wr.time_record_id",
                "tri.image_type = 'work_report'",
            ]
            if "is_active" in image_columns:
                tri_join_filters.append("COALESCE(tri.is_active, 1) = 1")
            if "mark_flag" in image_columns:
                tri_join_filters.append("COALESCE(tri.mark_flag, 0) = 0")

            image_join_sql = (
                "LEFT JOIN time_record_image tri ON "
                + " AND ".join(tri_join_filters)
            )
            image_select_sql = """
                tri.time_record_image_id,
                tri.sequence_no AS image_sequence_no,
                tri.image_path
            """.strip()
            image_order_sql = (
                "tri.sequence_no ASC, tri.time_record_image_id ASC"
            )
        else:
            image_join_sql = ""
            image_select_sql = """
                NULL AS time_record_image_id,
                NULL AS image_sequence_no,
                NULL AS image_path
            """.strip()
            image_order_sql = "wri.work_report_item_id ASC"

        statement = text(
            f"""
            SELECT
                wr.time_record_id,
                wr.work_report_id,
                {additional_note_select},
                wri.work_report_item_id,
                wri.sequence_no AS item_sequence_no,
                {work_item_detail_select},
                {work_item_code_select},
                wit.work_item_name,
                {image_select_sql}
            FROM work_report wr
            INNER JOIN work_report_item wri
                ON {' AND '.join(wri_join_filters)}
            INNER JOIN work_report_item_type wit
                ON {' AND '.join(wit_join_filters)}
            {image_join_sql}
            WHERE {' AND '.join(wr_filters)}
            ORDER BY
                wr.time_record_id ASC,
                wr.work_report_id DESC,
                wri.sequence_no ASC,
                wri.work_report_item_id ASC,
                {image_order_sql}
            """
        )

        db_rows = db.execute(statement, params).mappings().all()

        selected_report_id_by_time_record: dict[int, int] = {}
        report_data: dict[int, dict[str, Any]] = {}

        for db_row in db_rows:
            time_record_id = PatrolReportPdfService._to_positive_int(
                db_row.get("time_record_id")
            )
            work_report_id = PatrolReportPdfService._to_positive_int(
                db_row.get("work_report_id")
            )
            work_report_item_id = PatrolReportPdfService._to_positive_int(
                db_row.get("work_report_item_id")
            )

            if (
                time_record_id is None
                or work_report_id is None
                or work_report_item_id is None
            ):
                continue

            selected_report_id = selected_report_id_by_time_record.setdefault(
                time_record_id,
                work_report_id,
            )
            if work_report_id != selected_report_id:
                continue

            report_entry = report_data.setdefault(
                time_record_id,
                {
                    "additional_note": "",
                    "items": {},
                },
            )

            additional_note = PatrolReportPdfService._text(
                db_row.get("additional_note"),
                "",
            )
            if additional_note and not report_entry["additional_note"]:
                report_entry["additional_note"] = additional_note

            item_sequence_no = (
                PatrolReportPdfService._to_positive_int(
                    db_row.get("item_sequence_no")
                )
                or work_report_item_id
            )
            work_item_name = PatrolReportPdfService._text(
                db_row.get("work_item_name"),
                "-",
            )
            work_item_detail = PatrolReportPdfService._text(
                db_row.get("work_item_detail"),
                "",
            )

            work_item_code = PatrolReportPdfService._text(
                db_row.get("work_item_code"),
                "",
            )

            item_entry = report_entry["items"].setdefault(
                work_report_item_id,
                {
                    "sequence_no": item_sequence_no,
                    "work_item_name": work_item_name,
                    "work_item_detail": work_item_detail,
                    "work_item_code": work_item_code,
                    "image_paths": [],
                },
            )

            image_path = PatrolReportPdfService._text(
                db_row.get("image_path"),
                "",
            )
            if image_path and image_path not in item_entry["image_paths"]:
                item_entry["image_paths"].append(image_path)

        work_reports_by_time_record: dict[int, PatrolReportPdfWorkReport] = {}

        for time_record_id, report_entry in report_data.items():
            sorted_items = sorted(
                report_entry["items"].values(),
                key=lambda item: (
                    item["sequence_no"],
                    item["work_item_name"],
                ),
            )

            work_reports_by_time_record[time_record_id] = (
                PatrolReportPdfWorkReport(
                    additional_note=report_entry["additional_note"],
                    items=tuple(
                        PatrolReportPdfWorkItem(
                            sequence_no=item["sequence_no"],
                            work_item_name=item["work_item_name"],
                            work_item_detail=item["work_item_detail"],
                            work_item_code=item.get("work_item_code", ""),
                            image_paths=tuple(item["image_paths"]),
                        )
                        for item in sorted_items
                    ),
                )
            )

        return [
            replace(
                row,
                work_report=(
                    replace(work_report, additional_note="")
                    if row.is_supplemental and work_report is not None
                    else work_report
                ),
            )
            for row in rows
            for work_report in [work_reports_by_time_record.get(row.time_record_id)]
        ]

    @staticmethod
    def _attach_route_names(
        *,
        db: Session,
        rows: list[PatrolReportPdfRow],
    ) -> list[PatrolReportPdfRow]:
        """
        เติมชื่อเส้นทางให้แต่ละแถวจาก routes แบบ batch

        ใช้สำหรับกรณีผู้ใช้เลือก "เส้นทางทั้งหมด" ซึ่ง scope.route_name
        จะว่างตาม filter แต่หน้ารายละเอียดต้องแยกหัวข้อเป็นแต่ละเส้นทาง.
        """
        if not rows:
            return rows

        route_ids = sorted(
            {
                row.route_id
                for row in rows
                if row.route_id is not None
            }
        )

        if not route_ids:
            return rows

        params: dict[str, Any] = {}
        placeholders: list[str] = []

        for index, route_id in enumerate(route_ids):
            key = f"pdf_route_id_{index}"
            placeholders.append(f":{key}")
            params[key] = route_id

        try:
            route_rows = db.execute(
                text(
                    "SELECT route_id, route_name "
                    "FROM routes "
                    f"WHERE route_id IN ({', '.join(placeholders)})"
                ),
                params,
            ).mappings().all()
        except Exception:
            logger.exception(
                "ไม่สามารถโหลดชื่อเส้นทางสำหรับหัวรายละเอียด PDF ได้"
            )
            return rows

        route_names = {
            int(route_row["route_id"]): PatrolReportPdfService._text(
                route_row.get("route_name"),
                "",
            )
            for route_row in route_rows
            if route_row.get("route_id") is not None
        }

        return [
            replace(
                row,
                route_name=(
                    row.route_name.strip()
                    or route_names.get(row.route_id, "")
                    or (
                        f"เส้นทาง {row.route_id}"
                        if row.route_id is not None
                        else ""
                    )
                ),
            )
            for row in rows
        ]

    @staticmethod
    def _to_positive_int(value: Any) -> int | None:
        if value is None:
            return None

        try:
            parsed_value = int(value)
        except (TypeError, ValueError):
            return None

        return parsed_value if parsed_value > 0 else None

    @staticmethod
    def _resolve_shift_id(
        *,
        db: Session,
        filters: PatrolReportExportFilter,
    ) -> int | None:
        """
        หา shift_id จากค่าที่บันทึกใน Filter หรือตาราง shifts
        โดยไม่สมมติว่า 1=กลางวัน และ 2=กลางคืน.
        """

        explicit_shift_id = PatrolReportPdfService._get_filter_value(
            filters,
            "shift_id",
            "shiftId",
        )

        if explicit_shift_id is not None:
            try:
                parsed_shift_id = int(explicit_shift_id)
            except (TypeError, ValueError) as exc:
                raise PatrolReportPdfBuildError(
                    "shift_id ในเงื่อนไขรายงานไม่ถูกต้อง"
                ) from exc

            if parsed_shift_id <= 0:
                raise PatrolReportPdfBuildError(
                    "shift_id ในเงื่อนไขรายงานไม่ถูกต้อง"
                )

            return parsed_shift_id

        shift_type = str(
            PatrolReportPdfService._get_filter_value(
                filters,
                "shift_type",
                "shiftType",
            )
            or "all"
        )

        if shift_type == "all":
            return None

        if shift_type not in {"day", "night"}:
            raise PatrolReportPdfBuildError(
                f"ประเภทผลัดไม่ถูกต้อง: {shift_type}"
            )

        shift_columns = PatrolReportPdfService._get_view_columns(
            db=db,
            view_name="shifts",
        )

        if "shift_id" not in shift_columns:
            raise PatrolReportPdfBuildError(
                "ตาราง shifts ไม่มีคอลัมน์ shift_id"
            )

        match_parts: list[str] = []
        params: dict[str, Any] = {
            "shift_type": shift_type,
            "shift_name_pattern": (
                "%กลางวัน%" if shift_type == "day" else "%กลางคืน%"
            ),
        }

        for column_name in ("shift_type", "shift_code"):
            if column_name in shift_columns:
                match_parts.append(
                    f"LOWER(TRIM(CAST(`{column_name}` AS CHAR))) = :shift_type"
                )

        for column_name in ("shift_name_th", "shift_name"):
            if column_name in shift_columns:
                match_parts.append(
                    f"`{column_name}` LIKE :shift_name_pattern"
                )

        if not match_parts:
            raise PatrolReportPdfBuildError(
                "ตาราง shifts ไม่มีคอลัมน์ที่ใช้ระบุประเภทผลัด"
            )

        where_parts = ["(" + " OR ".join(match_parts) + ")"]

        if "mark_flag" in shift_columns:
            where_parts.append("COALESCE(`mark_flag`, 0) = 0")

        if "is_active" in shift_columns:
            where_parts.append("COALESCE(`is_active`, 1) = 1")

        statement = text(
            "SELECT `shift_id` FROM `shifts` "
            "WHERE " + " AND ".join(where_parts) + " "
            "ORDER BY `shift_id` ASC"
        )
        matched_shift_ids = list(
            dict.fromkeys(
                int(value)
                for value in db.execute(statement, params).scalars()
                if value is not None
            )
        )

        if not matched_shift_ids:
            shift_label = "กลางวัน" if shift_type == "day" else "กลางคืน"
            raise PatrolReportPdfBuildError(
                f"ไม่พบผลัด{shift_label}ในตาราง shifts"
            )

        if len(matched_shift_ids) > 1:
            shift_label = "กลางวัน" if shift_type == "day" else "กลางคืน"
            raise PatrolReportPdfBuildError(
                f"พบผลัด{shift_label}ที่เปิดใช้งานมากกว่า 1 รายการ"
            )

        return matched_shift_ids[0]

    @staticmethod
    def _model_value(row: Any, *names: str) -> Any:
        """อ่านค่าจาก Pydantic model ได้ทั้งชื่อ field และ alias."""
        for name in names:
            value = getattr(row, name, None)
            if value is not None:
                return value

        if hasattr(row, "model_dump"):
            dumped = row.model_dump(by_alias=True)
            for name in names:
                if dumped.get(name) is not None:
                    return dumped[name]

        return None

    @staticmethod
    def _map_report_response_to_pdf_row(
        *,
        row: Any,
        number: int,
        shift_type: str,
        include_images: bool,
    ) -> PatrolReportPdfRow:
        """แปลง PatrolReportResponse จาก service หน้าเว็บเป็นข้อมูล PDF."""

        def value(*names: str) -> Any:
            return PatrolReportPdfService._model_value(row, *names)

        check_in_datetime = value("checkInDateTime", "check_in_date_time")
        check_out_datetime = value("checkOutDateTime", "check_out_date_time")
        assignment_status = value("status")

        # ใช้ชื่อผลัดที่ service / vw_checkin_unplanned ส่งมาเป็นลำดับแรก
        # เพื่อให้ตรงกับตาราง shifts จริง และใช้การคำนวณจากเวลาเป็น fallback เท่านั้น
        shift_label = PatrolReportPdfService._text(
            value(
                "shiftLabel",
                "shift_label",
                "shiftNameTh",
                "shift_name_th",
            ),
            "",
        )
        if not shift_label:
            shift_label = PatrolReportPdfService._get_outside_plan_shift_label(
                check_in_datetime=check_in_datetime,
                shift_type=shift_type,
            )

        # เปลี่ยนเฉพาะข้อความในรายงานงานอื่น ๆ โดยไม่แก้สถานะจริงในฐานข้อมูล
        if assignment_status == "completed":
            assignment_status = "เรียบร้อย(ติดตาม/มอบหมาย)"

        mapping: dict[str, Any] = {
            "time_record_id": value("timeRecordId", "time_record_id"),
            "contract_code": value("contractCode", "contract_code"),
            "location_name": value("siteName", "site_name", "location_name"),
            "route_id": value("routeId", "route_id"),
            "shift_label": shift_label,
            "assignment_status": assignment_status,
            "reserved_by": value("reservedBy", "reserved_by"),
            "takeover_by": value("takeoverBy", "takeover_by"),
            "workday": (
                value("workday", "workDate", "work_date")
                or check_in_datetime
                or check_out_datetime
                or value("dateText", "date_text")
            ),
            "started_datetime": check_in_datetime,
            "completed_datetime": check_out_datetime,
            "employee_code": value("employeeCode", "employee_code"),
            "operator_name": value("operatorName", "operator_name"),
            "position_name": value("positionName", "position_name"),
            "contact_detail": value("contactDetail", "contact_detail"),
            "call_status": value("callStatus", "call_status"),
            "call_note": value("callNote", "call_note"),
            "call_image_urls": value(
                "callImageUrls",
                "call_image_urls",
            ) if include_images else [],
            "check_in_image_url": value(
                "checkInImageUrl",
                "check_in_image_url",
            ) if include_images else None,
            "check_out_image_url": value(
                "checkOutImageUrl",
                "check_out_image_url",
            ) if include_images else None,
        }

        return PatrolReportPdfService._map_pdf_row(
            mapping=mapping,
            number=number,
            plan_mode="outside_plan",
            include_images=include_images,
        )

    @staticmethod
    def _get_outside_plan_shift_label(
        *,
        check_in_datetime: Any,
        shift_type: str,
    ) -> str:
        """แสดงผลัดของงานนอกแผนจากเวลาเข้า ตามกติกาเดียวกับ service หลัก."""
        parsed_datetime = PatrolReportPdfService._parse_datetime(
            check_in_datetime,
        )

        if parsed_datetime is not None:
            check_in_time = parsed_datetime.time()

            if time(8, 0) <= check_in_time < time(20, 0):
                return "กลางวัน"

            return "กลางคืน"

        return {
            "day": "กลางวัน",
            "night": "กลางคืน",
        }.get(shift_type, "-")

    @staticmethod
    def _get_view_columns(
        *,
        db: Session,
        view_name: str | None = None,
    ) -> set[str]:
        """
        อ่าน column ที่มีจริงใน view เพื่อรองรับ view ที่มี optional columns
        เช่น contact_detail, call_status, images_checkin_1.
        """

        selected_view_name = view_name or PatrolReportPdfService.VIEW_NAME

        statement = text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = DATABASE()
              AND table_name = :table_name
            """
        )

        return {
            str(column_name).strip().lower()
            for column_name in db.execute(
                statement,
                {"table_name": selected_view_name},
            ).scalars()
            if str(column_name).strip()
        }

    @staticmethod
    def _build_report_query(
        *,
        filters: PatrolReportExportFilter,
        available_columns: set[str],
        include_images: bool = True,
    ) -> tuple[str, dict[str, Any]]:
        """
        สร้าง SQL จาก column ที่ผ่าน allow-list เท่านั้น
        จึงไม่เอาชื่อ column จาก input ของผู้ใช้ไปต่อ SQL โดยตรง.
        """

        where_parts: list[str] = []
        params: dict[str, Any] = {}

        def has_column(name: str) -> bool:
            return name.lower() in available_columns

        # Exclude cancelled planned assignments without hiding historical visits.
        if has_column("assignment_status"):
            where_parts.append("COALESCE(`assignment_status`, '') <> 'cancelled'")

        cross_day_columns = {
            "assignment_id",
            "parent_assignment_id",
            "schedule_rule_run_id",
            "recheck_reason",
            "assignment_started_at",
            "assignment_completed_at",
        }
        supports_cross_day = cross_day_columns.issubset(
            available_columns,
        )

        def add_equals(
            *,
            column_name: str,
            param_name: str,
            value: Any,
        ) -> None:
            if value is None:
                return

            if isinstance(value, str) and not value.strip():
                return

            if not has_column(column_name):
                raise PatrolReportPdfBuildError(
                    f"view {PatrolReportPdfService.VIEW_NAME} "
                    f"ไม่มีคอลัมน์ {column_name} สำหรับกรองรายงาน"
                )

            where_parts.append(f"`{column_name}` = :{param_name}")
            params[param_name] = value.strip() if isinstance(value, str) else value

        def get_filter(name: str, default: Any = None) -> Any:
            return getattr(filters, name, default)

        start_date = (
            get_filter("workday_start")
            or get_filter("workdayStart")
            or get_filter("start_date")
            or get_filter("startDate")
        )
        end_date = (
            get_filter("workday_end")
            or get_filter("workdayEnd")
            or get_filter("end_date")
            or get_filter("endDate")
        )

        # vw_checkin_report.work_date เป็นข้อความสำหรับแสดงผลจาก DATE_FORMAT(...)
        # แต่ workday เป็น DATE จริงและเป็น column ที่หน้า Patrol Report ใช้กรอง.
        # จึงห้ามใช้ work_date เปรียบเทียบกับวันที่จาก filter.
        if not has_column("workday"):
            raise PatrolReportPdfBuildError(
                f"view {PatrolReportPdfService.VIEW_NAME} ไม่มีคอลัมน์ workday"
            )

        if start_date and end_date and supports_cross_day:
            where_parts.append(
                """
                (
                    `workday` BETWEEN :workday_start AND :workday_end
                    OR (
                        `workday` < :workday_start
                        AND `schedule_rule_run_id` IS NOT NULL
                        AND (
                            (
                                `assignment_status` = 'in_progress'
                                AND `assignment_started_at` IS NOT NULL
                                AND `assignment_completed_at` IS NULL
                            )
                            OR (
                                `assignment_status` = 'pending'
                                AND `parent_assignment_id` IS NOT NULL
                                AND NULLIF(
                                    TRIM(`recheck_reason`),
                                    ''
                                ) IS NULL
                                AND `assignment_started_at` IS NULL
                                AND `assignment_completed_at` IS NULL
                            )
                        )
                    )
                )
                """.strip()
            )
            params["workday_start"] = start_date
            params["workday_end"] = end_date
        else:
            if start_date:
                where_parts.append("`workday` >= :workday_start")
                params["workday_start"] = start_date

            if end_date:
                where_parts.append("`workday` <= :workday_end")
                params["workday_end"] = end_date

        add_equals(
            column_name="department_id",
            param_name="department_id",
            value=get_filter("department_id") or get_filter("departmentId"),
        )
        add_equals(
            column_name="division_id",
            param_name="division_id",
            value=get_filter("division_id") or get_filter("divisionId"),
        )
        add_equals(
            column_name="route_id",
            param_name="route_id",
            value=get_filter("route_id") or get_filter("routeId"),
        )
        add_equals(
            column_name="location_id",
            param_name="location_id",
            value=get_filter("location_id") or get_filter("locationId"),
        )
        employee_code = (
            get_filter("employee_code")
            or get_filter("employeeCode")
        )
        if employee_code is not None and str(employee_code).strip():
            if not has_column("employee_code"):
                raise PatrolReportPdfBuildError(
                    f"view {PatrolReportPdfService.VIEW_NAME} "
                    "ไม่มีคอลัมน์ employee_code สำหรับกรองรายงาน"
                )

            # Match the Patrol Report web filter for call-only assignments.
            # Use the exact call ID from the view, or the latest active call
            # if no ID is available. Never match an older call by its author.
            outer_view = f"`{PatrolReportPdfService.VIEW_NAME}`"
            employee_code_expr = f"{outer_view}.`employee_code`"
            if has_column("call_status") and (
                has_column("assignment_call_id") or has_column("assignment_id")
            ):
                call_id_expr = (
                    f"{outer_view}.`assignment_call_id`"
                    if has_column("assignment_call_id") else "NULL"
                )
                if has_column("assignment_id"):
                    call_id_expr = f"""COALESCE({call_id_expr}, (
                        SELECT latest_call.assignment_call_id
                        FROM checkpoint_assignment_call latest_call
                        WHERE latest_call.assignment_id = {outer_view}.`assignment_id`
                          AND latest_call.is_active = 1
                          AND latest_call.mark_flag = 0
                        ORDER BY latest_call.assignment_call_id DESC
                        LIMIT 1
                    ))"""
                no_time_record = (
                    f"{outer_view}.`time_record_id` IS NULL"
                    if has_column("time_record_id")
                    else f"NULLIF(TRIM({employee_code_expr}), '') IS NULL"
                )
                employee_code_expr = f"""COALESCE((
                    SELECT NULLIF(TRIM(call_recorder.created_by), '')
                    FROM checkpoint_assignment_call call_recorder
                    WHERE call_recorder.assignment_call_id = {call_id_expr}
                      AND call_recorder.is_active = 1
                      AND call_recorder.mark_flag = 0
                      AND {outer_view}.`call_status` IN (1, 2, 3)
                      AND ({no_time_record})
                ), {employee_code_expr})"""

            if has_column("assignment_status") and has_column("takeover_by"):
                where_parts.append(
                    f"""
                    (
                        {employee_code_expr} = :employee_code
                        OR (
                            `assignment_status` = 'pending'
                            AND `takeover_by` = :employee_code
                        )
                    )
                    """.strip()
                )
            else:
                where_parts.append(f"{employee_code_expr} = :employee_code")
            params["employee_code"] = str(employee_code).strip()

        shift_type = (
            get_filter("shift_type")
            or get_filter("shiftType")
            or "all"
        )
        shift_id = get_filter("shift_id") or get_filter("shiftId")

        if shift_id is not None:
            add_equals(
                column_name="shift_id",
                param_name="shift_id",
                value=shift_id,
            )
        elif shift_type in {"day", "night"}:
            if not has_column("shift_name_th"):
                raise PatrolReportPdfBuildError(
                    f"view {PatrolReportPdfService.VIEW_NAME} "
                    "ไม่มีคอลัมน์ shift_name_th สำหรับกรองผลัด"
                )

            # ไม่ hardcode shift_id เพราะแต่ละฐานข้อมูลอาจใช้ ID ไม่เหมือนกัน.
            where_parts.append("`shift_name_th` LIKE :shift_name_pattern")
            params["shift_name_pattern"] = (
                "%กลางวัน%" if shift_type == "day" else "%กลางคืน%"
            )

        selected_status = get_filter("status") or "all"
        if selected_status != "all":
            if selected_status == "completed_call":
                if not has_column("call_status"):
                    raise PatrolReportPdfBuildError(
                        f"view {PatrolReportPdfService.VIEW_NAME} "
                        "ไม่มีคอลัมน์ call_status สำหรับกรองสถานะโทร"
                    )

                where_parts.append("`call_status` IS NOT NULL")
            elif selected_status == "pending_takeover":
                required_takeover_columns = {
                    "assignment_status",
                    "parent_assignment_id",
                    "schedule_rule_run_id",
                    "recheck_reason",
                    "takeover_by",
                    "assignment_started_at",
                    "assignment_completed_at",
                }

                if not required_takeover_columns.issubset(
                    available_columns,
                ):
                    raise PatrolReportPdfBuildError(
                        f"view {PatrolReportPdfService.VIEW_NAME} "
                        "ไม่มีคอลัมน์สำหรับกรองสถานะผู้ตรวจ"
                    )

                where_parts.append(
                    """
                    `assignment_status` = 'pending'
                    AND `parent_assignment_id` IS NOT NULL
                    AND `schedule_rule_run_id` IS NOT NULL
                    AND NULLIF(TRIM(`recheck_reason`), '') IS NULL
                    AND `assignment_started_at` IS NULL
                    AND `assignment_completed_at` IS NULL
                    AND NULLIF(TRIM(`takeover_by`), '') IS NOT NULL
                    """.strip()
                )
            elif selected_status == "pending_reserved":
                required_reserved_columns = {
                    "assignment_status",
                    "reserved_by",
                }

                if not required_reserved_columns.issubset(
                    available_columns,
                ):
                    raise PatrolReportPdfBuildError(
                        f"view {PatrolReportPdfService.VIEW_NAME} "
                        "ไม่มีคอลัมน์สำหรับกรองสถานะผู้จอง"
                    )

                where_parts.append(
                    """
                    `assignment_status` = 'pending'
                    AND NULLIF(TRIM(`reserved_by`), '') IS NOT NULL
                    """.strip()
                )
            else:
                if not has_column("assignment_status"):
                    raise PatrolReportPdfBuildError(
                        f"view {PatrolReportPdfService.VIEW_NAME} "
                        "ไม่มีคอลัมน์ assignment_status สำหรับกรองสถานะ"
                    )

                where_parts.append("`assignment_status` = :assignment_status")
                params["assignment_status"] = selected_status

        reservation_status = (
            get_filter("reservation_status")
            or get_filter("reservationStatus")
            or "all"
        )
        if (
            selected_status == "pending"
            and reservation_status != "all"
        ):
            if not has_column("reserved_by"):
                raise PatrolReportPdfBuildError(
                    f"view {PatrolReportPdfService.VIEW_NAME} "
                    "ไม่มีคอลัมน์ reserved_by สำหรับกรองการจอง"
                )

            reserved_expression = (
                "NULLIF(TRIM(CAST(`reserved_by` AS CHAR)), '')"
            )
            if reservation_status == "reserved":
                where_parts.append(f"{reserved_expression} IS NOT NULL")
            elif reservation_status == "unreserved":
                where_parts.append(f"{reserved_expression} IS NULL")

        # ไฟล์นี้ใช้กับ vw_checkin_report ซึ่งเป็นข้อมูลตามแผนอยู่แล้ว.
        # ห้ามตีความ planned/outside_plan จาก plan_day เพราะหน้า Patrol Report
        # ไม่ได้ใช้เงื่อนไขนี้ และจะทำให้ PDF ได้ข้อมูลไม่ตรงกับหน้าจอ.
        # กรณีนอกแผนควรใช้ vw_checkin_unplanned ใน service แยกต่างหาก.

        keyword = str(get_filter("keyword") or "").strip()
        if keyword:
            keyword_columns = [
                column
                for column in ("contract_code", "location_name", "site_name")
                if has_column(column)
            ]

            if not keyword_columns:
                raise PatrolReportPdfBuildError(
                    f"view {PatrolReportPdfService.VIEW_NAME} "
                    "ไม่มีคอลัมน์สำหรับค้นหาด้วยคำสำคัญ"
                )

            keyword_conditions = [
                f"`{column}` LIKE :keyword"
                for column in keyword_columns
            ]
            where_parts.append(
                "(" + " OR ".join(keyword_conditions) + ")"
            )
            params["keyword"] = f"%{keyword}%"

        select_columns = PatrolReportPdfService._get_report_select_columns(
            available_columns=available_columns,
            include_images=include_images,
        )
        select_clause = ", ".join(
            f"`{column_name}`"
            for column_name in select_columns
        )
        sql = (
            f"SELECT {select_clause} "
            f"FROM `{PatrolReportPdfService.VIEW_NAME}`"
        )

        if where_parts:
            sql += " WHERE " + " AND ".join(where_parts)

        # ใช้ลำดับข้อมูลเริ่มต้นเหมือน Backend ของหน้า PatrolReport
        # สำหรับกรณีสถานะและเวลาเข้าเท่ากัน (Python sort แบบ stable)
        order_parts: list[str] = []

        if has_column("workday"):
            order_parts.append("`workday` DESC")

        if has_column("shift_id"):
            order_parts.append("`shift_id` ASC")

        if has_column("assignment_status"):
            order_parts.append(
                "CASE `assignment_status` "
                "WHEN 'in_progress' THEN 1 "
                "WHEN 'completed' THEN 2 "
                "WHEN 'pending' THEN 3 "
                "ELSE 9 END ASC"
            )

        started_column = (
            "started_datetime" if has_column("started_datetime")
            else "started_at" if has_column("started_at")
            else None
        )
        if started_column is not None:
            started_sql = f"`{started_column}`"
            order_parts.append(
                f"CASE WHEN {started_sql} IS NULL "
                f"OR TRIM(CAST({started_sql} AS CHAR)) IN ('', '-') "
                "THEN 1 ELSE 0 END ASC"
            )
            order_parts.append(f"{started_sql} ASC")

        for column in (
            "division_id", "route_id", "contract_code", "location_name"
        ):
            if has_column(column):
                order_parts.append(f"`{column}` ASC")

        if order_parts:
            sql += " ORDER BY " + ", ".join(order_parts)

        return sql, params

    @staticmethod
    def _get_report_select_columns(
        *,
        available_columns: set[str],
        include_images: bool,
    ) -> list[str]:
        """
        เลือกเฉพาะคอลัมน์ที่ใช้สร้าง PDF

        เมื่อไม่แนบรูป จะไม่ดึงคอลัมน์รูปหรือ Base64 จาก MySQL เพื่อลด RAM
        ของ Worker และลดข้อมูลที่ต้องส่งจากฐานข้อมูล.
        """
        base_columns = (
            "time_record_id",
            "workday",
            "work_date",
            "started_datetime",
            "completed_datetime",
            "check_in_date_time",
            "check_in_datetime",
            "check_out_date_time",
            "check_out_datetime",
            "contract_code",
            "location_name",
            "site_name",
            "department_name",
            "department_name_th",
            "department_label",
            "division_name",
            "division_name_th",
            "division_label",
            "route_id",
            "route_name",
            "route_name_th",
            "route_label",
            "shift_id",
            "shift_name_th",
            "shift_label",
            "assignment_status",
            "status",
            "call_status",
            "reserved_by",
            "assignment_id",
            "assignment_call_id",
            "parent_assignment_id",
            "schedule_rule_run_id",
            "recheck_reason",
            "takeover_by",
            "assignment_started_at",
            "assignment_completed_at",
            "employee_code",
            "first_name",
            "last_name",
            "operator_name",
            "employee_name",
            "position_name",
            "contact_detail",
            "call_note",
        )
        image_columns = (
            "images_checkin_1",
            "images_checkin_2",
            "images_checkin_3",
            "images_checkout_1",
            "images_checkout_2",
            "images_checkout_3",
            "check_in_image_url",
            "checkin_image_url",
            "check_out_image_url",
            "checkout_image_url",
            "check_in_picture",
            "checkin_picture",
            "check_out_picture",
            "checkout_picture",
            "first_in_picture",
            "last_out_picture",
        )

        requested_columns = (
            base_columns + image_columns
            if include_images
            else base_columns
        )
        selected_columns = [
            column_name
            for column_name in requested_columns
            if column_name in available_columns
        ]

        if not selected_columns:
            raise PatrolReportPdfBuildError(
                f"view {PatrolReportPdfService.VIEW_NAME} "
                "ไม่มีคอลัมน์ที่ใช้สร้างรายงาน"
            )

        return selected_columns

    @staticmethod
    def _fetch_scope_names(
        *,
        db: Session,
        filters: PatrolReportExportFilter,
    ) -> PatrolReportPdfScope:
        """
        อ่านชื่อ ภาค / เขต / เส้นทาง จาก master table
        เพื่อไม่ให้หัวรายงาน PDF แสดงเป็นรหัส ID.

        ถ้า filter ไม่ได้เลือกค่าใด จะปล่อยว่างไว้และไม่แสดงขอบเขตนั้นในหัวรายงาน.
        ถ้า query ชื่อไม่สำเร็จ จะไม่ทำให้การสร้าง PDF ล้มเหลว;
        ระบบจะแสดง "ไม่พบชื่อ" แทน โดยดูรายละเอียดใน worker log ได้.
        """

        def get_filter_id(*names: str) -> int | None:
            raw_value = PatrolReportPdfService._get_filter_value(filters, *names)
            if raw_value is None:
                return None

            try:
                numeric_value = int(raw_value)
            except (TypeError, ValueError):
                return None

            return numeric_value if numeric_value > 0 else None

        def fetch_name(
            *,
            sql: str,
            value: int | None,
            scope_name: str,
        ) -> str:
            if value is None:
                return ""

            try:
                result = db.execute(text(sql), {"scope_id": value}).scalar()
            except Exception:
                logger.exception(
                    "ไม่สามารถอ่านชื่อ%sสำหรับหัวรายงาน PDF: id=%s",
                    scope_name,
                    value,
                )
                return ""

            return PatrolReportPdfService._text(result, "")

        department_id = get_filter_id("department_id", "departmentId")
        division_id = get_filter_id("division_id", "divisionId")
        route_id = get_filter_id("route_id", "routeId")

        return PatrolReportPdfScope(
            department_name=fetch_name(
                sql=(
                    "SELECT department_name FROM departments "
                    "WHERE department_id = :scope_id LIMIT 1"
                ),
                value=department_id,
                scope_name="ภาค",
            ),
            division_name=fetch_name(
                sql=(
                    "SELECT division_name FROM divisions "
                    "WHERE division_id = :scope_id LIMIT 1"
                ),
                value=division_id,
                scope_name="เขต",
            ),
            route_name=fetch_name(
                sql=(
                    "SELECT route_name FROM routes "
                    "WHERE route_id = :scope_id LIMIT 1"
                ),
                value=route_id,
                scope_name="เส้นทาง",
            ),
        )

    @staticmethod
    def _map_pdf_row(
        *,
        mapping: Mapping[str, Any],
        number: int,
        plan_mode: PatrolReportPlanMode,
        include_images: bool = True,
    ) -> PatrolReportPdfRow:
        row = {
            str(key).lower(): value
            for key, value in mapping.items()
        }

        contract_code = PatrolReportPdfService._text(
            row.get("contract_code"),
            "-",
        )
        location_name = PatrolReportPdfService._text(
            row.get("location_name") or row.get("site_name"),
            "-",
        )
        department_name = PatrolReportPdfService._text(
            row.get("department_name")
            or row.get("department_name_th")
            or row.get("department_label"),
            "",
        )
        division_name = PatrolReportPdfService._text(
            row.get("division_name")
            or row.get("division_name_th")
            or row.get("division_label"),
            "",
        )
        route_name = PatrolReportPdfService._text(
            row.get("route_name")
            or row.get("route_name_th")
            or row.get("route_label"),
            "",
        )
        shift_label = PatrolReportPdfService._text(
            row.get("shift_name_th") or row.get("shift_label"),
            "-",
        )

        assignment_status = PatrolReportPdfService._text(
            row.get("assignment_status") or row.get("status"),
            "pending",
        )
        call_status = row.get("call_status")
        reserved_by = PatrolReportPdfService._text(
            row.get("reserved_by"),
            "",
        )
        takeover_by = PatrolReportPdfService._text(
            row.get("takeover_by"),
            "",
        )
        recheck_reason = PatrolReportPdfService._text(
            row.get("recheck_reason"),
            "",
        )
        is_takeover_pending = (
            assignment_status == "pending"
            and PatrolReportPdfService._to_positive_int(
                row.get("parent_assignment_id")
            )
            is not None
            and PatrolReportPdfService._to_positive_int(
                row.get("schedule_rule_run_id")
            )
            is not None
            and not recheck_reason
            and PatrolReportPdfService._parse_datetime(
                row.get("assignment_started_at")
            )
            is None
            and PatrolReportPdfService._parse_datetime(
                row.get("assignment_completed_at")
            )
            is None
        )

        if call_status is not None and str(call_status).strip():
            display_status = "ตรวจแล้ว(โทร)"
        elif is_takeover_pending and takeover_by:
            display_status = (
                "รอดำเนินการเข้าตรวจ\n"
                f"โดยผู้ตรวจ: {takeover_by}"
            )
        elif assignment_status == "pending" and reserved_by:
            display_status = (
                "รอดำเนินการเข้าตรวจ\n"
                f"โดยผู้จอง: {reserved_by}"
            )
        else:
            display_status = PatrolReportPdfService._status_label(
                assignment_status,
            )

        plan_date = row.get("workday") or row.get("work_date") or row.get("date_text")

        employee_code = PatrolReportPdfService._text(
            row.get("employee_code"),
            "",
        )
        first_name = PatrolReportPdfService._text(row.get("first_name"), "")
        last_name = PatrolReportPdfService._text(row.get("last_name"), "")
        full_name = " ".join(
            part
            for part in (first_name, last_name)
            if part
        ).strip()
        operator_name = (
            full_name
            or PatrolReportPdfService._text(
                row.get("operator_name")
                or row.get("employee_name")
                or row.get("position_name"),
                "",
            )
        )

        operator_text = "-"

        if employee_code and operator_name:
            operator_text = f"{employee_code} - {operator_name}"
        elif employee_code:
            operator_text = employee_code
        elif operator_name:
            operator_text = operator_name

        raw_check_in_datetime = (
            row.get("started_datetime")
            or row.get("check_in_date_time")
            or row.get("check_in_datetime")
            or row.get("started_at")
        )
        raw_check_out_datetime = (
            row.get("completed_datetime")
            or row.get("check_out_date_time")
            or row.get("check_out_datetime")
            or row.get("completed_at")
        )
        parsed_workday = PatrolReportPdfService._parse_datetime(plan_date)

        return PatrolReportPdfRow(
            number=number,
            plan_mode=plan_mode,
            time_record_id=PatrolReportPdfService._to_positive_int(
                row.get("time_record_id")
            ),
            workday=(
                parsed_workday.date() if parsed_workday is not None else None
            ),
            check_in_datetime=PatrolReportPdfService._parse_datetime(
                raw_check_in_datetime,
            ),
            check_out_datetime=PatrolReportPdfService._parse_datetime(
                raw_check_out_datetime,
            ),
            contract_code=contract_code,
            location_name=location_name,
            department_name=department_name,
            division_name=division_name,
            route_id=PatrolReportPdfService._to_positive_int(
                row.get("route_id")
            ),
            route_name=route_name,
            shift_label=shift_label,
            display_status=display_status,
            plan_date_text=PatrolReportPdfService._format_thai_date(plan_date),
            check_in_text=PatrolReportPdfService._format_thai_datetime(
                raw_check_in_datetime
            ),
            check_out_text=PatrolReportPdfService._format_thai_datetime(
                raw_check_out_datetime
            ),
            operator_text=operator_text,
            contact_detail=PatrolReportPdfService._text(
                row.get("contact_detail"),
                "-",
            ),
            call_status=(
                parsed_call_status
                if (
                    parsed_call_status := PatrolReportPdfService._to_positive_int(
                        row.get("call_status")
                    )
                )
                in {1, 2, 3}
                else None
            ),
            call_note=PatrolReportPdfService._text(
                row.get("call_note"),
                "-",
            ),
            check_in_image=(
                PatrolReportPdfService._first_image_value(
                    row,
                    (
                        # path จาก time_record_image มาก่อน Base64 เดิม
                        "checkin_image_url",
                        "check_in_image_url",
                        "images_checkin_1",
                        "images_checkin_2",
                        "images_checkin_3",
                        "check_in_picture",
                        "checkin_picture",
                        "first_in_picture",
                    ),
                )
                if include_images
                else None
            ),
            check_out_image=(
                PatrolReportPdfService._first_image_value(
                    row,
                    (
                        # path จาก time_record_image มาก่อน Base64 เดิม
                        "checkout_image_url",
                        "check_out_image_url",
                        "images_checkout_1",
                        "images_checkout_2",
                        "images_checkout_3",
                        "check_out_picture",
                        "checkout_picture",
                        "last_out_picture",
                    ),
                )
                if include_images
                else None
            ),
            call_image_paths=(
                tuple(
                    image_path
                    for value in (row.get("call_image_urls") or ())
                    if (
                        image_path := PatrolReportPdfService._text(value, "")
                    )
                )
                if include_images
                else ()
            ),
        )

    @staticmethod
    def _build_story(
        *,
        planned_rows: list[PatrolReportPdfRow],
        outside_plan_rows: list[PatrolReportPdfRow],
        filters: PatrolReportExportFilter,
        scope: PatrolReportPdfScope,
        include_images: bool,
        progress_callback: ProgressCallback | None,
        is_cancelled: CancelledCallback | None,
    ) -> list[Any]:
        """รวมทุกประเภทงานและเรียงตามสถานะ/เวลาเข้าเหมือนหน้า PatrolReport."""
        selected_modes = PatrolReportPdfService._get_selected_plan_modes(filters)
        total_rows = len(planned_rows) + len(outside_plan_rows)
        progress_offset = 0
        story: list[Any] = []

        sections: list[
            tuple[
                PatrolReportPlanMode,
                str,
                list[PatrolReportPdfRow],
            ]
        ] = []

        if "planned" in selected_modes:
            sections.append(
                (
                    "planned",
                    "รายงาน-การเข้าตรวจหน่วยงานตามแผน",
                    planned_rows,
                )
            )

        if "outside_plan" in selected_modes:
            sections.append(
                (
                    "outside_plan",
                    "รายงาน - งานอื่น ๆ (ติดตาม / มอบหมาย)",
                    outside_plan_rows,
                )
            )

        numbered_sections: list[
            tuple[
                PatrolReportPlanMode,
                str,
                list[PatrolReportPdfRow],
            ]
        ] = []

        if not sections:
            return story

        # รวมข้อมูลตามแผนและงานอื่น ๆ ก่อน แล้วเรียงตามสถานะและเวลาเข้า
        # โดยใช้กติกาเดียวกับ Frontend PatrolReport/index.tsx
        merged_rows = [
            row
            for _, _, rows in sections
            for row in rows
        ]

        merged_rows.sort(
            key=PatrolReportPdfService._combined_report_sort_key,
        )

        combined_rows = [
            replace(row, number=index)
            for index, row in enumerate(merged_rows, start=1)
        ]

        # เก็บกลุ่มตามประเภทไว้สำหรับข้อมูลหัวรายงาน ส่วนหน้ารายละเอียดรูปภาพ
        # จะใช้ combined_rows เพื่อเรียงลำดับเดียวกับตารางสรุป.
        for plan_mode, section_title, _ in sections:
            numbered_sections.append(
                (
                    plan_mode,
                    section_title,
                    [
                        row
                        for row in combined_rows
                        if row.plan_mode == plan_mode
                    ],
                )
            )

        is_combined_report = len(numbered_sections) > 1

        first_plan_mode, first_section_title, _ = numbered_sections[0]

        story.extend(
            PatrolReportPdfService._build_report_section_story(
                rows=combined_rows,
                plan_mode=first_plan_mode,
                section_title=(
                    "รายงานการเข้าตรวจหน่วยงาน"
                    if is_combined_report
                    else first_section_title
                ),
                filters=filters,
                scope=scope,
                include_images=include_images,
                progress_offset=progress_offset,
                progress_total=total_rows,
                progress_callback=progress_callback,
                is_cancelled=is_cancelled,
                combined_sections=(
                    numbered_sections
                    if is_combined_report
                    else None
                ),
            )
        )

        return story

    @staticmethod
    def _combined_report_sort_key(
        row: PatrolReportPdfRow,
    ) -> tuple[Any, ...]:
        """เรียงเหมือน PatrolReport/index.tsx: สถานะ -> เวลาเข้าจริง -> ลำดับเดิม."""

        display_status = row.display_status.strip()
        if (
            display_status in {"ตรวจแล้ว", "ตรวจแล้ว(โทร)"}
            or display_status.startswith("เรียบร้อย(ติดตาม/มอบหมาย)")
        ):
            status_order = 1
        elif display_status == "อยู่ระหว่างการเข้าตรวจ":
            status_order = 2
        elif display_status.startswith("รอดำเนินการเข้าตรวจ"):
            if "โดยผู้ตรวจ:" in display_status:
                status_order = 3
            elif "โดยผู้จอง:" in display_status:
                status_order = 4
            else:
                status_order = 5
        else:
            status_order = 99

        check_in_datetime = PatrolReportPdfService._normalize_sort_datetime(
            row.check_in_datetime,
        )

        # list.sort() เป็น stable sort: เมื่อสถานะและเวลาเท่ากัน
        # จะรักษาลำดับเดิมที่มาจาก Backend/SQL เช่นเดียวกับ originalIndex ใน TS
        return (
            status_order,
            check_in_datetime is None,
            check_in_datetime or datetime.max,
        )

    @staticmethod
    def _normalize_sort_datetime(value: datetime | None) -> datetime | None:
        """ทำ datetime ให้เปรียบเทียบกันได้ทั้งค่าที่มีและไม่มี timezone."""
        if value is None:
            return None

        if value.tzinfo is not None:
            return value.replace(tzinfo=None)

        return value

    @staticmethod
    def _build_report_section_story(
        *,
        rows: list[PatrolReportPdfRow],
        plan_mode: PatrolReportPlanMode,
        section_title: str,
        filters: PatrolReportExportFilter,
        scope: PatrolReportPdfScope,
        include_images: bool,
        progress_offset: int,
        progress_total: int,
        progress_callback: ProgressCallback | None,
        is_cancelled: CancelledCallback | None,
        combined_sections: list[
            tuple[
                PatrolReportPlanMode,
                str,
                list[PatrolReportPdfRow],
            ]
        ] | None = None,
    ) -> list[Any]:
        styles = PatrolReportPdfService._make_styles()

        story: list[Any] = []

        # ส่วนหัวรายงาน: โลโก้กึ่งกลาง + ชื่อรายงาน + ขอบเขต ภาค/เขต/เส้นทาง
        # หากยังไม่ได้วางไฟล์โลโก้ จะข้ามเฉพาะรูปโลโก้ แต่สร้าง PDF ต่อได้ตามปกติ.
        logo = PatrolReportPdfService._get_logo_image()
        if logo is not None:
            story.append(logo)
            story.append(Spacer(1, 1.5 * mm))

        story.append(
            Paragraph(
                html.escape(section_title),
                styles["title"],
            )
        )
        story.append(
            Paragraph(
                PatrolReportPdfService._format_scope_summary(
                    rows=rows,
                    filters=filters,
                    scope=scope,
                ),
                styles["scope"],
            )
        )
        story.append(Spacer(1, 2 * mm))

        # A4 แนวตั้ง: แยกเงื่อนไขและเวลาที่ออกรายงานคนละบรรทัด
        # เพื่อไม่บีบข้อความยาวจนอ่านยาก
        header_info_table = Table(
            [
                [
                    Paragraph(
                        PatrolReportPdfService._format_selected_filters(
                            filters,
                            plan_mode=(
                                None
                                if combined_sections
                                else plan_mode
                            ),
                        ),
                        styles["filter_left"],
                    )
                ],
                [
                    Paragraph(
                        (
                            "เวลาที่ออกรายงาน: "
                            f"{html.escape(PatrolReportPdfService._format_thai_datetime(datetime.now()))}"
                        ),
                        styles["generated_at_right"],
                    )
                ],
            ],
            colWidths=[194 * mm],
            hAlign="LEFT",
        )
        header_info_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        story.append(header_info_table)
        story.append(Spacer(1, 4 * mm))

        if not rows:
            story.append(
                Paragraph(
                    "ไม่พบข้อมูลรายงานในส่วนนี้ตามเงื่อนไขที่เลือก",
                    styles["cell_center"],
                )
            )
            return story

        table_header = [
            "ลำดับ",
            "รหัสสัญญา",
            "ชื่อจุดรักษาการณ์",
            "ผลัด",
            "สถานะ",
            (
                "วันที่ตามแผน / วันที่ปฏิบัติงาน"
                if combined_sections
                else (
                    "ตารางแผนงาน"
                    if plan_mode == "planned"
                    else "วันที่ปฏิบัติงาน"
                )
            ),
            "วันเวลาเข้า",
            "วันเวลาออก",
            "ผู้ดำเนินการ",
        ]

        table_data: list[list[Any]] = [
            [
                Paragraph(html.escape(header), styles["header_cell"])
                for header in table_header
            ]
        ]

        processed_rows = 0

        for row in rows:
            PatrolReportPdfService._raise_if_cancelled(is_cancelled)

            # แสดงทั้งข้อมูลตามแผนและงานอื่น ๆ ในตารางเดียวตามลำดับเวลาเข้า.
            table_data.append(
                [
                    Paragraph(str(row.number), styles["cell_center"]),
                    Paragraph(html.escape(row.contract_code), styles["cell"]),
                    Paragraph(
                        PatrolReportPdfService._wrap_thai_pdf_text(
                            row.location_name,
                            max_width=(
                                PatrolReportPdfService.LOCATION_NAME_COLUMN_WIDTH
                                - PatrolReportPdfService.TABLE_CELL_HORIZONTAL_PADDING
                            ),
                            font_name=PatrolReportPdfService.FONT_REGULAR_NAME,
                            font_size=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                        ),
                        styles["cell"],
                    ),
                    Paragraph(
                        html.escape(row.shift_label),
                        styles["cell_center"],
                    ),
                    Paragraph(
                        html.escape(row.display_status).replace("\n", "<br/>"),
                        PatrolReportPdfService._get_status_badge_style(
                            display_status=row.display_status,
                            styles=styles,
                        ),
                    ),
                    Paragraph(
                        html.escape(row.plan_date_text),
                        styles["cell_center"],
                    ),
                    Paragraph(
                        html.escape(row.check_in_text),
                        styles["cell_center"],
                    ),
                    Paragraph(
                        html.escape(row.check_out_text),
                        styles["cell_center"],
                    ),
                    Paragraph(
                        html.escape(row.operator_text),
                        styles["operator_cell"],
                    ),
                ]
            )

            processed_rows += 1
            if progress_callback:
                completed_rows = progress_offset + processed_rows
                # สงวนขั้นสุดท้ายไว้ให้ document.build() เขียน PDF เสร็จก่อน
                # โดยเฉพาะรายงานที่แนบรูปซึ่งอาจใช้เวลาหลังสร้างตารางอีกมาก.
                reported_rows = min(
                    completed_rows,
                    max(progress_total - 1, 0),
                )
                progress_callback(
                    reported_rows,
                    progress_total,
                )

        main_table = Table(
            table_data,
            # A4 แนวตั้ง: กว้างใช้งาน 194 mm (margin ซ้าย/ขวา 8 mm)
            # ตัดคอลัมน์ "รายละเอียดการติดต่อ" และ "หมายเหตุ" ออกจากตารางสรุป
            # แล้วกระจายพื้นที่ให้คอลัมน์หลักอ่านง่ายขึ้น
            colWidths=[
                7 * mm,   # ลำดับ
                14 * mm,  # รหัสสัญญา
                34 * mm,  # ชื่อจุดรักษาการณ์
                11 * mm,  # ผลัด
                27 * mm,  # สถานะ
                22 * mm,  # วันที่ตามแผน / วันที่ปฏิบัติงาน
                23 * mm,  # วันเวลาเข้า
                23 * mm,  # วันเวลาออก
                33 * mm,  # ผู้ดำเนินการ
            ],
            repeatRows=1,
            hAlign="LEFT",
        )
        main_table.setStyle(
            TableStyle(
                [
                    # หัวตารางสีเทา ตัวอักษรสีดำ
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9D9D9")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),

                    # ตารางข้อมูลสีขาวทุกแถว
                    ("BACKGROUND", (0, 1), (-1, -1), colors.white),

                    # ลำดับ + ผลัดถึงวันเวลาออก จัดกึ่งกลาง
                    ("ALIGN", (0, 0), (0, -1), "CENTER"),
                    ("ALIGN", (3, 0), (7, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),

                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BFC5CC")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )

        story.append(main_table)

        if include_images or any(
            row.planned_work_report is not None
            for row in rows
        ):
            detail_rows = [
                row
                for row in rows
                if (
                    (include_images and row.check_in_image)
                    or (include_images and row.check_out_image)
                    or (include_images and row.call_status is not None)
                    or (
                        include_images
                        and row.plan_mode == "outside_plan"
                        and row.work_report is not None
                        and bool(row.work_report.items)
                    )
                    or (
                        row.planned_work_report is not None
                    )
                )
            ]

            # เฉพาะหน้ารายละเอียด:
            # - แบ่งกลุ่มตาม "เส้นทาง" เท่านั้น
            # - ไม่สร้างหัวข้อใหม่เมื่อเปลี่ยน planned / outside_plan
            # - ภายในเส้นทางเดียวกันคงลำดับเดิมด้วย stable sort
            detail_rows.sort(
                key=lambda row: (
                    row.route_id is None,
                    row.route_id if row.route_id is not None else 10**9,
                    str(row.route_name or "").strip(),
                )
            )

            if detail_rows:
                # เริ่มส่วนรายละเอียดหน้าใหม่จากตาราง Summary
                story.append(PageBreak())

                current_route_group: tuple[int | None, str] | None = None
                route_detail_number = 0

                for row_index, row in enumerate(detail_rows):
                    PatrolReportPdfService._raise_if_cancelled(is_cancelled)

                    # รายการที่ 2 เป็นต้นไป เริ่มหน้าใหม่เสมอ
                    # จึงได้รูปแบบ "หน้าละ 1 ข้อ" ตามที่กำหนด
                    if row_index > 0:
                        story.append(PageBreak())

                    route_group = (
                        row.route_id,
                        str(row.route_name or "").strip(),
                    )
                    route_changed = current_route_group != route_group

                    # เมื่อเริ่มเส้นทางใหม่ ให้เริ่มเลขหัวข้อใหม่ที่ 1
                    # เช่น เส้นทาง 1 = 1, 2, 3... และเส้นทาง 2 = 1, 2, 3...
                    if route_changed:
                        route_detail_number = 1

                        row_scope_text = (
                            PatrolReportPdfService._format_detail_scope_summary(
                                row=row,
                                scope=scope,
                            )
                        )
                        story.extend(
                            PatrolReportPdfService._build_image_detail_page_header_story(
                                scope_text=row_scope_text,
                                styles=styles,
                            )
                        )
                        current_route_group = route_group
                    else:
                        route_detail_number += 1

                    row_story = (
                        PatrolReportPdfService._build_image_detail_story(
                            row=row,
                            detail_number=route_detail_number,
                            styles=styles,
                        )
                    )

                    # ไม่ครอบทั้งรายการโทรด้วย KeepTogether ที่ชั้นนี้
                    # เพราะจะทำให้ ReportLab ย้ายรายการแรกไปหน้าใหม่ทั้งชุด
                    # และเหลือเฉพาะหัวข้อรายละเอียดไว้บนหน้าก่อนหน้า
                    # ภายใน _build_image_detail_story / _build_call_record_story
                    # มี KeepTogether เฉพาะส่วนที่จำเป็นอยู่แล้ว
                    story.extend(row_story)

        return story

    @staticmethod
    def _get_status_badge_style(
        *,
        display_status: str,
        styles: Mapping[str, ParagraphStyle],
    ) -> ParagraphStyle:
        """เลือกสีป้ายสถานะในตารางสรุป โดยไม่เปลี่ยนค่าสถานะจริง."""
        normalized_status = str(display_status or "").strip()

        if normalized_status == "ตรวจแล้ว":
            return styles["status_completed"]

        if normalized_status.startswith("เรียบร้อย"):
            return styles["status_finished"]

        if normalized_status == "อยู่ระหว่างการเข้าตรวจ":
            return styles["status_in_progress"]

        if normalized_status == "ตรวจแล้ว(โทร)":
            return styles["status_completed_call"]

        if (
            normalized_status.startswith("รอดำเนินการเข้าตรวจ")
            and "โดยผู้ตรวจ:" in normalized_status
        ):
            return styles["status_pending_takeover"]

        return styles["cell_center"]

    @staticmethod
    def _get_detail_status_badge_style(
        *,
        display_status: str,
        styles: Mapping[str, ParagraphStyle],
    ) -> ParagraphStyle:
        """
        คงสี/พื้นหลังของสถานะเดิม แต่ใช้ตัวอักษรปกติในหน้ารายละเอียด.
        ตารางสรุปยังใช้ style เดิมและไม่ถูกเปลี่ยน.
        """
        base_style = PatrolReportPdfService._get_status_badge_style(
            display_status=display_status,
            styles=styles,
        )
        return ParagraphStyle(
            "PatrolReportDetailStatusBadge",
            parent=base_style,
            fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
            fontSize=PatrolReportPdfService.FONT_SIZE_DETAIL,
            leading=PatrolReportPdfService.FONT_LEADING_DETAIL,
        )

    @staticmethod
    def _build_image_detail_page_header_story(
        *,
        scope_text: str,
        styles: Mapping[str, ParagraphStyle],
    ) -> list[Any]:
        """
        สร้างหัวข้อหลักของส่วนรายละเอียดเพียงรูปแบบเดียว

        แสดงครั้งเดียวเมื่อเริ่มแต่ละเส้นทาง:
        ข้อมูลรายละเอียดผู้เข้าตรวจหน่วยงาน รายบุคคล
        (รูปเวลาเข้า และเวลาออกต้องเป็นบุคคลคนเดียวกัน)
        ภาค | เขต | เส้นทาง
        """
        return [
            Paragraph(
                (
                    "ข้อมูลรายละเอียดผู้เข้าตรวจหน่วยงาน รายบุคคล "
                    '<font color="#DC2626">'
                    "(รูปเวลาเข้า และเวลาออกต้องเป็นบุคคลคนเดียวกัน)"
                    "</font>"
                ),
                styles["appendix_title"],
            ),
            Spacer(1, 1 * mm),
            Paragraph(html.escape(scope_text), styles["appendix_scope"]),
            Spacer(1, 1.5 * mm),
        ]

    @staticmethod
    def _estimate_detail_page_units(
        *,
        row: PatrolReportPdfRow,
    ) -> float:
        """
        ประเมินพื้นที่ของรายการสำหรับจัดกลุ่มลง A4 แนวตั้ง

        ค่านี้ใช้เฉพาะการจัดกลุ่มหน้า ไม่ได้กำหนดความสูงจริงของ ReportLab.
        ถ้าเนื้อหายาวกว่าที่ประเมิน ReportLab ยังสามารถไหลขึ้นหน้าถัดไปได้เอง.
        """
        units = 0.8

        has_images = bool(row.check_in_image or row.check_out_image)
        has_time = (
            (row.check_in_text and row.check_in_text != "-")
            or (row.check_out_text and row.check_out_text != "-")
        )

        # ตารางเข้า/ออกพร้อมรูปจริงกินพื้นที่ประมาณครึ่งหนึ่งของค่าที่เคยประเมิน
        # จึงลดน้ำหนักเพื่อให้ 2 รายการที่มีรูปสามารถอยู่หน้าเดียวกันได้เมื่อพอดี
        if has_images:
            units += 1.8
        elif has_time:
            units += 0.5

        # บันทึกการโทรไม่มีรูป จึงใช้พื้นที่น้อยกว่ารายการเข้าตรวจเต็มรูปแบบ
        if row.call_status is not None:
            units += 0.8

        if (
            row.plan_mode == "outside_plan"
            and row.work_report is not None
            and row.work_report.items
        ):
            units += 0.65

            for item in row.work_report.items:
                if item.image_paths:
                    units += max(
                        1.0,
                        float((len(item.image_paths) + 2) // 3),
                    )

                if item.work_item_detail:
                    units += 0.35

            if row.work_report.additional_note:
                units += 0.25

        return max(1.0, units)

    @staticmethod
    def _build_call_record_story(
        *,
        row: PatrolReportPdfRow,
        styles: Mapping[str, ParagraphStyle],
    ) -> list[Any]:
        """
        สร้างส่วนบันทึกการโทรตามรูปแบบ:
        ส่วนที่ 1 ข้อมูลผู้ติดต่อ
        ส่วนที่ 2 รายละเอียดการโทร
        ส่วนที่ 3 ภาพรวมของหน่วยงาน
        ส่วนที่ 4 ภาพประกอบรายงาน แสดงเมื่อมีรูปแนบเท่านั้น
        """
        if row.call_status not in {1, 2, 3}:
            return []

        status_config = {
            1: (
                "ปกติ (ไม่ต้องเข้าหน้างาน)",
                colors.HexColor("#16A34A"),
            ),
            2: (
                "ผิดปกติ (ไม่ต้องเข้าหน้างาน)",
                colors.HexColor("#F59E0B"),
            ),
            3: (
                "ผิดปกติ (ต้องเข้าหน้างาน)",
                colors.HexColor("#DC2626"),
            ),
        }
        status_text, status_color = status_config[row.call_status]

        call_heading_style = styles["image_section_left"].clone(
            "CallHeading",
            fontSize=PatrolReportPdfService.PLANNED_HEADING_FONT_SIZE,
        )

        def build_section_header(title: str) -> Table:
            table = Table(
                [[Paragraph(title, call_heading_style)]],
                colWidths=[188 * mm],
                hAlign="CENTER",
            )
            table.setStyle(
                TableStyle(
                    [
                        (
                            "BACKGROUND",
                            (0, 0),
                            (-1, -1),
                            colors.HexColor("#D9D9D9"),
                        ),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#6B7280")),
                    ]
                )
            )
            return table

        def build_text_body(value: str) -> Table:
            table = Table(
                [[Paragraph(
                    html.escape(value or "-").replace("\n", "<br/>"),
                    styles["detail_cell_left"],
                )]],
                colWidths=[188 * mm],
                hAlign="CENTER",
            )
            table.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#6B7280")),
                    ]
                )
            )
            return table

        status_table = Table(
            [
                [
                    "",
                    Paragraph(
                        html.escape(status_text),
                        styles["detail_cell_left"],
                    ),
                ]
            ],
            colWidths=[8 * mm, 180 * mm],
            rowHeights=[8 * mm],
            hAlign="CENTER",
        )
        status_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), status_color),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (0, 0), 0),
                    ("RIGHTPADDING", (0, 0), (0, 0), 0),
                    ("LEFTPADDING", (1, 0), (1, 0), 6),
                    ("RIGHTPADDING", (1, 0), (1, 0), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#6B7280")),
                ]
            )
        )

        overview_story: list[Any] = [
            build_section_header("ส่วนที่ 3 : ภาพรวมของหน่วยงาน"),
            status_table,
        ]

        # KeepTogether เฉพาะหัวข้อ + เนื้อหาของส่วนนั้น
        # เพื่อไม่ให้หัวข้อค้างอยู่ท้ายหน้าเพียงบรรทัดเดียว
        # ส่วนบันทึกการโทรให้ตารางต่อกันทันที โดยไม่มีช่องไฟระหว่างส่วน
        story: list[Any] = [
            KeepTogether(
                [
                    build_section_header("ส่วนที่ 1 : ข้อมูลผู้ติดต่อ"),
                    build_text_body(row.contact_detail),
                ]
            ),
            KeepTogether(
                [
                    build_section_header("ส่วนที่ 2 : รายละเอียดการโทร"),
                    build_text_body(row.call_note),
                ]
            ),
            KeepTogether(overview_story),
        ]

        if row.call_image_paths:
            photo_story: list[Any] = [
                build_section_header("ส่วนที่ 4 : ภาพประกอบรายงาน"),
            ]
            # ใช้ตัวจัดรูปเดียวกับรายงานติดตาม / มอบหมาย:
            # ช่องละ 60 mm เรียงจากซ้าย และสูงตามรูปจริง
            image_story = PatrolReportPdfService._build_work_report_image_story(
                image_paths=row.call_image_paths,
                styles=styles,
            )
            photo_table = Table(
                [[image_story]],
                colWidths=[188 * mm],
                hAlign="CENTER",
            )
            photo_table.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 0.45, colors.HexColor("#6B7280")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]
                )
            )
            photo_story.append(photo_table)
            story.append(KeepTogether(photo_story))

        return story

    @staticmethod
    def _planned_thumb_image(
        path: str | None,
        styles: Mapping[str, ParagraphStyle],
    ) -> Any:
        if not path:
            return ""
        image = PatrolReportPdfService._to_pdf_image_or_text(path, styles=styles)
        if isinstance(image, PdfImage):
            image._restrictSize(
                PatrolReportPdfService.PLANNED_STAFF_IMAGE_WIDTH_MM * mm,
                PatrolReportPdfService.PLANNED_STAFF_IMAGE_HEIGHT_MM * mm,
            )
        return image

    @staticmethod
    def _planned_section_heading(
        title: str,
        styles: Mapping[str, ParagraphStyle],
        width: float,
        section_no: int,
    ) -> Table:
        # Yellow heading (section 6) uses dark text; all other headings use white.
        text_style = (
            styles["planned_section_yellow"]
            if section_no == 6 else styles["planned_section"]
        )
        background = colors.HexColor(
            PatrolReportPdfService.PLANNED_SECTION_HEADING_COLORS[section_no]
        )
        block = Table([[Paragraph(html.escape(title), text_style)]],
                      colWidths=[width], hAlign="LEFT")
        block.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), background),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return block

    @staticmethod
    def _planned_site_block(
        *,
        item: PatrolReportPdfPlannedItem,
        people: tuple[PatrolReportPdfPlannedPerson, ...],
        styles: Mapping[str, ParagraphStyle],
        include_images: bool,
        continued: bool = False,
    ) -> Table:
        width = PatrolReportPdfService.PLANNED_COLUMN_WIDTH_MM * mm
        data: list[list[Any]] = [[Paragraph(
            html.escape(f"2.{item.sequence_no} {item.section_item}" +
                        (" (ต่อ)" if continued else "")), styles["planned_site"]
        )]]
        for person in people:
            name = person.full_name
            if person.name_prefix and not name.startswith(person.name_prefix):
                name = f"{person.name_prefix} {name}".strip()
            title = " - ".join(part for part in (person.position_name, name) if part)
            image = (
                PatrolReportPdfService._planned_thumb_image(person.image_path, styles)
                if include_images and person.image_path else ""
            )
            text_style = styles["planned_text"]
            # Match the actual paragraph width: outer cell padding 5+5 pt;
            # with a photo, the text cell is width - 17 mm - 6 pt,
            # with inner cell padding 2+2 pt.
            detail_width = width - 10 - (17 * mm if image else 0)
            title_text = f"{person.sequence_no}. {title}"
            position_text = person.position_name.strip()
            has_position_spacing = bool(re.search(r"\s", position_text))
            if has_position_spacing:
                # Preserve the saved position's internal spaces before measuring.
                position_text = re.sub(r"\s", "\u00a0", position_text)
            prefix = f"{person.sequence_no}. "
            suffix = f" - {name}" if name and position_text else ""
            spaced_title = prefix + position_text + suffix

            def staff_markup(value: str) -> str:
                return html.escape(value).replace("\u00a0", "&#160;")

            def fits_staff_line(value: str) -> bool:
                # Measure using the same Paragraph and style as the final row.
                probe = Paragraph(staff_markup(value) + "<br/>", text_style)
                probe.wrap(detail_width, 100000)
                lines = probe.blPara.lines
                if len(lines) != 1:
                    return False
                line = lines[0]
                spare = line[0] if isinstance(line, tuple) else line.extraSpace
                return spare >= -0.000001

            # When the complete title does not fit, move the entire name,
            # including its separator, to the next line if it fits there.
            name_line = f"- {name}"
            move_name = bool(
                position_text and name
                and not fits_staff_line(spaced_title)
                and fits_staff_line(name_line)
            )
            if move_name:
                spaced_title = prefix + position_text
                title_text = prefix + person.position_name.strip()

            if has_position_spacing:
                if fits_staff_line(spaced_title):
                    title_markup = staff_markup(spaced_title)
                else:
                    lines: list[str] = []
                    line = ""
                    pending_space = ""
                    # Treat each space-separated name/position word as a unit.
                    # Only subdivide a word that cannot fit an empty line.
                    for token in re.findall(r"\s+|\S+", spaced_title):
                        if token.isspace():
                            pending_space = token if line else ""
                            continue
                        candidate = line + pending_space + token
                        if fits_staff_line(candidate):
                            line = candidate
                            pending_space = ""
                            continue
                        if line:
                            lines.append(line)
                            line = ""
                        pending_space = ""
                        if fits_staff_line(token):
                            line = token
                            continue
                        # Exception for a single exceptionally long word:
                        # prefer Thai word boundaries, then safe clusters.
                        pieces = PatrolReportPdfService._group_pdf_tokens(
                            PatrolReportPdfService._thai_pdf_tokens(token),
                        ) or [token]
                        for piece in pieces:
                            if fits_staff_line(line + piece):
                                line += piece
                                continue
                            if line:
                                lines.append(line)
                                line = ""
                            if fits_staff_line(piece):
                                line = piece
                                continue
                            for cluster in PatrolReportPdfService._safe_pdf_clusters(piece):
                                if line and not fits_staff_line(line + cluster):
                                    lines.append(line)
                                    line = ""
                                line += cluster
                    if line:
                        lines.append(line)
                    title_markup = "<br/>".join(staff_markup(value) for value in lines)
            else:
                # No position whitespace: retain the previous layout path.
                if pdfmetrics.stringWidth(
                    title_text, text_style.fontName, text_style.fontSize,
                ) <= detail_width:
                    title_markup = html.escape(title_text)
                else:
                    title_markup = PatrolReportPdfService._wrap_thai_pdf_text(
                        title_text,
                        max_width=detail_width,
                        font_name=text_style.fontName,
                        font_size=text_style.fontSize,
                    )
            if move_name:
                title_markup += "<br/>" + staff_markup(name_line)
            # Empty appearance_issue means no irregularity was recorded.
            parts = [
                title_markup,
                html.escape(f"การแต่งกาย : {person.appearance_issue or 'ปกติ'}"),
            ]
            if person.item_note:
                parts.append(html.escape(f"ข้อมูลเพิ่มเติม : {person.item_note}"))
            detail = Paragraph("<br/>".join(parts), text_style)
            if image:
                inner = Table([[image, detail]],
                              colWidths=[17 * mm, width - 17 * mm - 6],
                              hAlign="LEFT")
                inner.setStyle(TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 2),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]))
                data.append([inner])
            else:
                data.append([detail])

        if not continued:
            if item.item_note:
                data.append([Paragraph(
                    "ข้อมูลเพิ่มเติม : " + html.escape(item.item_note).replace("\n", "<br/>"),
                    styles["planned_text"],
                )])
            if include_images and item.site_image_path:
                data.append([PatrolReportPdfService._planned_thumb_image(
                    item.site_image_path, styles,
                )])
        # Repeat the site heading only if a multi-person site must continue
        # into the next column or page.
        card = Table(data, colWidths=[width], hAlign="LEFT", repeatRows=1)
        card._planned_site_card = len(people) > 1
        card._planned_site_staff_count = len(people)
        card._planned_site_title = f"2.{item.sequence_no} {item.section_item}"
        card._planned_site_style = styles["planned_site"]
        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
            ("BOX", (0, 0), (-1, -1), .4, colors.HexColor("#64748B")),
            ("LINEBELOW", (0, 0), (-1, 0), .45, colors.HexColor("#64748B")),
            *(([("INNERGRID", (0, 1), (-1, -1), .3,
                  colors.HexColor("#CBD5E1"))]) if len(data) > 2 else []),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return card

    @staticmethod
    def _build_planned_work_report_story(
        *,
        report: PatrolReportPdfPlannedWorkReport,
        styles: Mapping[str, ParagraphStyle],
        include_images: bool,
        unit_title: str = "",
    ) -> list[Any]:
        """Render saved sections 1–7 directly BELOW the visit/photo table.

        Each small block remains independently paginatable. A two-column band
        can be moved whole if the first PDF page is nearly full; larger reports
        keep flowing onto following pages without clipping.
        """
        unit = PatrolReportPdfService
        width = unit.PLANNED_COLUMN_WIDTH_MM * mm
        gap = unit.PLANNED_COLUMN_GAP_MM * mm
        items_by_section: dict[int, list[PatrolReportPdfPlannedItem]] = {
            number: [] for number in range(1, 8)
        }
        for item in report.items:
            if item.section_no in items_by_section:
                items_by_section[item.section_no].append(item)
        for rows in items_by_section.values():
            rows.sort(key=lambda item: (item.sequence_no, item.item_id))

        titles = {
            1: "1. ยอดรวมกำลังพล",
            2: "2. การตรวจจุดรักษาการณ์ประจำวัน",
            3: "3. ตรวจสอบสมุดรายงาน (ระบุสิ่งผิดปกติ)",
            4: "4. การปฏิบัติหน้าที่ตามข้อปฏิบัติ (ระบุสิ่งที่ผิดปกติ)",
            5: "5. ทรัพย์สินส่วนกลางของบริษัทฯ (ชำรุด ไม่พร้อมใช้งาน)",
            6: "6. วิธี (สิ่งที่ให้คำแนะนำและปรับปรุง)",
            7: "7. สอบถามเหตุการณ์ที่ผ่านมาและอื่น ๆ",
        }
        blocks: list[Any] = []

        def empty_section(heading: Table) -> Table:
            """Keep an empty section heading and its dash together."""
            body = Table([[Paragraph("-", styles["planned_text"])]],
                         colWidths=[width], hAlign="LEFT")
            body.setStyle(TableStyle([
                ("BOX", (0, 0), (-1, -1), .35, colors.HexColor("#9CA3AF")),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            return Table([[[heading, body]]], colWidths=[width],
                         hAlign="LEFT", style=TableStyle([
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))

        # Section 1: only headcount rows display numeric personnel totals.
        count_items = items_by_section[1]
        headcount_text_style = styles["planned_text"].clone(
            "PlannedHeadcountPosition", fontSize=unit.PLANNED_FONT_SIZE,
        )
        headcount_total_style = styles["planned_center"].clone(
            "PlannedHeadcountTotal", fontSize=unit.PLANNED_FONT_SIZE,
        )
        headcount_absent_style = styles["planned_absent"].clone(
            "PlannedHeadcountAbsent", fontSize=unit.PLANNED_FONT_SIZE,
        )
        counts: list[list[Any]] = [[
            Paragraph(value, styles["planned_table_header"])
            for value in ("ลำดับ", "ตำแหน่ง", "รวม", "ขาดจุด", "หน่วย")
        ]]
        for item in count_items:
            counts.append([
                Paragraph(f"1.{item.sequence_no}", styles["planned_center"]),
                Paragraph(html.escape(item.section_item), headcount_text_style),
                Paragraph(str(item.total_personnel) if item.total_personnel is not None
                          else "-", headcount_total_style),
                Paragraph(str(item.absent_personnel) if item.absent_personnel is not None
                          else "-", headcount_absent_style),
                Paragraph(html.escape(item.unit), headcount_total_style),
            ])
        if not count_items:
            counts.append([Paragraph("-", styles["planned_text"]), "", "", "", ""])
        headcounts = Table(counts,
                           colWidths=[11*mm, 44.5*mm, 12*mm, 13*mm, 12*mm],
                           repeatRows=1, hAlign="LEFT")
        headcounts.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
            ("BACKGROUND", (3, 0), (3, 0), colors.HexColor("#C00000")),
            ("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#4B5563")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        if not count_items:
            headcounts.setStyle(TableStyle([
                ("SPAN", (0, 1), (-1, 1)),
            ]))
        heading = unit._planned_section_heading(titles[1], styles, width, 1)
        headcount_components: list[Any] = [heading, headcounts]
        if report.additional_note:
            note = Table([[Paragraph(
                "หมายเหตุ : " + html.escape(report.additional_note).replace("\n", "<br/>"),
                styles["planned_text"],
            )]], colWidths=[width], hAlign="LEFT")
            note.setStyle(TableStyle([
                ("BOX", (0, 0), (-1, -1), .35, colors.HexColor("#4B5563")),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            headcount_components.append(note)
        blocks.append(Table([[headcount_components]], colWidths=[width],
                            hAlign="LEFT", style=TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])))

        section_two = items_by_section[2]
        heading_two = unit._planned_section_heading(titles[2], styles, width, 2)
        if not section_two:
            blocks.append(empty_section(heading_two))
        else:
            for site_index, item in enumerate(section_two):
                # Limit to small groups so an unusually large site's staffing
                # can flow across pages rather than becoming one giant table.
                batches = [item.people[i:i + 3]
                           for i in range(0, len(item.people), 3)] or [()]
                for batch_index, batch in enumerate(batches):
                    site_block = unit._planned_site_block(
                        item=item, people=batch, styles=styles,
                        include_images=include_images,
                        continued=(batch_index > 0),
                    )
                    if site_index == 0 and batch_index == 0:
                        group = Table([[ [heading_two, site_block] ]],
                                      colWidths=[width], hAlign="LEFT")
                        group.setStyle(TableStyle([
                            ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, -1), 0),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                        ]))
                        blocks.append(group)
                    else:
                        blocks.append(site_block)

        for section_no in range(3, 8):
            rows = items_by_section[section_no]
            if not rows:
                section_header = unit._planned_section_heading(
                    titles[section_no], styles, width, section_no,
                )
                blocks.append(empty_section(section_header))
                continue
            for index, item in enumerate(rows):
                detail_text = f"{section_no}.{item.sequence_no} {item.section_item}"
                if item.item_note:
                    detail_text += "\n" + item.item_note
                body = Table([[Paragraph(
                    html.escape(detail_text).replace("\n", "<br/>"),
                    styles["planned_text"],
                )]], colWidths=[width], hAlign="LEFT")
                body.setStyle(TableStyle([
                    ("BOX", (0, 0), (-1, -1), .35, colors.HexColor("#9CA3AF")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]))
                if index == 0:
                    section_header = unit._planned_section_heading(
                        titles[section_no], styles, width, section_no,
                    )
                    group = Table([[[section_header, body]]],
                                  colWidths=[width], hAlign="LEFT")
                    group.setStyle(TableStyle([
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]))
                    blocks.append(group)
                else:
                    blocks.append(body)

        if not blocks:
            return []

        # The following page's heading is drawn during canvas replay. When
        # a long planned unit name wraps, reserve enough vertical space above
        # its continuation columns so the full-size title cannot overlap them.
        # This reserve does not affect the first page or any outside-plan PDF.
        heading_sample = (
            f"{unit_title} (รายงานมีทั้งหมด 9999 หน้า) ข้อมูลหน้าที่ 9999"
            if unit_title else ""
        )
        if heading_sample:
            _, heading_height = Paragraph(
                html.escape(heading_sample), styles["planned_unit_title"],
            ).wrap(2 * width + gap, 100000)
            # A4 top margin is 7mm plus ReportLab's 6pt frame padding.
            continuation_title_space = max(
                0.0,
                (2.5 * mm + heading_height + 2.0 * mm)
                - (7 * mm + 6),
            )
        else:
            continuation_title_space = 0.0

        # Planned report only: use the height actually left under this visit's
        # time/photo table.  Outside-plan report layout is unchanged.
        return [
            Spacer(1, 3 * mm),
            PatrolReportPdfPlannedColumns(
                blocks,
                column_width=width,
                column_gap=gap,
                continuation_title_space=continuation_title_space,
            ),
        ]

    @staticmethod
    def _build_image_detail_story(
        *,
        row: PatrolReportPdfRow,
        detail_number: int | None = None,
        styles: Mapping[str, ParagraphStyle],
    ) -> list[Any]:
        """
        สร้างรายละเอียดรายบุคคล A4 แนวตั้ง

        - แถวเวลา/รูปจะแสดงเมื่อมีข้อมูลจริงเท่านั้น
        - รายการบันทึกการโทรที่ไม่มีรูปจะไม่จองพื้นที่รูปว่าง 42 mm
        - งานนอกแผนแสดง 2.x ต่อท้ายเมื่อมี work_report item จริง
        """
        display_number = detail_number if detail_number is not None else row.number
        title = (
            f"{display_number}. "
            f"{row.contract_code} - {row.location_name}"
        )

        if row.call_status in {1, 2, 3}:
            # รายการที่บันทึกการโทร ให้แสดงประเภทเฉพาะของงานโทร
            # ใช้สีพื้นหลังเดียวกับสถานะ "ตรวจแล้ว(โทร)"
            report_type = "โทรตรวจหน่วยงาน"
            type_background = colors.HexColor("#F3E8FF")
        elif row.plan_mode == "planned":
            report_type = "ตามแผน"
            if row.plan_date_text and row.plan_date_text != "-":
                report_type += f" | วันที่ตามแผน {row.plan_date_text}"
            type_background = colors.HexColor("#DCFCE7")
        else:
            # Supplemental inspection remains an unplanned report header in the PDF.
            # Its saved inspection sections appear later as a 2.x item, matching
            # the ordinary outside-plan layout shown in the UI/PDF example.
            report_type = "งานอื่น ๆ (ติดตาม / มอบหมาย)"
            type_background = colors.HexColor("#DBEAFE")

        has_images = bool(row.check_in_image or row.check_out_image)
        has_time = (
            (row.check_in_text and row.check_in_text != "-")
            or (row.check_out_text and row.check_out_text != "-")
        )
        show_visit_area = has_images or has_time

        detail_data: list[list[Any]] = [
            [
                Paragraph("ประเภท :", styles["detail_label_right"]),
                Paragraph(html.escape(report_type), styles["detail_cell_left"]),
                "",
                "",
            ],
            [
                Paragraph("ผลัด :", styles["detail_label_right"]),
                Paragraph(
                    html.escape(row.shift_label),
                    styles["detail_cell_center"],
                ),
                Paragraph("สถานะ :", styles["detail_label_right"]),
                Paragraph(
                    html.escape(row.display_status).replace("\n", "<br/>"),
                    PatrolReportPdfService._get_detail_status_badge_style(
                        display_status=row.display_status,
                        styles=styles,
                    ),
                ),
            ],
        ]

        time_row_index: int | None = None
        image_row_index: int | None = None

        if show_visit_area:
            time_row_index = len(detail_data)
            detail_data.append(
                [
                    Paragraph("เวลาเข้า :", styles["detail_label_right"]),
                    Paragraph(
                        html.escape(row.check_in_text),
                        styles["detail_cell_center"],
                    ),
                    Paragraph("เวลาออก :", styles["detail_label_right"]),
                    Paragraph(
                        html.escape(row.check_out_text),
                        styles["detail_cell_center"],
                    ),
                ]
            )

            if has_images:
                image_row_index = len(detail_data)
                detail_data.append(
                    [
                        "",
                        PatrolReportPdfService._to_pdf_image_or_text(
                            row.check_in_image,
                            styles=styles,
                            max_height_mm=(
                                PatrolReportPdfService.PLANNED_VISIT_IMAGE_MAX_HEIGHT_MM
                                if row.plan_mode == "planned" or row.is_supplemental else None
                            ),
                        ),
                        "",
                        PatrolReportPdfService._to_pdf_image_or_text(
                            row.check_out_image,
                            styles=styles,
                            max_height_mm=(
                                PatrolReportPdfService.PLANNED_VISIT_IMAGE_MAX_HEIGHT_MM
                                if row.plan_mode == "planned" or row.is_supplemental else None
                            ),
                        ),
                    ]
                )

        operator_row_index = len(detail_data)
        detail_data.append(
            [
                Paragraph("บันทึกโดย :", styles["detail_label_right"]),
                Paragraph(
                    html.escape(row.operator_text),
                    styles["detail_cell_left"],
                ),
                "",
                "",
            ]
        )

        row_heights: list[Any] = [None] * len(detail_data)
        if image_row_index is not None:
            row_heights[image_row_index] = (
                PatrolReportPdfService.PLANNED_VISIT_IMAGE_ROW_HEIGHT_MM * mm
                if row.plan_mode == "planned" or row.is_supplemental
                else 42 * mm
            )

        detail_table = Table(
            detail_data,
            colWidths=[34 * mm, 60 * mm, 34 * mm, 60 * mm],
            rowHeights=row_heights,
            hAlign="CENTER",
        )

        table_commands: list[tuple[Any, ...]] = [
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),

            # ประเภท
            ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#D9D9D9")),
            ("BACKGROUND", (1, 0), (3, 0), type_background),
            ("SPAN", (1, 0), (3, 0)),

            # ผลัด / สถานะ
            ("BACKGROUND", (0, 1), (0, 1), colors.HexColor("#D9D9D9")),
            ("BACKGROUND", (2, 1), (2, 1), colors.HexColor("#D9D9D9")),

            # บันทึกโดย
            (
                "BACKGROUND",
                (0, operator_row_index),
                (0, operator_row_index),
                colors.HexColor("#D9D9D9"),
            ),
            ("SPAN", (1, operator_row_index), (3, operator_row_index)),

            ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#6B7280")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (0, -1), "RIGHT"),
            ("ALIGN", (2, 0), (2, -1), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]

        if time_row_index is not None:
            if image_row_index is not None:
                table_commands.extend(
                    [
                        (
                            "BACKGROUND",
                            (0, time_row_index),
                            (0, image_row_index),
                            colors.HexColor("#D9D9D9"),
                        ),
                        (
                            "BACKGROUND",
                            (2, time_row_index),
                            (2, image_row_index),
                            colors.HexColor("#D9D9D9"),
                        ),
                        ("SPAN", (0, time_row_index), (0, image_row_index)),
                        ("SPAN", (2, time_row_index), (2, image_row_index)),
                        (
                            "ALIGN",
                            (1, time_row_index),
                            (1, image_row_index),
                            "CENTER",
                        ),
                        (
                            "ALIGN",
                            (3, time_row_index),
                            (3, image_row_index),
                            "CENTER",
                        ),
                        (
                            "TOPPADDING",
                            (1, image_row_index),
                            (3, image_row_index),
                            4,
                        ),
                        (
                            "BOTTOMPADDING",
                            (1, image_row_index),
                            (3, image_row_index),
                            4,
                        ),
                    ]
                )
            else:
                table_commands.extend(
                    [
                        (
                            "BACKGROUND",
                            (0, time_row_index),
                            (0, time_row_index),
                            colors.HexColor("#D9D9D9"),
                        ),
                        (
                            "BACKGROUND",
                            (2, time_row_index),
                            (2, time_row_index),
                            colors.HexColor("#D9D9D9"),
                        ),
                        (
                            "ALIGN",
                            (1, time_row_index),
                            (1, time_row_index),
                            "CENTER",
                        ),
                        (
                            "ALIGN",
                            (3, time_row_index),
                            (3, time_row_index),
                            "CENTER",
                        ),
                    ]
                )

        detail_table.setStyle(TableStyle(table_commands))

        # Save a zero-size marker for every detail row so that the numbered
        # canvas can distinguish unit page ranges (also in mixed-mode exports).
        # Both saved planned and supplemental reports use per-unit page headings.
        planned_page_heading = (
            row.planned_work_report is not None
        )
        title_flowable: Any = (
            PatrolReportPdfPlannedUnitTitle(
                unit_key=row.number, title=title, style=styles["planned_unit_title"],
            )
            if planned_page_heading
            else Paragraph(html.escape(title), styles["section_title"])
        )
        story: list[Any] = [
            KeepTogether(
                [
                    PatrolReportPdfUnitStart(
                        unit_key=row.number,
                        title=title,
                        is_planned=planned_page_heading,
                    ),
                    title_flowable,
                    Spacer(1, 1.5 * mm),
                    detail_table,
                ]
            )
        ]

        # บันทึกการโทร: แสดงเมื่อมี call_status จริง
        if row.call_status is not None:
            story.extend(
                PatrolReportPdfService._build_call_record_story(
                    row=row,
                    styles=styles,
                )
            )

        rendered_supplemental_sections = False

        # Saved planned reports still render immediately after the visit table.
        # Saved supplemental reports instead render inside their own 2.x work item,
        # so that the outside-plan layout matches the desired PDF format.
        if row.planned_work_report is not None and not row.is_supplemental:
            story.extend(
                PatrolReportPdfService._build_planned_work_report_story(
                    report=row.planned_work_report,
                    styles=styles,
                    include_images=row.planned_include_images,
                    unit_title=title,
                )
            )

        # รายละเอียด 2.x สำหรับงานติดตาม / มอบหมาย
        if row.plan_mode == "outside_plan" and row.work_report is not None:
            work_report = row.work_report

            if work_report.items:
                section_header = Table(
                    [[Paragraph(
                        "สิ่งที่ดำเนินการเรียบร้อย",
                        styles["image_section_left"],
                    )]],
                    colWidths=[188 * mm],
                    hAlign="CENTER",
                )
                section_header.setStyle(
                    TableStyle(
                        [
                            (
                                "BACKGROUND",
                                (0, 0),
                                (-1, -1),
                                colors.HexColor("#E5E7EB"),
                            ),
                            (
                                "BOX",
                                (0, 0),
                                (-1, -1),
                                0.45,
                                colors.HexColor("#6B7280"),
                            ),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 6),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                            ("TOPPADDING", (0, 0), (-1, -1), 4),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ]
                    )
                )
                for item_index, item in enumerate(work_report.items):
                    item_number = (
                        item.sequence_no
                        if item.sequence_no > 0
                        else item_index + 1
                    )

                    # จัดหัวข้อ 2.x + รูป + ข้อมูลเพิ่มเติมเป็นกลุ่มเดียว
                    # ใช้กรอบครบสี่ด้านสำหรับทุกรายการ 2.x.
                    item_story: list[Any] = []

                    # หัวข้อหลักมีพื้นเทา + กรอบเต็ม และต่อกับเส้นข้างของเนื้อหา
                    # โดยไม่มี Spacer คั่น เพื่อให้เส้นดูต่อเนื่อง.
                    if item_index == 0:
                        item_story.append(section_header)

                    item_body_story: list[Any] = []

                    # หัวข้อ 2.x ทุกหัวข้อมีเส้นคั่นด้านล่างเต็มความกว้าง
                    # และใช้เส้นขอบของ item_body_table เป็นกรอบด้านนอก.
                    item_heading = Table(
                        [[
                            Paragraph(
                                (
                                    f"2.{item_number} "
                                    f"{html.escape(item.work_item_name)}"
                                ),
                                styles["image_section_left"],
                            )
                        ]],
                        colWidths=[188 * mm],
                        hAlign="CENTER",
                    )
                    item_heading.setStyle(
                        TableStyle(
                            [
                                ("LINEBELOW", (0, 0), (-1, -1), 0.45,
                                 colors.HexColor("#6B7280")),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                                ("TOPPADDING", (0, 0), (-1, -1), 4),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ]
                        )
                    )
                    item_body_story.append(item_heading)

                    if item.image_paths:
                        item_body_story.append(Spacer(1, 1.5 * mm))
                        item_body_story.extend(
                            PatrolReportPdfService._build_work_report_image_story(
                                image_paths=item.image_paths,
                                styles=styles,
                            )
                        )

                    is_supplemental_item = (
                        row.is_supplemental
                        and item.work_item_code == "supplemental_inspection"
                        and row.planned_work_report is not None
                    )
                    if is_supplemental_item:
                        # Keep only the headings together; the columns must be
                        # top-level flowables to receive the real frame height.
                        item_heading.setStyle(TableStyle([
                            ("BOX", (0, 0), (-1, -1), 0.45,
                             colors.HexColor("#6B7280")),
                        ]))
                        for heading in item_story + [item_heading]:
                            heading.keepWithNext = True
                        story.extend(item_story)
                        story.extend(item_body_story)
                        story.extend(
                            PatrolReportPdfService._build_planned_work_report_story(
                                report=row.planned_work_report,
                                styles=styles,
                                include_images=row.planned_include_images,
                                unit_title=title,
                            )
                        )
                        rendered_supplemental_sections = True
                        item_story = []
                        item_body_story = []

                    if item.work_item_detail:
                        additional_detail_table = Table(
                            [
                                [
                                    Paragraph(
                                        "ข้อมูลเพิ่มเติม :",
                                        styles["detail_label_right"],
                                    ),
                                    Paragraph(
                                        html.escape(
                                            item.work_item_detail
                                        ).replace("\n", "<br/>"),
                                        styles["detail_cell_left"],
                                    ),
                                ],
                            ],
                            colWidths=[34 * mm, 154 * mm],
                            hAlign="CENTER",
                        )
                        additional_detail_table.setStyle(
                            TableStyle(
                                [
                                    (
                                        "BACKGROUND",
                                        (0, 0),
                                        (0, 0),
                                        colors.HexColor("#D9D9D9"),
                                    ),
                                    (
                                        "BACKGROUND",
                                        (1, 0),
                                        (1, 0),
                                        colors.white,
                                    ),
                                    (
                                        "GRID",
                                        (0, 0),
                                        (-1, -1),
                                        0.45,
                                        colors.HexColor("#6B7280"),
                                    ),
                                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                    ("ALIGN", (0, 0), (0, 0), "RIGHT"),
                                    ("ALIGN", (1, 0), (1, 0), "LEFT"),
                                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                                ]
                            )
                        )
                        item_body_story.append(additional_detail_table)

                    if is_supplemental_item:
                        story.extend(item_body_story)
                        continue

                    # ปิดกรอบครบสี่ด้านเต็มความกว้าง แม้ไม่มีรูป/หมายเหตุ
                    # หรือเป็นรายละเอียดสุ่มตรวจ 1–7 แบบสองคอลัมน์.
                    item_body_table = Table(
                        [[item_body_story]],
                        colWidths=[188 * mm],
                        hAlign="CENTER",
                    )
                    item_body_table.setStyle(
                        TableStyle(
                            [
                                (
                                    "BOX",
                                    (0, 0),
                                    (-1, -1),
                                    0.45,
                                    colors.HexColor("#6B7280"),
                                ),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 0),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                            ]
                        )
                    )

                    item_story.append(item_body_table)
                    story.append(KeepTogether(item_story))

                if work_report.additional_note:
                    story.append(Spacer(1, 3 * mm))
                    story.append(
                        Paragraph(
                            (
                                "หมายเหตุเพิ่มเติม :<br/>"
                                + html.escape(
                                    work_report.additional_note
                                ).replace("\n", "<br/>")
                            ),
                            styles["detail_cell_left"],
                        )
                    )

        if (
            row.is_supplemental
            and row.planned_work_report is not None
            and not rendered_supplemental_sections
        ):
            # Fallback for data anomalies: keep the saved supplemental sections
            # visible even if the 2.x marker row is missing from work_report_item.
            story.extend(
                PatrolReportPdfService._build_planned_work_report_story(
                    report=row.planned_work_report,
                    styles=styles,
                    include_images=row.planned_include_images,
                    unit_title=title,
                )
            )

        return story

    @staticmethod
    def _build_work_report_image_story(
        *,
        image_paths: tuple[str, ...],
        styles: Mapping[str, ParagraphStyle],
    ) -> list[Any]:
        """แสดงรูปงานของหัวข้อ 2.x สูงสุด 3 รูปต่อแถวโดยไม่สร้างช่องว่างเกินจำเป็น."""
        story: list[Any] = []

        for start_index in range(0, len(image_paths), 3):
            image_group = image_paths[start_index:start_index + 3]
            if not image_group:
                continue

            image_table = Table(
                [[
                    PatrolReportPdfService._to_pdf_image_or_text(
                        image_path,
                        styles=styles,
                    )
                    for image_path in image_group
                ]],
                colWidths=[60 * mm] * len(image_group),
                hAlign="CENTER",
            )
            image_table.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 2),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                        ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ]
                )
            )
            story.append(image_table)
            story.append(Spacer(1, 1.5 * mm))

        return story

    @staticmethod
    def _get_logo_image() -> PdfImage | None:
        """
        โหลดโลโก้ GUTS สำหรับหัวรายงาน

        ไฟล์ที่ต้องมี:
        backend/app/resources/images/logoguts.png
        """
        logo_path = (
            Path(__file__).resolve().parents[1]
            / "resources"
            / "images"
            / PatrolReportPdfService.LOGO_FILE_NAME
        )

        if not logo_path.is_file():
            logger.warning("ไม่พบโลโก้ PDF ที่ %s", logo_path)
            return None

        try:
            logo = PdfImage(str(logo_path))
            logo._restrictSize(
                PatrolReportPdfService.LOGO_MAX_WIDTH_MM * mm,
                PatrolReportPdfService.LOGO_MAX_HEIGHT_MM * mm,
            )
            logo.hAlign = "CENTER"
            return logo
        except Exception:
            logger.exception("ไม่สามารถโหลดโลโก้ PDF ได้: %s", logo_path)
            return None

    @staticmethod
    def _to_pdf_image_or_text(
        value: str | None,
        *,
        styles: Mapping[str, ParagraphStyle],
        max_height_mm: float | None = None,
    ) -> Any:
        image_bytes = PatrolReportPdfService._read_image_bytes(value)

        if not image_bytes:
            return Paragraph("ไม่มีรูปภาพ", styles["image_empty"])

        try:
            compressed_bytes = (
                PatrolReportPdfService._prepare_image_bytes_for_pdf(
                    image_bytes, max_height_mm=max_height_mm,
                )
            )
            image_buffer = io.BytesIO(compressed_bytes)

            pdf_image = PdfImage(image_buffer)
            # เก็บ buffer ไว้ตลอดอายุของ Flowable จน ReportLab สร้าง PDF เสร็จ
            pdf_image._source_buffer = image_buffer  # type: ignore[attr-defined]
            pdf_image._restrictSize(
                PatrolReportPdfService.IMAGE_MAX_WIDTH_MM * mm,
                (max_height_mm if max_height_mm is not None
                 else PatrolReportPdfService.IMAGE_MAX_HEIGHT_MM) * mm,
            )
            return pdf_image
        except Exception:
            logger.exception("ไม่สามารถเตรียมรูปภาพสำหรับ PDF ได้")
            return Paragraph(
                "ไม่สามารถแสดงรูปภาพได้",
                styles["image_empty"],
            )

    @staticmethod
    def _prepare_image_bytes_for_pdf(
        image_bytes: bytes, *, max_height_mm: float | None = None,
    ) -> bytes:
        """
        ย่อและบีบอัดสำเนารูปสำหรับฝังใน PDF ด้วย pyvips

        - ไม่แก้ไขไฟล์รูปต้นฉบับ
        - หมุนรูปตาม EXIF
        - รักษาอัตราส่วนภาพและไม่ขยายรูปที่เล็กกว่าขนาดเป้าหมาย
        - วางภาพโปร่งใสบนพื้นหลังสีขาวก่อนบันทึกเป็น JPEG
        """
        max_width_px = max(
            1,
            round(
                PatrolReportPdfService.IMAGE_MAX_WIDTH_MM
                / 25.4
                * PatrolReportPdfService.PDF_IMAGE_DPI
            ),
        )
        max_height_px = max(
            1,
            round(
                (max_height_mm if max_height_mm is not None
                 else PatrolReportPdfService.IMAGE_MAX_HEIGHT_MM)
                / 25.4
                * PatrolReportPdfService.PDF_IMAGE_DPI
            ),
        )

        # อ่านและย่อจาก bytes โดยตรง เพื่อไม่ต้องถอดรหัสรูปขนาดเต็ม
        # size="down" ป้องกันการขยายรูปที่เล็กกว่าขนาดเป้าหมาย
        # no_rotate=False ให้หมุนรูปตาม EXIF โดยอัตโนมัติ
        image = pyvips.Image.thumbnail_buffer(
            image_bytes,
            max_width_px,
            height=max_height_px,
            size="down",
            no_rotate=False,
            fail_on="error",
        )

        # JPEG ไม่มี alpha channel จึงวางภาพโปร่งใสบนพื้นหลังสีขาวก่อน
        if image.hasalpha():
            image = image.flatten(background=[255, 255, 255])

        # รองรับรูป Grayscale, CMYK และรูปแบบสีอื่นก่อนบันทึกเป็น JPEG
        if image.interpretation != "srgb":
            image = image.colourspace("srgb")

        compressed_bytes = bytes(
            image.jpegsave_buffer(
                Q=PatrolReportPdfService.PDF_IMAGE_JPEG_QUALITY,
                optimize_coding=True,
                interlace=False,
                subsample_mode="on",
            )
        )

        if not compressed_bytes:
            raise ValueError("ไม่สามารถบีบอัดรูปภาพสำหรับ PDF ได้")

        return compressed_bytes

    @staticmethod
    def _read_image_bytes(value: str | None) -> bytes | None:
        if not value:
            return None

        text_value = str(value).strip()

        if (
            not text_value
            or text_value == "-"
            or text_value.upper() == "NULL"
        ):
            return None

        if text_value.lower().startswith("data:image/"):
            _, _, encoded = text_value.partition(",")
            return PatrolReportPdfService._decode_base64_image(encoded)

        if PatrolReportPdfService._looks_like_raw_base64(text_value):
            return PatrolReportPdfService._decode_base64_image(text_value)

        local_path = PatrolReportPdfService._resolve_local_upload_path(
            text_value,
        )

        if local_path is not None and local_path.is_file():
            try:
                data = local_path.read_bytes()
            except OSError:
                return None

            return (
                data
                if 0 < len(data) <= PatrolReportPdfService.MAX_IMAGE_BYTES
                else None
            )

        # ไม่ดาวน์โหลด URL ภายนอกใน Worker เพื่อกัน request ที่ไม่จำเป็น
        # และลดความเสี่ยง SSRF. สำหรับรูปจากระบบให้เก็บไว้ใน /uploads
        # หรือเป็น base64/data URI.
        return None

    @staticmethod
    def _decode_base64_image(encoded: str) -> bytes | None:
        try:
            image_bytes = base64.b64decode(
                encoded.strip(),
                validate=True,
            )
        except (binascii.Error, ValueError):
            return None

        if not image_bytes:
            return None

        if len(image_bytes) > PatrolReportPdfService.MAX_IMAGE_BYTES:
            return None

        return image_bytes

    @staticmethod
    def _resolve_local_upload_path(value: str) -> Path | None:
        """
        รองรับ path ที่เก็บใน DB เช่น:
        - uploads/time_record/.../001.jpg
        - /uploads/time_record/.../001.jpg
        - http://localhost:8000/uploads/time_record/.../001.jpg

        ใช้ physical upload root เดียวกับ ImageStorageService เพื่อให้
        Backend และ PDF Worker อ่านรูปจากตำแหน่งเดียวกันตามค่า UPLOAD_ROOT.
        """
        normalized = value.replace("\\", "/")

        uploads_marker = "/uploads/"
        if uploads_marker in normalized:
            normalized = normalized.split(uploads_marker, 1)[1]
        elif normalized.startswith("uploads/"):
            normalized = normalized[len("uploads/"):]
        elif normalized.startswith("/uploads/"):
            normalized = normalized[len("/uploads/"):]
        else:
            return None

        relative_path = normalized.lstrip("/")
        uploads_root = ImageStorageService.UPLOAD_ROOT.resolve()
        candidate = (uploads_root / relative_path).resolve()

        # ป้องกัน ../ หลุดออกจาก upload root
        try:
            candidate.relative_to(uploads_root)
        except ValueError:
            return None

        return candidate

    @staticmethod
    def _first_image_value(
        row: Mapping[str, Any],
        candidate_keys: Iterable[str],
    ) -> str | None:
        for key in candidate_keys:
            value = row.get(key)

            if value is None:
                continue

            text_value = str(value).strip()

            if (
                text_value
                and text_value != "-"
                and text_value.upper() != "NULL"
            ):
                return text_value

        return None

    @staticmethod
    def _status_label(value: str) -> str:
        labels = {
            "completed": "ตรวจแล้ว",
            "in_progress": "อยู่ระหว่างการเข้าตรวจ",
            "pending": "รอดำเนินการเข้าตรวจ",
        }

        return labels.get(value.strip().lower(), value or "-")

    @staticmethod
    def _get_filter_value(
        filters: PatrolReportExportFilter,
        *names: str,
    ) -> Any:
        """อ่านค่า filter ได้ทั้งชื่อ snake_case และ camelCase."""
        for name in names:
            value = getattr(filters, name, None)

            if value is not None and str(value).strip():
                return value

        return None

    @staticmethod
    def _get_selected_plan_modes(
        filters: PatrolReportExportFilter,
    ) -> list[PatrolReportPlanMode]:
        """อ่านโหมดจาก schema ใหม่ และยังรองรับ Job เก่าที่มี plan_mode ค่าเดียว."""
        raw_modes = PatrolReportPdfService._get_filter_value(
            filters,
            "plan_modes",
            "planModes",
        )

        if raw_modes is None:
            legacy_mode = (
                PatrolReportPdfService._get_filter_value(
                    filters,
                    "plan_mode",
                    "planMode",
                )
                or "planned"
            )
            raw_modes = [legacy_mode]

        if isinstance(raw_modes, str):
            raw_modes = [raw_modes]

        selected_modes: list[PatrolReportPlanMode] = []
        for raw_mode in raw_modes:
            if raw_mode not in ("planned", "outside_plan"):
                continue

            if raw_mode not in selected_modes:
                selected_modes.append(raw_mode)

        return selected_modes or ["planned"]

    @staticmethod
    def _format_selected_filters(
        filters: PatrolReportExportFilter,
        *,
        plan_mode: PatrolReportPlanMode | None,
    ) -> str:
        """ข้อความเงื่อนไขที่เลือกดูสำหรับแสดงด้านซ้ายของส่วนหัว."""
        workday_start = PatrolReportPdfService._get_filter_value(
            filters,
            "workday_start",
            "workdayStart",
            "start_date",
            "startDate",
        )
        workday_end = PatrolReportPdfService._get_filter_value(
            filters,
            "workday_end",
            "workdayEnd",
            "end_date",
            "endDate",
        )
        shift_type = (
            PatrolReportPdfService._get_filter_value(
                filters,
                "shift_type",
                "shiftType",
            )
            or "all"
        )

        if plan_mode == "planned":
            plan_text = "การตรวจหน่วยงานตามแผน"
        elif plan_mode == "outside_plan":
            plan_text = "งานอื่น ๆ (ติดตาม / มอบหมาย)"
        else:
            plan_text = (
                "การตรวจหน่วยงานตามแผน และ "
                "งานอื่น ๆ (ติดตาม / มอบหมาย)"
            )
        shift_text = {
            "all": "ทั้งหมด",
            "day": "ผลัดกลางวัน",
            "night": "ผลัดกลางคืน",
        }.get(str(shift_type), str(shift_type))

        return (
            "ข้อมูลที่เลือกตรวจสอบ: "
            f"ช่วงวันที่ {html.escape(PatrolReportPdfService._format_thai_date(workday_start))}"
            f" - {html.escape(PatrolReportPdfService._format_thai_date(workday_end))}"
            f" | ประเภทรายงาน: {html.escape(plan_text)}"
            f" | ผลัด: {html.escape(shift_text)}"
        )

    @staticmethod
    def _format_detail_scope_summary(
        *,
        row: PatrolReportPdfRow,
        scope: PatrolReportPdfScope,
    ) -> str:
        """
        สร้าง ภาค | เขต | เส้นทาง สำหรับหน้ารายละเอียดของแต่ละแถว

        ต่างจาก _format_scope_summary() ตรงที่ route ต้องมาจาก row
        เพื่อให้กรณีเลือก "เส้นทางทั้งหมด" ยังแสดงชื่อเส้นทางของแต่ละกลุ่มได้.
        """
        department_text = (
            str(row.department_name or "").strip()
            or str(scope.department_name or "").strip()
        )
        division_text = (
            str(row.division_name or "").strip()
            or str(scope.division_name or "").strip()
        )
        route_text = (
            str(row.route_name or "").strip()
            or str(scope.route_name or "").strip()
            or (
                f"เส้นทาง {row.route_id}"
                if row.route_id is not None
                else ""
            )
        )

        return " | ".join(
            value
            for value in (
                department_text,
                division_text,
                route_text,
            )
            if value
        )

    @staticmethod
    def _format_scope_summary(
        *,
        rows: list[PatrolReportPdfRow],
        filters: PatrolReportExportFilter,
        scope: PatrolReportPdfScope,
    ) -> str:
        """แสดงชื่อ ภาค | เขต | เส้นทาง ใต้ชื่อรายงาน โดยไม่แสดงรหัส ID."""

        first_row = rows[0] if rows else None

        def get_scope_label(
            *,
            master_name: str,
            row_value: str | None,
            filter_names: tuple[str, ...],
        ) -> str | None:
            # ต้องตรวจ filter ก่อน เพื่อไม่ให้กรณีเลือก "ทั้งหมด"
            # หยิบชื่อขอบเขตจากข้อมูลแถวแรกมาแสดงโดยไม่ได้ตั้งใจ.
            filter_value = PatrolReportPdfService._get_filter_value(
                filters,
                *filter_names,
            )
            if filter_value is None:
                return None

            # เมื่อมีการเลือก filter: ตาราง master > view > ไม่พบชื่อ
            master_text = str(master_name or "").strip()
            if master_text:
                return master_text

            row_text = str(row_value or "").strip()
            if row_text:
                return row_text

            return "ไม่พบชื่อ"

        department_text = get_scope_label(
            master_name=scope.department_name,
            row_value=first_row.department_name if first_row else None,
            filter_names=("department_id", "departmentId"),
        )
        division_text = get_scope_label(
            master_name=scope.division_name,
            row_value=first_row.division_name if first_row else None,
            filter_names=("division_id", "divisionId"),
        )
        route_text = get_scope_label(
            master_name=scope.route_name,
            row_value=first_row.route_name if first_row else None,
            filter_names=("route_id", "routeId"),
        )

        # แสดงเฉพาะขอบเขตที่ผู้ใช้เลือกจริง เช่น route_id=None จะไม่แสดงเส้นทาง.
        return " | ".join(
            html.escape(scope_text)
            for scope_text in (
                department_text,
                division_text,
                route_text,
            )
            if scope_text
        )

    @staticmethod
    def _format_filter_summary(
        filters: PatrolReportExportFilter,
    ) -> str:
        """
        เก็บ method เดิมไว้สำหรับ compatibility กับ code อื่น
        แต่หน้า PDF ใหม่ใช้ _format_selected_filters() แยกจากเวลาที่ดึงข้อมูลแล้ว.
        """
        selected_modes = PatrolReportPdfService._get_selected_plan_modes(filters)
        return PatrolReportPdfService._format_selected_filters(
            filters,
            plan_mode=selected_modes[0],
        )

    @staticmethod
    def _format_thai_date(value: Any) -> str:
        parsed = PatrolReportPdfService._parse_datetime(value)

        if parsed is None:
            return "-"

        thai_months = (
            "ม.ค.",
            "ก.พ.",
            "มี.ค.",
            "เม.ย.",
            "พ.ค.",
            "มิ.ย.",
            "ก.ค.",
            "ส.ค.",
            "ก.ย.",
            "ต.ค.",
            "พ.ย.",
            "ธ.ค.",
        )

        return (
            f"{parsed.day} {thai_months[parsed.month - 1]} "
            f"{parsed.year + 543}"
        )

    @staticmethod
    def _format_thai_datetime(value: Any) -> str:
        parsed = PatrolReportPdfService._parse_datetime(value)

        if parsed is not None:
            return (
                f"{PatrolReportPdfService._format_thai_date(parsed)} "
                f"{parsed:%H:%M} น."
            )

        text_value = str(value or "").strip()
        if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", text_value):
            return f"{text_value[:5]} น."

        return "-"

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, date):
            return datetime.combine(value, datetime.min.time())

        text_value = str(value).strip()

        if not text_value:
            return None

        normalized = text_value.replace("Z", "+00:00")

        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            pass

        for format_value in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d",
        ):
            try:
                return datetime.strptime(text_value, format_value)
            except ValueError:
                continue

        return None

    @staticmethod
    def _text(value: Any, fallback: str = "-") -> str:
        """
        แปลงค่าจากฐานข้อมูลเป็นข้อความมาตรฐานสำหรับ PDF.

        - Unicode NFC
        - แปลง Unicode space เช่น NBSP เป็น space ปกติ
        - ลบ zero-width / BOM ที่มักติดมาจาก Copy/Paste
        - รวม whitespace ซ้ำให้เหลือช่องว่างเดียว
        """
        if value is None:
            return fallback

        text_value = PatrolReportPdfService._normalize_pdf_text(str(value))

        return text_value or fallback

    @staticmethod
    @lru_cache(maxsize=4096)
    def _normalize_pdf_text(value: str) -> str:
        """Normalize Unicode/whitespace โดยไม่แก้ความหมายของข้อความ."""
        if not value:
            return ""

        normalized = unicodedata.normalize("NFC", value)
        cleaned_chars: list[str] = []

        for character in normalized:
            if character in {"\u200b", "\u2060", "\ufeff"}:
                continue

            if unicodedata.category(character) == "Zs":
                cleaned_chars.append(" ")
                continue

            cleaned_chars.append(character)

        cleaned = "".join(cleaned_chars)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()

        return cleaned

    @staticmethod
    @lru_cache(maxsize=4096)
    def _thai_pdf_tokens(value: str) -> tuple[str, ...]:
        """
        ตัดคำภาษาไทยด้วย PyThaiNLP newmm.

        ใช้ขอบเขตคำจริงเพื่อหลีกเลี่ยงการตัดแบบ:
        "ประเทศไ" / "ทย"
        """
        normalized = PatrolReportPdfService._normalize_pdf_text(value)

        if not normalized:
            return ()

        return tuple(
            token
            for token in word_tokenize(
                normalized,
                engine="newmm",
                keep_whitespace=True,
            )
            if token
        )

    @staticmethod
    def _wrap_thai_pdf_text(
        value: str,
        *,
        max_width: float,
        font_name: str,
        font_size: float,
    ) -> str:
        """
        จัดบรรทัดตามขอบเขตคำไทยจริงและความกว้างจริงของฟอนต์.

        จะตัดบรรทัดระหว่าง token ก่อนเสมอ และจะ fallback ไปแบ่ง
        ภายใน token เฉพาะเมื่อ token เดียวยาวเกิน cell 29 mm จริง ๆ.
        """
        normalized = PatrolReportPdfService._normalize_pdf_text(value)

        if not normalized:
            return ""

        if max_width <= 0:
            return html.escape(normalized)

        raw_tokens = PatrolReportPdfService._thai_pdf_tokens(normalized)
        tokens = PatrolReportPdfService._group_pdf_tokens(raw_tokens)

        lines: list[str] = []
        current_line = ""

        for token in tokens:
            if not token:
                continue

            if token.isspace():
                if current_line and not current_line.endswith(" "):
                    current_line += " "
                continue

            candidate = f"{current_line}{token}" if current_line else token

            if pdfmetrics.stringWidth(candidate, font_name, font_size) <= max_width:
                current_line = candidate
                continue

            if current_line.strip():
                lines.append(current_line.rstrip())
                current_line = ""

            clean_token = token.strip()
            if not clean_token:
                continue

            if pdfmetrics.stringWidth(clean_token, font_name, font_size) <= max_width:
                current_line = clean_token
                continue

            parts = PatrolReportPdfService._split_oversized_pdf_token(
                clean_token,
                max_width=max_width,
                font_name=font_name,
                font_size=font_size,
            )

            if parts:
                lines.extend(parts[:-1])
                current_line = parts[-1]

        if current_line.strip():
            lines.append(current_line.rstrip())

        if not lines:
            lines = [normalized]

        return "<br/>".join(html.escape(line) for line in lines)

    @staticmethod
    def _group_pdf_tokens(tokens: tuple[str, ...]) -> list[str]:
        """
        รวมข้อความในวงเล็บเป็นกลุ่มเดียวเมื่อทำได้ เช่น "(พระนครใต้)"
        เพื่อไม่ให้วงเล็บเปิด/ปิดค้างคนละบรรทัดโดยไม่จำเป็น.
        """
        grouped: list[str] = []
        index = 0

        while index < len(tokens):
            token = tokens[index]

            if token == "(":
                buffer = [token]
                index += 1

                while index < len(tokens):
                    part = tokens[index]
                    buffer.append(part)
                    index += 1
                    if part == ")":
                        break

                grouped.append("".join(buffer))
                continue

            grouped.append(token)
            index += 1

        return grouped

    @staticmethod
    def _split_oversized_pdf_token(
        token: str,
        *,
        max_width: float,
        font_name: str,
        font_size: float,
    ) -> list[str]:
        """
        Fallback สำหรับ token เดียวที่กว้างเกิน 29 mm จริง ๆ.
        ไม่ใช้กับคำปกติอย่าง "ประเทศไทย" หากทั้งคำยังใส่ใน cell ได้.
        """
        clusters = PatrolReportPdfService._safe_pdf_clusters(token)

        if not clusters:
            return [token] if token else []

        parts: list[str] = []
        current = ""

        for cluster in clusters:
            candidate = f"{current}{cluster}"

            if (
                current
                and pdfmetrics.stringWidth(candidate, font_name, font_size)
                > max_width
            ):
                parts.append(current)
                current = cluster
            else:
                current = candidate

        if current:
            parts.append(current)

        return parts

    @staticmethod
    def _safe_pdf_clusters(value: str) -> list[str]:
        """ไม่แยก combining mark และสระนำไทยออกจากอักษรฐาน."""
        if not value:
            return []

        thai_leading_vowels = {"เ", "แ", "โ", "ใ", "ไ"}
        clusters: list[str] = []
        index = 0

        while index < len(value):
            character = value[index]
            cluster = character
            index += 1

            if character in thai_leading_vowels and index < len(value):
                cluster += value[index]
                index += 1

            while (
                index < len(value)
                and unicodedata.category(value[index]).startswith("M")
            ):
                cluster += value[index]
                index += 1

            clusters.append(cluster)

        return clusters

    @staticmethod
    def _looks_like_raw_base64(value: str) -> bool:
        if len(value) < 80:
            return False

        return re.fullmatch(
            r"[A-Za-z0-9+/]+={0,2}",
            value,
        ) is not None

    @staticmethod
    def _raise_if_cancelled(
        is_cancelled: CancelledCallback | None,
    ) -> None:
        if is_cancelled is not None and is_cancelled():
            raise PatrolReportPdfCancelledError()

    @staticmethod
    def _remove_partial_file(output_path: Path) -> None:
        try:
            if output_path.is_file():
                output_path.unlink()
        except OSError:
            pass

    @staticmethod
    def _register_thai_fonts() -> None:
        if PatrolReportPdfService._fonts_registered:
            return

        font_directory = (
            Path(__file__).resolve().parents[1]
            / "resources"
            / "fonts"
        )
        regular_path = font_directory / PatrolReportPdfService.FONT_REGULAR_FILE
        bold_path = font_directory / PatrolReportPdfService.FONT_BOLD_FILE

        if not regular_path.is_file() or not bold_path.is_file():
            raise PatrolReportPdfBuildError(
                "ไม่พบไฟล์ฟอนต์ Sarabun สำหรับสร้าง PDF"
            )

        pdfmetrics.registerFont(
            TTFont(
                PatrolReportPdfService.FONT_REGULAR_NAME,
                str(regular_path),
                shapable=True,
            )
        )
        pdfmetrics.registerFont(
            TTFont(
                PatrolReportPdfService.FONT_BOLD_NAME,
                str(bold_path),
                shapable=True,
            )
        )

        # รองรับข้อความที่ ReportLab แปลงจาก <b>...</b> ให้ใช้ Sarabun-SemiBold
        pdfmetrics.registerFontFamily(
            PatrolReportPdfService.FONT_REGULAR_NAME,
            normal=PatrolReportPdfService.FONT_REGULAR_NAME,
            bold=PatrolReportPdfService.FONT_BOLD_NAME,
        )

        PatrolReportPdfService._fonts_registered = True

    @staticmethod
    def _make_styles() -> dict[str, ParagraphStyle]:
        base_styles = getSampleStyleSheet()

        styles = {
            "title": ParagraphStyle(
                "PatrolReportTitle",
                parent=base_styles["Title"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TITLE,
                leading=PatrolReportPdfService.FONT_LEADING_TITLE,
                alignment=TA_CENTER,
                spaceAfter=1.5 * mm,
            ),
            "scope": ParagraphStyle(
                "PatrolReportScope",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_SCOPE,
                leading=PatrolReportPdfService.FONT_LEADING_SCOPE,
                alignment=TA_CENTER,
                textColor=colors.black,
            ),
            "subtitle": ParagraphStyle(
                "PatrolReportSubtitle",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_SUBTITLE,
                leading=PatrolReportPdfService.FONT_LEADING_SUBTITLE,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#334155"),
            ),
            "filter_left": ParagraphStyle(
                "PatrolReportFilterLeft",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_HEADER_INFO,
                leading=PatrolReportPdfService.FONT_LEADING_HEADER_INFO,
                alignment=TA_LEFT,
                textColor=colors.black,
            ),
            "generated_at_right": ParagraphStyle(
                "PatrolReportGeneratedAtRight",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_HEADER_INFO,
                leading=PatrolReportPdfService.FONT_LEADING_HEADER_INFO,
                alignment=TA_RIGHT,
                textColor=colors.black,
            ),
            "appendix_title": ParagraphStyle(
                "PatrolReportAppendixTitle",
                parent=base_styles["Heading2"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_APPENDIX_TITLE,
                leading=PatrolReportPdfService.FONT_LEADING_APPENDIX_TITLE,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#1E3A8A"),
                spaceBefore=0,
                spaceAfter=0,
            ),
            "appendix_scope": ParagraphStyle(
                "PatrolReportAppendixScope",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_SCOPE,
                leading=PatrolReportPdfService.FONT_LEADING_SCOPE,
                alignment=TA_CENTER,
                textColor=colors.black,
                spaceBefore=0,
                spaceAfter=0,
            ),
            "detail_label_right": ParagraphStyle(
                "PatrolReportDetailLabelRight",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_DETAIL,
                leading=PatrolReportPdfService.FONT_LEADING_DETAIL,
                alignment=TA_RIGHT,
                textColor=colors.black,
            ),
            "detail_value_right": ParagraphStyle(
                "PatrolReportDetailValueRight",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_DETAIL,
                leading=PatrolReportPdfService.FONT_LEADING_DETAIL,
                alignment=TA_RIGHT,
                textColor=colors.black,
            ),
            "image_section_right": ParagraphStyle(
                "PatrolReportImageSectionRight",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_IMAGE_SECTION,
                leading=PatrolReportPdfService.FONT_LEADING_IMAGE_SECTION,
                alignment=TA_RIGHT,
                textColor=colors.black,
            ),
            "image_section_left": ParagraphStyle(
                "PatrolReportImageSectionLeft",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_IMAGE_SECTION,
                leading=PatrolReportPdfService.FONT_LEADING_IMAGE_SECTION,
                alignment=TA_LEFT,
                textColor=colors.black,
            ),
            "section_title": ParagraphStyle(
                "PatrolReportSectionTitle",
                parent=base_styles["Heading2"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_SECTION_TITLE,
                leading=PatrolReportPdfService.FONT_LEADING_SECTION_TITLE,
                alignment=TA_LEFT,
                textColor=colors.HexColor("#1E3A8A"),
                spaceBefore=0,
                spaceAfter=0,
            ),
            "planned_unit_title": ParagraphStyle(
                "PatrolReportPlannedUnitTitle",
                parent=base_styles["Heading2"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.PLANNED_UNIT_TITLE_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_UNIT_TITLE_LEADING,
                alignment=TA_LEFT,
                textColor=colors.HexColor("#1E3A8A"),
                spaceBefore=0,
                spaceAfter=0,
            ),
            "header_cell": ParagraphStyle(
                "PatrolReportHeaderCell",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_HEADER,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_HEADER,
                alignment=TA_CENTER,
                textColor=colors.black,
            ),
            "table_group": ParagraphStyle(
                "PatrolReportTableGroup",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_HEADER,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_HEADER,
                alignment=TA_LEFT,
                textColor=colors.HexColor("#1E3A8A"),
            ),
            "cell": ParagraphStyle(
                "PatrolReportCell",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_CELL,
                alignment=TA_LEFT,
            ),
            "cell_center": ParagraphStyle(
                "PatrolReportCellCenter",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_CELL,
                alignment=TA_CENTER,
            ),
            "status_completed": ParagraphStyle(
                "PatrolReportStatusCompleted",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_CELL,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#15803D"),
                backColor=colors.HexColor("#DCFCE7"),
                borderColor=colors.HexColor("#86EFAC"),
                borderWidth=0.5,
                borderPadding=2,
            ),
            "status_finished": ParagraphStyle(
                "PatrolReportStatusFinished",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=6,
                leading=7.5,
                alignment=TA_CENTER,
                splitLongWords=False,
                textColor=colors.HexColor("#1D4ED8"),
                backColor=colors.HexColor("#DBEAFE"),
                borderColor=colors.HexColor("#93C5FD"),
                borderWidth=0.5,
                borderPadding=2,
            ),
            "status_in_progress": ParagraphStyle(
                "PatrolReportStatusInProgress",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_CELL,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#9A3412"),
                backColor=colors.HexColor("#FFF7ED"),
                borderColor=colors.HexColor("#FDBA74"),
                borderWidth=0.5,
                borderPadding=2,
            ),
            "status_completed_call": ParagraphStyle(
                "PatrolReportStatusCompletedCall",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_CELL,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#7E22CE"),
                backColor=colors.HexColor("#F3E8FF"),
                borderColor=colors.HexColor("#D8B4FE"),
                borderWidth=0.5,
                borderPadding=2,
            ),
            "status_pending_takeover": ParagraphStyle(
                "PatrolReportStatusPendingTakeover",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_TABLE_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_TABLE_CELL,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#854D0E"),
                backColor=colors.HexColor("#FEF3C7"),
                borderColor=colors.HexColor("#F59E0B"),
                borderWidth=0.5,
                borderPadding=2,
            ),
            "operator_cell": ParagraphStyle(
                "PatrolReportOperatorCell",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_OPERATOR_CELL,
                leading=PatrolReportPdfService.FONT_LEADING_OPERATOR_CELL,
                alignment=TA_LEFT,
            ),
            "detail_cell_center": ParagraphStyle(
                "PatrolReportDetailCellCenter",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_DETAIL,
                leading=PatrolReportPdfService.FONT_LEADING_DETAIL,
                alignment=TA_CENTER,
            ),
            "detail_cell_left": ParagraphStyle(
                "PatrolReportDetailCellLeft",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_DETAIL,
                leading=PatrolReportPdfService.FONT_LEADING_DETAIL,
                alignment=TA_LEFT,
                textColor=colors.black,
            ),
            "image_label": ParagraphStyle(
                "PatrolReportImageLabel",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_BOLD_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_IMAGE_LABEL,
                leading=PatrolReportPdfService.FONT_LEADING_IMAGE_LABEL,
                alignment=TA_CENTER,
            ),
            "image_empty": ParagraphStyle(
                "PatrolReportImageEmpty",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.FONT_SIZE_IMAGE_EMPTY,
                leading=PatrolReportPdfService.FONT_LEADING_IMAGE_EMPTY,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#64748B"),
            ),
        }

        # Planned work-report styles: separate from existing image/unplanned styles.
        styles.update({
            "planned_section": ParagraphStyle(
                "PlannedReportBlueSection",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.PLANNED_HEADING_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_HEADING_LEADING,
                textColor=colors.white,
                alignment=TA_LEFT,
            ),
            "planned_site": ParagraphStyle(
                "PlannedReportSiteHeading",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.PLANNED_SUBHEADING_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_HEADING_LEADING,
            ),
            "planned_text": ParagraphStyle(
                "PlannedReportItemText",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.PLANNED_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_FONT_LEADING,
                alignment=TA_LEFT,
            ),
            "planned_center": ParagraphStyle(
                "PlannedReportCenter",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.PLANNED_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_FONT_LEADING,
                alignment=TA_CENTER,
            ),
            "planned_table_header": ParagraphStyle(
                "PlannedReportHeadcountHeader",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.PLANNED_SUBHEADING_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_FONT_LEADING,
                alignment=TA_CENTER,
            ),
            "planned_absent": ParagraphStyle(
                "PlannedReportAbsent",
                parent=base_styles["Normal"],
                fontName=PatrolReportPdfService.FONT_REGULAR_NAME,
                fontSize=PatrolReportPdfService.PLANNED_FONT_SIZE,
                leading=PatrolReportPdfService.PLANNED_FONT_LEADING,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#C00000"),
            ),
        })
        styles["planned_section_yellow"] = styles["planned_section"].clone(
            "PlannedReportYellowSection",
            textColor=colors.HexColor("#111827"),
        )

        # เปิด OpenType shaping สำหรับข้อความภาษาไทย
        # เพื่อจัดตำแหน่งสระและวรรณยุกต์ให้สัมพันธ์กับพยัญชนะอย่างถูกต้อง
        for style in styles.values():
            style.shaping = True

        return styles

    @staticmethod
    def _create_numbered_canvas(
        *args: Any,
        **kwargs: Any,
    ) -> PatrolReportPdfNumberedCanvas:
        """สร้าง Canvas ที่แสดงเลขหน้าแบบ X/จำนวนหน้าทั้งหมด."""
        # บีบอัด content stream ของข้อความ เส้น และตารางใน PDF
        kwargs["pageCompression"] = 1

        return PatrolReportPdfNumberedCanvas(
            *args,
            footer_right_margin=8 * mm,
            footer_y=8 * mm,
            font_name=PatrolReportPdfService.FONT_REGULAR_NAME,
            font_size=PatrolReportPdfService.FONT_SIZE_FOOTER,
            **kwargs,
        )
