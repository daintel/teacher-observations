import { tr } from './i18n';
export type Language = 'RU' | 'KZ' | 'EN';
export type Translation = Record<Language, string>;
export type Status = 'draft' | 'pending' | 'returned' | 'recalled' | 'confirmed';

export interface Teacher {
  _id: string;
  fullName: string;
  position: string;
  departmentId: string;
  receivedVisits?: number;
}

export interface Department {
  _id: string;
  name: Translation;
  parentId: string | null;
  type?: 'school' | 'department';
}

export interface Period {
  _id: string;
  academicYear: string;
  periodType: 'semester' | 'trimester';
  periodNumber: number;
  semester?: number;
  startDate: string;
  endDate: string;
}

export function periodLabel(period: Period) {
  const kind = period.periodType === 'trimester' ? tr("триместр") : tr("семестр");
  return (period.periodNumber ?? period.semester) + ' ' + kind;
}

export interface Choice {
  code: string;
  label: Translation;
}

export interface Field {
  code: string;
  label: Translation;
  type: 'reference' | 'date' | 'text' | 'attendance' | 'single' | 'time_interval' | 'multiple' | 'score' | 'text_list';
  required: boolean;
  options?: Choice[];
  otherTextField?: string;
}

export interface Section {
  code: string;
  title: Translation;
  fields: Field[];
  practiceHeading?: Translation;
}

export interface Template {
  _id: string;
  version: number;
  status?: 'draft' | 'published' | 'archived';
  title: Translation;
  languages: Language[];
  ratingScale: { value: number; label: Translation }[];
  sections: Section[];
}

export interface CatalogEntry {
  _id: string;
  code: string;
  kind: 'discipline' | 'group';
  name: Translation;
}

export interface Observation {
  _id: string;
  number: string;
  observerId: string;
  observedTeacherId: string;
  templateId: string;
  academicPeriodId: string;
  language: Language;
  status: Status;
  createdAt: string;
  updatedAt: string;
  lessonTopic?: string;
  discipline?: string;
  observationDate?: string;
  scores?: Record<string, number | null>;
  deadline?: string | null;
  submittedAt?: string;
  confirmedAt?: string;
  returnReason?: string;
  observedTeacherComment?: string;
  statusHistory?: { action: string; fromStatus: Status | null; toStatus: Status; actorId: string; at: string; comment?: string }[];
  observer?: Pick<Teacher, '_id' | 'fullName'>;
  observedTeacher?: Pick<Teacher, '_id' | 'fullName'>;
  [key: string]: unknown;
}

export const statusLabels: Record<Status, string> = {
  draft: 'Черновик',
  pending: 'На согласовании',
  returned: 'Возвращён',
  recalled: 'Отозван',
  confirmed: 'Подтверждён',
};

export const languageLabels: Record<Language, string> = {
  RU: 'Русский', KZ: 'Қазақша', EN: 'English',
};
