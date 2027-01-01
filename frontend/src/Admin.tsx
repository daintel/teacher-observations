import { tr, getLanguage } from './i18n';
import { useEffect, useRef, useState } from 'react';
import { BarChart3, ClipboardList, Filter, RefreshCw } from 'lucide-react';
import { api } from './api';
import { UserManagement, PeriodManagement } from './AdminManagement';
import { Directories } from './Directories';
import { Reports } from './Reports';
import { AdminRegistry } from './AdminRegistry';
import { AuditLog } from './AuditLog';
import { AdminAnalytics } from './AdminAnalytics';
import type { AnalyticsData } from './AdminAnalytics';
import type { RegistryRow } from './AdminRegistry';
import { statusLabels, periodLabel } from './types';
import type { Department, Period, Teacher } from './types';

const conclusions: Record<string, string> = { C1: 'Соответствует требованиям', C2: 'Отдельные замечания', C3: 'Повторное посещение', C4: 'Рассмотрение в школе' };
type AdminContext = { teachers: Teacher[]; departments: Department[]; periods: Period[] };

export function Admin({ userId, canManage, demoMode, onContextChanged, reportId }: {
  userId: string; canManage: boolean; demoMode: boolean; onContextChanged: (context: AdminContext) => void; reportId?: string;
}) {
  const [context, setContext] = useState<AdminContext>({teachers:[],departments:[],periods:[]});
  const { teachers, departments, periods } = context;
  const [tab, setTab] = useState<'registry' | 'analytics' | 'directories' | 'users' | 'periods' | 'reports' | 'audit'>(reportId ? 'reports' : 'analytics');
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [rows, setRows] = useState<RegistryRow[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const requestVersion = useRef(0);
  const [loadedQuery,setLoadedQuery] = useState('');
  const query = new URLSearchParams({...Object.fromEntries(Object.entries(filters).filter(([, value]) => value)),uiLanguage:getLanguage()}).toString();
  const load = async () => {
    const version = ++requestVersion.current;
    if (tab !== 'analytics' && tab !== 'registry') { setLoading(false); return; }
    setLoading(true); setError('');
    try {
      if (tab === 'registry') {
        const data = await api<RegistryRow[]>('/api/admin/registry?' + query);
        if (version === requestVersion.current) { setRows(data); setLoadedQuery('registry:'+query); }
      } else {
        const data = await api<AnalyticsData>('/api/admin/analytics?' + query);
        if (version === requestVersion.current) { setAnalytics(data); setLoadedQuery('analytics:'+query); }
      }
    } catch (cause) {
      if (version === requestVersion.current) setError(cause instanceof Error ? cause.message : tr("Ошибка загрузки"));
    } finally { if (version === requestVersion.current) setLoading(false); }
  };
  const loadContext = async () => {
    try {
      const result = await api<AdminContext>('/api/admin/context');
      setContext(result);
      if (canManage) onContextChanged(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось загрузить справочники."));
    }
  };
  const refreshManagement = () => { void loadContext(); void load(); };
  useEffect(() => { void loadContext(); }, [userId]);
  useEffect(() => { if (reportId) setTab('reports'); }, [reportId]);
  useEffect(() => { void load(); }, [query, tab]);
  const field = (name: string, label: string, choices: { value: string; label: string }[]) => <label className="form-field"><span>{tr(label)}</span><select className="input" value={filters[name] ?? ''} onChange={e => setFilters(previous => ({ ...previous, [name]: e.target.value }))}><option value="">{tr("Все")}</option>{choices.map(choice => <option key={choice.value} value={choice.value}>{tr(choice.label)}</option>)}</select></label>;
  return <div className="page admin-page">
    <div className="page-heading"><div><h1>{tr("Администрирование")}</h1><p>{tr("Реестр взаимопосещений и аналитика университета ·")} {demoMode ? tr("учебный режим") : tr("корпоративный режим")}</p></div><button className="button secondary" onClick={refreshManagement}><RefreshCw size={17} /> {tr("Обновить")}</button></div>
    <div className="tabs panel admin-tabs"><button className={tab === 'analytics' ? 'active' : ''} onClick={() => setTab('analytics')}><BarChart3 size={17} /> {tr("Аналитика")}</button><button className={tab === 'registry' ? 'active' : ''} onClick={() => setTab('registry')}><ClipboardList size={17} /> {tr("Реестр")}</button><button className={tab === 'directories' ? 'active' : ''} onClick={() => setTab('directories')}>{tr("Справочники")}</button><button className={tab === 'reports' ? 'active' : ''} onClick={() => setTab('reports')}>{tr("Отчёты")}</button>{canManage && <><button className={tab === 'users' ? 'active' : ''} onClick={() => setTab('users')}>{tr("Пользователи")}</button><button className={tab === 'periods' ? 'active' : ''} onClick={() => setTab('periods')}>{tr("Учебные периоды")}</button><button className={tab === 'audit' ? 'active' : ''} onClick={() => setTab('audit')}>{tr("Журнал действий")}</button></>}</div>
    {(tab === 'registry' || tab === 'analytics') && <section className="panel admin-filters"><div className="admin-filter-header"><h3><Filter size={17} /> {tr("Фильтры")}</h3><button className="text-button" onClick={() => setFilters({})}>{tr("Сбросить")}</button></div><div className="admin-filter-grid">
      {field('academicPeriodId',tr("Учебный период"),periods.map(item=>({value:item._id,label:item.academicYear + ', ' + periodLabel(item)})))}
      {field('departmentId',tr("Подразделение"),departments.map(item=>({value:item._id,label:item.name[getLanguage()]})))}
      {field('observerId',tr("Наблюдатель"),teachers.map(item=>({value:item._id,label:item.fullName})))}
      {field('observedTeacherId',tr("Преподаватель"),teachers.map(item=>({value:item._id,label:item.fullName})))}
      {field('lessonType',tr("Вид занятия"),[{value:'lecture',label:tr("Лекция")},{value:'practical',label:tr("Практическое")},{value:'laboratory',label:tr("Лабораторное")}])}
      {field('language',tr("Язык"),['RU','KZ','EN'].map(value=>({value,label:value})))}
      {field('conclusion',tr("Заключение"),Object.entries(conclusions).map(([value,label])=>({value,label})))}
      {tab === 'registry' && field('status',tr("Статус"),Object.entries(statusLabels).map(([value,label])=>({value,label})))}
      <label className="form-field"><span>{tr("Дата с")}</span><input className="input" type="date" value={filters.fromDate ?? ''} onChange={e=>setFilters(p=>({...p,fromDate:e.target.value}))}/></label>
      <label className="form-field"><span>{tr("Дата по")}</span><input className="input" type="date" value={filters.toDate ?? ''} onChange={e=>setFilters(p=>({...p,toDate:e.target.value}))}/></label>
    </div></section>}
    {error && <div className="notice error">{tr(error)}</div>}
    {loading && <p className="muted">{tr("Загрузка данных…")}</p>}
    {tab === 'analytics' && analytics && !loading && loadedQuery === 'analytics:'+query && <AdminAnalytics key={query} data={analytics} query={query} demoMode={demoMode}/>}
    {tab === 'registry' && !loading && loadedQuery === 'registry:'+query && <AdminRegistry rows={rows} query={query} filters={filters}/>}
    {tab === 'users' && canManage && <UserManagement userId={userId} departments={departments} onChanged={refreshManagement}/>}
    {tab === 'audit' && canManage && <AuditLog/>}
    {tab === 'reports' && <Reports key={userId + ':' + canManage} periods={periods} departments={departments} highlightId={reportId} canCreate={canManage}/>}
    {tab === 'periods' && canManage && <PeriodManagement demoMode={demoMode} onChanged={refreshManagement}/>}
    {tab === 'directories' && (canManage ? <Directories onChanged={refreshManagement}/> : <div className="admin-charts"><section className="panel admin-chart"><h3>{tr("Преподаватели")}</h3>{teachers.map(t=><div className="admin-directory" key={t._id}><strong>{t.fullName}</strong><span>{t.position}</span></div>)}</section><section className="panel admin-chart"><h3>{tr("Подразделения")}</h3>{departments.map(d=><div className="admin-directory" key={d._id}>{d.name[getLanguage()]}</div>)}</section><section className="panel admin-chart"><h3>{tr("Учебные периоды")}</h3>{periods.map(p=><div className="admin-directory" key={p._id}>{p.academicYear} · {periodLabel(p)}</div>)}</section></div>)}
  </div>;
}
