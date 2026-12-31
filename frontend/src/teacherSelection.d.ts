import type { Teacher, Department, Period } from './types';
export function defaultPeriodId(periods: Period[], now?: Date): string;
export function filterColleagues(teachers: Teacher[], departments: Department[], observerId: string,
  search: string, schoolId: string, departmentId: string): Teacher[];
