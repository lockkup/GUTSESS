from .audit_logs import AuditLog
from .checkpoint_assignment import CheckpointAssignment
from .checkpoint_assignment_call import CheckpointAssignmentCall
from .checkpoint_assignment_change import CheckpointAssignmentChange
from .checkpoint_schedule import CheckpointSchedule
from .checkpoint_schedule_change import CheckpointScheduleChange
from .checkpoint_schedule_item import CheckpointScheduleItem
from .checkpoint_schedule_item_change import CheckpointScheduleItemChange
from .departments import Department
from .divisions import Divisions
from .employee_office_organization import EmployeeOfficeOrganization
from .employee_permissions import EmployeePermission
from .employees import Employees
from .face_profile import FaceProfile
from .face_profile_change import FaceProfileChange
from .guards import Guards
from .name_prefixs import NamePrefix
from .positions import Position
from .report_export_job import ReportExportJob
from .roles import Role
from .route import Route
from .route_location_update_setting import RouteLocationUpdateSetting
from .route_site_location import RouteSiteLocation
from .route_site_location_change import RouteSiteLocationChange
from .shift import Shift
from .shift_change import ShiftChange
from .site_location import SiteLocation
from .site_location_change import SiteLocationChange
from .time_record import TimeRecord
from .time_record_image import TimeRecordImage
from .work_report import WorkReport
from .work_report_document_sequence import WorkReportDocumentSequence
from .work_report_detail import WorkReportDetail
from .work_report_item import WorkReportItem
from .work_report_item_type import WorkReportItemType

# ============================================================
# Planned Work Report - New Models
# ============================================================

from .work_report_plan_item import WorkReportPlanItem
from .work_report_personnel import WorkReportPersonnel
from .work_report_personnel_position import WorkReportPersonnelPosition

# ============================================================
# Existing Work Report Models
# ============================================================

from .work_report_purpose import WorkReportPurpose
from .work_report_purpose_selection import WorkReportPurposeSelection

# ============================================================
# Planned Work Report - Site Access
# ============================================================

from .work_report_site_access import WorkReportSiteAccess


__all__ = [
    "AuditLog",
    "CheckpointAssignment",
    "CheckpointAssignmentCall",
    "CheckpointAssignmentChange",
    "CheckpointSchedule",
    "CheckpointScheduleChange",
    "CheckpointScheduleItem",
    "CheckpointScheduleItemChange",
    "Department",
    "Divisions",
    "EmployeeOfficeOrganization",
    "EmployeePermission",
    "Employees",
    "FaceProfile",
    "FaceProfileChange",
    "Guards",
    "NamePrefix",
    "Position",
    "ReportExportJob",
    "Role",
    "Route",
    "RouteLocationUpdateSetting",
    "RouteSiteLocation",
    "RouteSiteLocationChange",
    "Shift",
    "ShiftChange",
    "SiteLocation",
    "SiteLocationChange",
    "TimeRecord",
    "TimeRecordImage",
    "WorkReport",
    "WorkReportDocumentSequence",
    "WorkReportDetail",
    "WorkReportItem",
    "WorkReportItemType",
    "WorkReportPlanItem",
    "WorkReportPersonnel",
    "WorkReportPersonnelPosition",
    "WorkReportPurpose",
    "WorkReportPurposeSelection",
    "WorkReportSiteAccess",
]
