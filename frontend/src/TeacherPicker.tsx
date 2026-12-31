import { useEffect, useState } from 'react';
import { api } from './api';
import { getLanguage, tr } from './i18n';
import { filterColleagues } from './teacherSelection.js';
import type { Department, Teacher } from './types';

export function TeacherPicker({ observerId, teachers, departments, selected, periodId, disabled, onSelect }: {
  observerId: string; teachers: Teacher[]; departments: Department[]; selected: string;
  periodId: string; disabled: boolean; onSelect: (id: string) => void;
}) {
  const [search, setSearch] = useState('');
  const [schoolId, setSchoolId] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [counts, setCounts] = useState<{ periodId: string; values: Record<string, number> } | null>(null);
  const [countError, setCountError] = useState(false);
  const [retry, setRetry] = useState(0);
  const visible = filterColleagues(teachers, departments, observerId, search, schoolId, departmentId);
  const schools = departments.filter(unit => unit.type === 'school' || !unit.parentId);
  const units = departments.filter(unit => unit.parentId && (!schoolId || unit.parentId === schoolId));
  const chosen = visible.find(teacher => teacher._id === selected);
  const chosenUnit = departments.find(unit => unit._id === chosen?.departmentId);
  const chosenSchool = departments.find(unit => unit._id === chosenUnit?.parentId);
  const language = getLanguage();

  useEffect(() => {
    if (selected && !filterColleagues(teachers, departments, observerId, search, schoolId, departmentId)
      .some(teacher => teacher._id === selected)) onSelect('');
  }, [teachers, departments, observerId, search, schoolId, departmentId, selected, onSelect]);

  useEffect(() => {
    let cancelled = false;
    setCountError(false);
    setCounts(null);
    if (periodId) {
      void api<Teacher[]>('/api/teachers?academicPeriodId=' + encodeURIComponent(periodId)).then(data => {
        if (!cancelled) setCounts({ periodId, values: Object.fromEntries(data.map(teacher => [teacher._id, teacher.receivedVisits ?? 0])) });
      }).catch(() => { if (!cancelled) setCountError(true); });
    }
    return () => { cancelled = true; };
  }, [periodId, retry]);

  return <fieldset className="teacher-picker" disabled={disabled}>
    <legend>{tr('Выбор преподавателя')}</legend>
    <div className="teacher-filter-grid">
      <label className="form-field span-both"><span>{tr('Поиск по ФИО')}</span>
        <input className="input" type="search" maxLength={120} value={search}
          placeholder={tr('Введите имя или фамилию')} onChange={event => setSearch(event.target.value)} />
      </label>
      <label className="form-field"><span>{tr('Школа')}</span>
        <select className="input" value={schoolId} onChange={event => { setSchoolId(event.target.value); setDepartmentId(''); }}>
          <option value="">{tr('Все школы')}</option>
          {schools.map(unit => <option key={unit._id} value={unit._id}>{unit.name[language]}</option>)}
        </select>
      </label>
      <label className="form-field"><span>{tr('Кафедра')}</span>
        <select className="input" value={departmentId} onChange={event => setDepartmentId(event.target.value)}>
          <option value="">{tr('Все кафедры')}</option>
          {units.map(unit => <option key={unit._id} value={unit._id}>{unit.name[language]}</option>)}
        </select>
      </label>
    </div>
    <div className="teacher-results" role="status">
      <span>{tr('Найдено преподавателей: {0}', [visible.length])}</span>
      {(search || schoolId || departmentId) && <button className="text-button" type="button"
        onClick={() => { setSearch(''); setSchoolId(''); setDepartmentId(''); }}>{tr('Сбросить фильтры')}</button>}
    </div>
    <label className="form-field"><span>{tr('Посещённый преподаватель')} <span className="required">*</span></span>
      <select className="input" value={chosen ? selected : ''} onChange={event => onSelect(event.target.value)} required>
        <option value="" disabled>{tr('Выберите преподавателя')}</option>
        {visible.map(teacher => <option value={teacher._id} key={teacher._id}>{teacher.fullName}</option>)}
      </select>
    </label>
    {!visible.length && <p className="muted">{tr('По этим фильтрам преподаватели не найдены.')}</p>}
    {chosen && <div className="teacher-preview">
      <div className="avatar">{chosen.fullName.split(' ').slice(0, 2).map(word => word[0]).join('')}</div>
      <div><strong>{chosen.fullName}</strong>
        <span>{[chosenSchool?.name[language], chosenUnit?.name[language]].filter(Boolean).join(' / ') || chosen.position}</span>
        <span aria-live="polite">{!periodId ? tr('Выберите период для просмотра посещений.')
          : countError ? tr('Не удалось загрузить количество посещений.')
          : counts?.periodId !== periodId ? tr('Загрузка посещений…')
          : tr('Подтверждённых посещений за выбранный период: {0}', [counts.values[chosen._id] ?? 0])}</span>
        {countError && <button className="text-button" type="button" onClick={() => setRetry(value => value + 1)}>{tr('Повторить')}</button>}
      </div>
    </div>}
  </fieldset>;
}
