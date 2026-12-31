import { tr, getLanguage } from './i18n';
import { useEffect, useState } from 'react';
import { Edit3, LoaderCircle, Plus, RefreshCw, Save, Search, X } from 'lucide-react';
import { api } from './api';
import { periodLabel } from './types';
import type { Department, Period } from './types';

const roleLabels: Record<string, string> = {
  teacher: 'Преподаватель', admin: 'Администратор', head_of_school: 'Руководитель школы', head_of_department: 'Заведующий кафедрой',
};

type ManagedUser = {
  _id: string; fullName: string; email: string; roles: string[]; isActive: boolean; profileComplete: boolean;
  departmentId?: string | null; position?: string; lastLoginAt?: string; revision?: number;
};
type ManagedPeriod = Period & { visitsRequired: number; revision?: number };

function UserEditor({ user, userId, departments, onClose, onSaved }: {
  user: ManagedUser; userId: string; departments: Department[]; onClose: () => void; onSaved: () => void;
}) {
  const [roles, setRoles] = useState(user.roles);
  const [active, setActive] = useState(user.isActive);
  const [department, setDepartment] = useState(user.departmentId ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const self = user._id === userId;
  const save = async () => {
    setBusy(true); setError('');
    try {
      await api('/api/admin/users/' + user._id, 'PATCH', { roles, isActive: active, departmentId: department || null, revision: user.revision ?? 0 });
      onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось сохранить."));
    } finally { setBusy(false); }
  };
  return <div className="dialog-backdrop"><form className="dialog panel management-dialog" role="dialog" aria-modal="true" aria-labelledby="user-editor-title" onSubmit={event => { event.preventDefault(); void save(); }}>
    <div className="dialog-heading"><h2 id="user-editor-title">{tr("Права пользователя")}</h2><button className="icon-button" type="button" onClick={onClose} disabled={busy} aria-label={tr("Закрыть")}><X size={20}/></button></div>
    <div className="management-identity"><strong>{user.fullName}</strong><span>{user.email}</span></div>
    <fieldset className="form-field"><legend>{tr("Роли")}</legend><div className="management-roles">
      {Object.entries(roleLabels).map(([role,label]) => <label key={role} className="choice"><input type="checkbox" checked={roles.includes(role)} disabled={self && role === 'admin'} onChange={event => setRoles(previous => event.target.checked ? [...previous,role] : previous.filter(item => item !== role))}/><span>{tr(label)}</span></label>)}
    </div></fieldset>
    <label className="form-field"><span>{tr("Подразделение")}</span><select className="input" value={department} onChange={event => setDepartment(event.target.value)}><option value="">{tr("Не указано")}</option>{departments.map(unit => <option key={unit._id} value={unit._id}>{unit.name[getLanguage()]}</option>)}</select></label>
    <label className="choice"><input type="checkbox" checked={active} disabled={self} onChange={event => setActive(event.target.checked)}/><span>{tr("Учётная запись активна")}</span></label>
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    <div className="form-footer"><button className="button secondary" type="button" disabled={busy} onClick={onClose}>{tr("Отмена")}</button><button className="button primary" type="submit" disabled={busy || !roles.length}>{busy ? <LoaderCircle className="spin" size={17}/> : <Save size={17}/>} {tr("Сохранить")}</button></div>
  </form></div>;
}

export function UserManagement({ userId, departments, onChanged }: { userId: string; departments: Department[]; onChanged: () => void }) {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [selected, setSelected] = useState<ManagedUser | null>(null);
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const load = async () => {
    setLoading(true); setError('');
    try { setUsers(await api<ManagedUser[]>('/api/admin/users')); }
    catch (cause) { setError(cause instanceof Error ? cause.message : tr("Не удалось загрузить пользователей.")); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); }, []);
  const filtered = users.filter(user => (user.fullName + ' ' + user.email).toLowerCase().includes(search.trim().toLowerCase()));
  return <section className="panel records-panel">
    <div className="table-toolbar"><div><h3>{tr("Пользователи")}</h3><span className="muted">{users.length} {tr("зарегистрировано")}</span></div><button className="button secondary" onClick={() => void load()}><RefreshCw size={16}/> {tr("Обновить")}</button></div>
    <div className="table-toolbar management-search"><div className="search-field"><Search size={18}/><input placeholder={tr("ФИО или email")} value={search} onChange={event => setSearch(event.target.value)} aria-label={tr("Поиск пользователей")}/></div></div>
    {error && <div className="notice error">{tr(error)}</div>}
    {loading ? <p className="empty-state">{tr("Загрузка…")}</p> : <div className="records-table-wrap"><table className="records-table management-table"><thead><tr><th>{tr("Пользователь")}</th><th>{tr("Роли")}</th><th>{tr("Подразделение")}</th><th>{tr("Статус")}</th><th><span className="sr-only">{tr("Действия")}</span></th></tr></thead>
    <tbody>{filtered.map(user => <tr key={user._id}><td><strong>{user.fullName}</strong><small>{user.email}</small></td><td>{user.roles.map(role => <span className="role-tag" key={role}>{tr(roleLabels[role] ?? role)}</span>)}</td><td>{departments.find(unit => unit._id === user.departmentId)?.name[getLanguage()] ?? '—'}</td><td><span className={'status ' + (user.isActive ? 'status-confirmed' : 'status-returned')}><i/>{user.isActive ? tr("Активен") : tr("Отключён")}</span><small>{user.profileComplete ? tr("Профиль заполнен") : tr("Профиль не заполнен")}</small></td><td><button className="button secondary" onClick={() => setSelected(user)}><Edit3 size={15}/> {tr("Права")}</button></td></tr>)}</tbody></table>{!filtered.length && <div className="empty-state">{tr("Пользователи не найдены")}</div>}</div>}
    {selected && <UserEditor key={selected._id} user={selected} userId={userId} departments={departments} onClose={() => setSelected(null)} onSaved={() => { setSelected(null); void load(); onChanged(); }}/>}
  </section>;
}

function PeriodEditor({ period, demoMode, onClose, onSaved }: { period: ManagedPeriod | null; demoMode: boolean; onClose: () => void; onSaved: () => void }) {
  const today = new Date();
  const currentStart = today.getMonth() >= 7 ? today.getFullYear() : today.getFullYear()-1;
  const [year, setYear] = useState(period?.academicYear ?? (currentStart + '-' + (currentStart+1)));
  const [periodType, setPeriodType] = useState<'semester' | 'trimester'>(period?.periodType ?? (demoMode ? 'semester' : 'trimester'));
  const [periodNumber, setPeriodNumber] = useState(period?.periodNumber ?? period?.semester ?? 1);
  const [start, setStart] = useState(period?.startDate.slice(0,10) ?? '');
  const [end, setEnd] = useState(period?.endDate.slice(0,10) ?? '');
  const [norm, setNorm] = useState(period?.visitsRequired ?? 2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const save = async () => {
    setBusy(true); setError('');
    try {
      await api(period ? '/api/admin/periods/' + period._id : '/api/admin/periods', period ? 'PATCH' : 'POST',
        { academicYear: year, periodType, periodNumber, startDate: start, endDate: end, visitsRequired: norm, ...(period ? {revision: period.revision ?? 0} : {}) });
      onSaved();
    } catch (cause) { setError(cause instanceof Error ? cause.message : tr("Не удалось сохранить период.")); }
    finally { setBusy(false); }
  };
  return <div className="dialog-backdrop"><form className="dialog panel management-dialog" role="dialog" aria-modal="true" aria-labelledby="period-editor-title" onSubmit={event => { event.preventDefault(); void save(); }}>
    <div className="dialog-heading"><h2 id="period-editor-title">{period ? tr("Изменить учебный период") : tr("Новый учебный период")}</h2><button className="icon-button" type="button" disabled={busy} onClick={onClose} aria-label={tr("Закрыть")}><X size={20}/></button></div>
    <div className="management-grid">
      <label className="form-field"><span>{tr("Учебный год")}</span><input className="input" value={year} pattern="[0-9]{4}-[0-9]{4}" placeholder="2026-2027" required onChange={event => setYear(event.target.value)}/></label>
      <label className="form-field"><span>{tr("Тип учебного периода")}</span><select className="input" value={periodType} onChange={event => { const next = event.target.value as 'semester' | 'trimester'; setPeriodType(next); if (next === 'semester' && periodNumber === 3) setPeriodNumber(2); }}><option value="trimester">{tr("Триместр")}</option><option value="semester">{tr("Семестр")}</option></select></label>
      <label className="form-field"><span>{tr("Номер периода")}</span><select className="input" value={periodNumber} onChange={event => setPeriodNumber(Number(event.target.value))}>{(periodType === 'trimester' ? [1,2,3] : [1,2]).map(number => <option key={number} value={number}>{number} {periodType === 'trimester' ? tr("триместр") : tr("семестр")}</option>)}</select></label>
      <label className="form-field"><span>{tr("Начало периода")}</span><input className="input" type="date" value={start} required onChange={event => setStart(event.target.value)}/></label>
      <label className="form-field"><span>{tr("Конец периода")}</span><input className="input" type="date" value={end} min={start} required onChange={event => setEnd(event.target.value)}/></label>
    </div>
    <label className="form-field"><span>{tr("Норма посещений на преподавателя")}</span><input className="input" type="number" min={0} max={100} step={1} value={norm} required onChange={event => setNorm(Number(event.target.value))}/></label>
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    <div className="form-footer"><button className="button secondary" type="button" disabled={busy} onClick={onClose}>{tr("Отмена")}</button><button className="button primary" type="submit" disabled={busy || !start || !end}>{busy ? <LoaderCircle className="spin" size={17}/> : <Save size={17}/>} {tr("Сохранить")}</button></div>
  </form></div>;
}

export function PeriodManagement({ demoMode, onChanged }: { demoMode: boolean; onChanged: () => void }) {
  const [periods, setPeriods] = useState<ManagedPeriod[]>([]);
  const [editor, setEditor] = useState<{ period: ManagedPeriod | null } | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const load = async () => {
    setLoading(true); setError('');
    try { setPeriods(await api<ManagedPeriod[]>('/api/admin/periods')); }
    catch (cause) { setError(cause instanceof Error ? cause.message : tr("Не удалось загрузить периоды.")); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); }, []);
  return <section className="panel records-panel">
    <div className="table-toolbar"><div><h3>{tr("Учебные периоды")}</h3><span className="muted">{tr("Триместры, семестры и нормы посещений")}</span></div><button className="button primary" onClick={() => setEditor({period:null})}><Plus size={18}/> {tr("Добавить период")}</button></div>
    {error && <div className="notice error">{tr(error)}</div>}
    {loading ? <p className="empty-state">{tr("Загрузка…")}</p> : <div className="records-table-wrap"><table className="records-table management-table"><thead><tr><th>{tr("Учебный год")}</th><th>{tr("Период")}</th><th>{tr("Начало и конец")}</th><th>{tr("Норма")}</th><th><span className="sr-only">{tr("Действия")}</span></th></tr></thead><tbody>
      {periods.map(period => <tr key={period._id}><td><strong>{period.academicYear}</strong></td><td>{periodLabel(period)}</td><td>{period.startDate.slice(0,10)} — {period.endDate.slice(0,10)}</td><td>{period.visitsRequired}</td><td><button className="button secondary" onClick={() => setEditor({period})}><Edit3 size={15}/> {tr("Изменить")}</button></td></tr>)}
    </tbody></table>{!periods.length && <div className="empty-state"><h3>{tr("Учебных периодов пока нет")}</h3><p>{tr("Добавьте период, чтобы преподаватели могли создавать листы.")}</p></div>}</div>}
    {editor && <PeriodEditor key={editor.period?._id ?? 'new'} period={editor.period} demoMode={demoMode} onClose={() => setEditor(null)} onSaved={() => {setEditor(null); void load(); onChanged();}}/>}
  </section>;
}
