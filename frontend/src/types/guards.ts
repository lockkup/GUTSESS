
 // src/types/guards.ts

/** ข้อมูลพื้นฐานจากตาราง guards เดิม (Read-only) */
export type GuardsResponse = {
  guards_id: string;
  fullname: string;
  position: string;
};

/** GET /api/guards/{guards_id} - ใช้ค้นหาพนักงานในรายงานตามแผน */
export type GuardLookupResponse = {
  employee_code: string;
  name_prefix: string | null;
  full_name: string;
  position_name: string | null;
};
