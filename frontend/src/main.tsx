import { tr, getLanguage, localeTag, LocaleProvider, LocalePicker, useLocale, hasStoredLanguage } from './i18n';
import { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowRight, BookOpenCheck, CheckCircle2, ChevronDown, ClipboardList, FilePenLine, FileText, GraduationCap, Inbox, LayoutList, LoaderCircle, Plus, Search, Send } from 'lucide-react';
import { api } from './api';
import { ObservationEditor } from './Editor';
import { Admin } from './Admin';
import { Notifications } from './Notifications';
import { languageLabels, statusLabels, periodLabel } from './types';
import type { Department, Language, Observation, Period, Status, Teacher, Template } from './types';
import './styles.css';

type AuthUser = Teacher & { email: string; roles: string[]; profileComplete: boolean; uiLanguage?: Language | null };
type AuthState = { user: AuthUser | null; local: boolean };
const roleNames: Record<string, string> = {teacher: 'Преподаватель', admin: 'Администратор', head_of_department: 'Заведующий кафедрой', head_of_school: 'Руководитель школы'};
type Tab = 'sent' | 'received';
type Screen = { kind: 'profile' } | { kind: 'admin'; reportId?: string } | { kind: 'list' } | { kind: 'new' } | { kind: 'editor'; id: string };

function StatusPill({ status, deadline }: { status: Status; deadline?: string | null }) {
  const overdue = status === 'pending' && !!deadline && new Date(deadline).getTime() < Date.now();
  return <span className={'status status-' + (overdue ? 'overdue' : status)}><i />{overdue ? tr("Просрочен") : tr(statusLabels[status])}</span>;
}

function formatDate(value: string) {
  return new Date(value).toLocaleDateString(localeTag(), { day: 'numeric', month: 'short', year: 'numeric' });
}

function Dashboard({ teacher, teachers, observations, tab, setTab, onNew, onOpen }: {
  teacher: Teacher; teachers: Teacher[]; observations: Observation[]; tab: Tab;
  setTab: (tab: Tab) => void; onNew: () => void; onOpen: (id: string) => void;
}) {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<Status | 'all'>('all');
  const sent = observations.filter(item => item.observerId === teacher._id);
  const received = observations.filter(item => item.observedTeacherId === teacher._id && ['pending', 'confirmed'].includes(item.status));
  const mine = [...sent, ...received];
  const nameFor = (id: string) => teachers.find(item => item._id === id)?.fullName ?? tr("Преподаватель");
  const filtered = (tab === 'sent' ? sent : received).filter(item => {
    const partner = nameFor(tab === 'sent' ? item.observedTeacherId : item.observerId);
    const query = search.trim().toLowerCase();
    return (statusFilter === 'all' || item.status === statusFilter)
      && `${partner} ${item.lessonTopic ?? ''} ${item.discipline ?? ''} ${item.number}`.toLowerCase().includes(query);
  });

  return <div className="page dashboard-page">
    <div className="page-heading">
      <div><h1>{tr("Листы наблюдения")}</h1><p>{tr("Создавайте и просматривайте листы взаимопосещений занятий.")}</p></div>
      <button className="button primary" onClick={onNew}><Plus size={20} /> {tr("Создать лист")}</button>
    </div>
    <div className="summary-grid">
      <div className="summary-card"><div className="summary-icon teal"><ClipboardList size={23} /></div><div><span>{tr("Я посетил")}</span><strong>{sent.length}</strong></div></div>
      <div className="summary-card"><div className="summary-icon amber"><FilePenLine size={23} /></div><div><span>{tr("Черновики")}</span><strong>{sent.filter(item => item.status === 'draft').length}</strong></div></div>
      <div className="summary-card"><div className="summary-icon blue"><CheckCircle2 size={23} /></div><div><span>{tr("Подтверждено")}</span><strong>{mine.filter(item => item.status === 'confirmed').length}</strong></div></div>
    </div>
    <section className="panel records-panel">
      <div className="tabs">
        <button className={tab === 'sent' ? 'active' : ''} onClick={() => { setTab('sent'); setStatusFilter('all'); }}><Send size={17} /> {tr("Я посетил")} <span>{sent.length}</span></button>
        <button className={tab === 'received' ? 'active' : ''} onClick={() => { setTab('received'); setStatusFilter('all'); }}><Inbox size={17} /> {tr("Посетили меня")} <span>{received.length}</span></button>
      </div>
      <div className="table-toolbar">
        <div className="search-field"><Search size={18} /><input placeholder={tr("Поиск по списку")} aria-label={tr("Поиск по списку")} value={search} onChange={event => setSearch(event.target.value)} /></div>
        <div className="select-wrap"><select aria-label={tr("Фильтр по статусу")} value={statusFilter} onChange={event => setStatusFilter(event.target.value as Status | 'all')}><option value="all">{tr("Все статусы")}</option>{Object.entries(statusLabels).map(([code, label]) => <option key={code} value={code}>{tr(label)}</option>)}</select><ChevronDown size={16} /></div>
      </div>
      <div className="records-table-wrap">
        <table className="records-table"><thead><tr><th>{tr("Лист наблюдения")}</th><th>{tab === 'sent' ? tr("Посещённый преподаватель") : tr("Наблюдатель")}</th><th>{tr("Язык")}</th><th>{tr("Статус")}</th><th>{tr("Изменён")}</th><th><span className="sr-only">{tr("Открыть")}</span></th></tr></thead>
          <tbody>{filtered.map(item => <tr key={item._id} onClick={() => onOpen(item._id)}>
            <td><div className="record-title"><span className="document-icon"><FileText size={19} /></span><div><strong>{item.lessonTopic || tr("Новый лист наблюдения")}</strong><small title={item.number}>{item.number.length > 25 ? `OBS-${item.number.slice(-8).toUpperCase()}` : item.number}</small></div></div></td>
            <td>{nameFor(tab === 'sent' ? item.observedTeacherId : item.observerId)}</td><td><span className="language-tag">{item.language}</span></td><td><StatusPill status={item.status} deadline={item.deadline} /></td><td className="muted">{formatDate(item.updatedAt)}</td><td><button className="icon-button" aria-label={tr("Открыть {0}", [item.lessonTopic ?? item.number])} onClick={event => { event.stopPropagation(); onOpen(item._id); }}><ArrowRight size={17} /></button></td>
          </tr>)}</tbody>
        </table>
      </div>
      {filtered.length === 0 && <div className="empty-state"><ClipboardList size={35} /><h3>{tr("Листы не найдены")}</h3><p>{search || statusFilter !== 'all' ? tr("Попробуйте изменить параметры поиска.") : tr("Здесь появятся листы взаимопосещений.")}</p>{tab === 'sent' && !search && statusFilter === 'all' && <button className="button primary" onClick={onNew}><Plus size={17} /> {tr("Создать лист")}</button>}</div>}
      <div className="table-footer">{tr("Показано")} {filtered.length} {filtered.length === 1 ? tr("запись") : tr("записей")}</div>
    </section>
  </div>;
}

function NewObservation({ teacher, teachers, departments, periods, templates, onCancel, onCreated }: {
  teacher: Teacher; teachers: Teacher[]; departments: Department[]; periods: Period[]; templates: Template[];
  onCancel: () => void; onCreated: (observation: Observation) => void;
}) {
  const colleagues = teachers.filter(item => item._id !== teacher._id);
  const [selected, setSelected] = useState(colleagues[0]?._id ?? '');
  const [periodId, setPeriodId] = useState(periods[0]?._id ?? '');
  const [language, setLanguage] = useState<Language>('RU');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const selectedTeacher = colleagues.find(item => item._id === selected);
  const selectedDepartment = departments.find(item => item._id === selectedTeacher?.departmentId);
  const template = templates.find(item => item.status === 'published' || !item.status);

  const create = async () => {
    if (!selected || !periodId || !template) return;
    setBusy(true);
    setError('');
    try {
      const observation = await api<Observation>('/api/observations', 'POST', {
        observerId: teacher._id, observedTeacherId: selected, academicPeriodId: periodId, templateId: template._id, language,
      });
      onCreated(observation);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось создать лист."));
    } finally {
      setBusy(false);
    }
  };

  return <div className="page new-page">
    <div className="page-heading"><div><h1>{tr("Новый лист наблюдения")}</h1><p>{tr("Выберите коллегу и язык формы, чтобы начать заполнение.")}</p></div></div>
    <form className="panel new-panel" onSubmit={event => { event.preventDefault(); void create(); }}>
      <h2>{tr("Основные параметры")}</h2>
      <label className="form-field"><span>{tr("Преподаватель-наблюдатель")}</span><input className="input" disabled value={teacher.fullName} /></label>
      <label className="form-field"><span>{tr("Посещённый преподаватель")} <span className="required">*</span></span><select className="input" value={selected} onChange={event => setSelected(event.target.value)} required><option value="" disabled>{tr("Выберите преподавателя")}</option>{colleagues.map(item => <option value={item._id} key={item._id}>{item.fullName}</option>)}</select></label>
      {selectedTeacher && <div className="teacher-preview"><div className="avatar">{selectedTeacher.fullName.split(' ').slice(0, 2).map(word => word[0]).join('')}</div><div><strong>{selectedTeacher.fullName}</strong><span>{selectedDepartment?.name[getLanguage()] ?? selectedTeacher.position}</span></div></div>}
      <label className="form-field"><span>{tr("Учебный период")} <span className="required">*</span></span><select className="input" value={periodId} onChange={event => setPeriodId(event.target.value)} required><option value="" disabled>{tr("Выберите учебный период")}</option>{periods.map(period => <option key={period._id} value={period._id}>{period.academicYear} · {periodLabel(period)}</option>)}</select></label>
      <fieldset className="form-field"><legend>{tr("Язык листа")} <span className="required">*</span></legend><div className="choice-grid three-choices">{(Object.keys(languageLabels) as Language[]).map(code => <label className={`choice ${language === code ? 'chosen' : ''}`} key={code}><input type="radio" name="language" checked={language === code} onChange={() => setLanguage(code)} /><span>{languageLabels[code]}</span></label>)}</div></fieldset>
      {!colleagues.length && <div className="notice">{tr("Для нового листа нужен ещё один преподаватель с заполненным профилем.")}</div>}
      {!periods.length && <div className="notice">{tr("Учебный период ещё не настроен администратором.")}</div>}
      {error && <div className="notice error" role="alert">{tr(error)}</div>}
      <div className="form-footer"><button type="button" className="button secondary" onClick={onCancel}>{tr("Отмена")}</button><button className="button primary" disabled={busy || !selected || !periodId || !template} type="submit">{busy ? <LoaderCircle className="spin" size={18} /> : <Plus size={18} />} {tr("Создать черновик")}</button></div>
    </form>
  </div>;
}

type ProfileDepartment = Department & { type: 'school' | 'department' };

function ProfileSetup({ user, onCompleted }: { user: AuthUser; onCompleted: () => void }) {
  const [units, setUnits] = useState<ProfileDepartment[]>([]);
  const [schoolId, setSchoolId] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [position, setPosition] = useState('');
  const [iin, setIin] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    api<ProfileDepartment[]>('/api/profile/departments').then(setUnits).catch(() => setError(tr("Не удалось загрузить подразделения.")));
  }, []);
  const schools = units.filter(unit => unit.type === 'school');
  const departments = units.filter(unit => unit.type === 'department' && unit.parentId === schoolId);
  const save = async () => {
    setBusy(true);
    setError('');
    try {
      await api<AuthUser>('/api/profile', 'PUT', { departmentId: departmentId || schoolId, position, iin });
      setIin('');
      onCompleted();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : tr("Не удалось сохранить профиль.");
      const translations: Record<string, string> = {
        'IIN must contain exactly 12 digits': tr("Введите 12 цифр ИИН."),
        'Position is required': tr("Укажите должность."),
        'Select an available department': tr("Выберите доступное подразделение."),
        'Profile is already complete': tr("Профиль уже заполнен. Обновите страницу.")
      };
      setError(translations[message] ?? message);
    } finally {
      setBusy(false);
    }
  };
  return <div className="auth-page profile-page">
    <section className="panel auth-panel profile-panel">
      <div className="auth-language-row"><LocalePicker/></div>
      <div className="brand-mark"><GraduationCap size={30} /></div>
      <h1>{tr("Заполните профиль")}</h1>
      <p>{tr("Корпоративный вход выполнен. Заполните данные для создания листов наблюдения.")}</p>
      <form onSubmit={event => { event.preventDefault(); void save(); }}>
        <label className="form-field"><span>{tr("ФИО из Microsoft")}</span><input className="input" value={user.fullName} readOnly /></label>
        <label className="form-field"><span>{tr("Университетская почта")}</span><input className="input" value={user.email} readOnly /></label>
        <label className="form-field"><span>{tr("Школа")} <span className="required">*</span></span>
          <select className="input" value={schoolId} onChange={event => { setSchoolId(event.target.value); setDepartmentId(''); }} required>
            <option value="">{tr("Выберите школу")}</option>
            {schools.map(unit => <option key={unit._id} value={unit._id}>{unit.name[getLanguage()]}</option>)}
          </select>
        </label>
        {departments.length > 0 && <label className="form-field"><span>{tr("Кафедра")}</span>
          <select className="input" value={departmentId} onChange={event => setDepartmentId(event.target.value)}>
            <option value="">{tr("Только школа")}</option>
            {departments.map(unit => <option key={unit._id} value={unit._id}>{unit.name[getLanguage()]}</option>)}
          </select>
        </label>}
        <label className="form-field"><span>{tr("Должность")} <span className="required">*</span></span><input className="input" value={position} onChange={event => setPosition(event.target.value)} placeholder={tr("Укажите должность")} required maxLength={120}/></label>
        <label className="form-field"><span>{tr("ИИН")} <span className="required">*</span></span><input className="input" type="password" value={iin} onChange={event => setIin(event.target.value.replace(/[^0-9]/g, '').slice(0, 12))} inputMode="numeric" autoComplete="off" required minLength={12} maxLength={12} placeholder={tr("12 цифр")}/><small>{tr("Используется для сверки с сертификатом ЭЦП и хранится в зашифрованном виде.")}</small></label>
        {error && <div role="alert" className="notice error">{tr(error)}</div>}
        <div className="form-footer"><a href="/auth/logout" className="button secondary">{tr("Выйти")}</a><button className="button primary" disabled={busy || !schoolId || !position.trim() || iin.length !== 12} type="submit">{busy ? <LoaderCircle size={18} className="spin" /> : <ArrowRight size={18} />} {tr("Сохранить профиль")}</button></div>
      </form>
    </section>
  </div>;
}

function ProfileSummary({ user, departments }: { user: AuthUser; departments: Department[] }) {
  const [masked, setMasked] = useState(tr("Загрузка…"));
  useEffect(() => {
    api<AuthUser & { iinMasked: string | null }>('/api/profile').then(data => setMasked(data.iinMasked ?? tr("Не указан"))).catch(() => setMasked(tr("Не удалось загрузить")));
  }, []);
  const unit = departments.find(entry => entry._id === user.departmentId);
  return <div className="page new-page"><div className="page-heading"><div><h1>{tr("Мой профиль")}</h1><p>{tr("Данные корпоративной учётной записи")}</p></div></div>
    <section className="panel new-panel">
      <label className="form-field"><span>{tr("ФИО")}</span><input className="input" readOnly value={user.fullName}/></label>
      <label className="form-field"><span>{tr("Почта")}</span><input className="input" readOnly value={user.email}/></label>
      <label className="form-field"><span>{tr("Подразделение")}</span><input className="input" readOnly value={unit?.name[getLanguage()] ?? ''}/></label>
      <label className="form-field"><span>{tr("Должность")}</span><input className="input" readOnly value={user.position}/></label>
      <label className="form-field"><span>{tr("ИИН")}</span><input className="input" readOnly value={masked}/></label>
      <label className="form-field"><span>{tr("Роль")}</span><input className="input" readOnly value={user.roles.map(role => tr(roleNames[role] ?? role)).join(', ')}/></label>
    </section></div>;
}

function App() {
  const { language: uiLanguage, setLanguage: setUiLanguage } = useLocale();
  const [teachers, setTeachers] = useState<Teacher[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [observations, setObservations] = useState<Observation[]>([]);
  const [auth, setAuth] = useState<AuthState | null>(null);
  const activeTeacherId = auth?.user?._id ?? '';
  const isTeacher = auth?.user?.roles.includes('teacher') ?? false;
  const isAdmin = Boolean(auth?.user?.roles.some(role => ['admin', 'head_of_school', 'head_of_department'].includes(role)));
  const [screen, setScreen] = useState<Screen>({ kind: 'list' });
  const [tab, setTab] = useState<Tab>('sent');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const saveGuard = useRef<(() => Promise<boolean>) | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const identity = await api<AuthState>('/api/auth/me');
      setAuth(identity);
      if (!identity.user || (!identity.local && !identity.user.profileComplete)) return;
      const teacherRole = identity.user.roles.includes('teacher');
      setScreen({ kind: teacherRole ? 'list' : 'admin' });
      const [teacherData, departmentData, periodData, templateData, observationData] = await Promise.all([
        api<Teacher[]>('/api/teachers'), api<Department[]>('/api/departments'),
        api<Period[]>('/api/academic-periods'), api<Template[]>('/api/templates'), teacherRole ? api<Observation[]>('/api/observations') : Promise.resolve([]),
      ]);
      setTeachers(teacherData);
      setDepartments(departmentData);
      setPeriods(periodData);
      setTemplates(templateData);
      setObservations(observationData);

    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось подключиться к серверу."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const user=auth?.user;
    if (!user) return;
    if (user.uiLanguage && !hasStoredLanguage()) { setUiLanguage(user.uiLanguage); return; }
    if (user.uiLanguage !== uiLanguage) {
      void api<{language:Language}>('/api/auth/language','PUT',{language:uiLanguage}).then(() => {
        setAuth(current => current?.user ? {...current,user:{...current.user,uiLanguage}} : current);
      }).catch(() => {});
    }
  }, [activeTeacherId,auth?.user?.uiLanguage,uiLanguage]);

  const onSaved = useCallback((observation: Observation) => {
    setObservations(items => [observation, ...items.filter(item => item._id !== observation._id)]);
  }, []);
  const registerSave = useCallback((save: (() => Promise<boolean>) | null) => { saveGuard.current = save; }, []);
  const navigate = async (next: Screen) => {
    if (saveGuard.current && !await saveGuard.current()) return;
    setScreen(next);
  };
  const openNotification = async (id: string) => {
    if (saveGuard.current && !await saveGuard.current()) throw new Error(tr("Сначала сохраните текущий лист."));
    const observation = await api<Observation>('/api/observations/' + id);
    onSaved(observation);
    setScreen({ kind: 'editor', id });
  };
  const updateAdminContext = useCallback((context: {teachers: Teacher[]; departments: Department[]; periods: Period[]}) => {
    setTeachers(context.teachers);
    setDepartments(context.departments);
    setPeriods(context.periods);
    void api<Template[]>('/api/templates').then(setTemplates).catch(() => {});
    void api<AuthState>('/api/auth/me').then(setAuth).catch(() => {});
  }, []);
  const activeTeacher = auth?.user ?? undefined;
  const activeObservation = screen.kind === 'editor' ? observations.find(item => item._id === screen.id) : undefined;
  const activeTemplate = activeObservation ? templates.find(item => item._id === activeObservation.templateId) : undefined;

  if (!loading && !error && !auth?.user) return <div className="auth-page">
    <section className="panel auth-panel">
      <div className="auth-language-row"><LocalePicker/></div>
      <div className="brand-mark"><GraduationCap size={30} /></div>
      <h1>{tr("Вход в систему")}</h1><p>{tr("Система учёта взаимопосещений преподавателей")}</p>
      <a className="button primary auth-button" href="/auth/login">{tr("Войти через OpenID Connect")} <ArrowRight size={18}/></a>
      {auth?.local && <div className="auth-accounts"><strong>{tr("Учебные аккаунты")}</strong><p>{tr("На странице учебного провайдера введите идентификатор (Login) и любой непустой учебный пароль, например demo. Затем нажмите Continue.")}</p>
        {Object.entries({'demo-observer':tr("Преподаватель-наблюдатель"),'demo-teacher':tr("Посещённый преподаватель"),'demo-admin':tr("Администратор"),'demo-head-department':tr("Заведующий кафедрой"),'demo-head-school':tr("Руководитель школы")}).map(([id,label]) => <div key={id}><code>{id}</code><span>{tr(label)}</span></div>)}
      </div>}
    </section>
  </div>;
  if (!loading && !error && auth?.user && !auth.local && !auth.user.profileComplete) {
    return <ProfileSetup user={auth.user} onCompleted={() => void load()} />;
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><GraduationCap size={27} strokeWidth={1.8} /></div><div><strong>{tr("Взаимопосещения")}</strong><span>{tr("Учёт учебных занятий")}</span></div></div>
      <nav className="navigation" aria-label={tr("Основное меню")}>
        {isTeacher && <button aria-label={tr("Листы наблюдения")} title={tr("Листы наблюдения")} className={screen.kind === 'list' || screen.kind === 'editor' ? 'active' : ''} onClick={() => void navigate({ kind: 'list' })}><LayoutList size={20} /><span>{tr("Листы наблюдения")}</span></button>}
        {isTeacher && <button aria-label={tr("Новый лист")} title={tr("Новый лист")} className={screen.kind === 'new' ? 'active' : ''} onClick={() => void navigate({ kind: 'new' })}><Plus size={20} /><span>{tr("Новый лист")}</span></button>}
        {auth?.user && !auth.local && <button aria-label={tr("Мой профиль")} className={screen.kind === 'profile' ? 'active' : ''} onClick={() => void navigate({ kind: 'profile' })}><GraduationCap size={20}/><span>{tr("Мой профиль")}</span></button>}
        {isAdmin && <button aria-label={tr("Администрирование")} title={tr("Администрирование")} className={screen.kind === 'admin' ? 'active' : ''} onClick={() => void navigate({ kind: 'admin' })}><ClipboardList size={20} /><span>{tr("Администрирование")}</span></button>}
      </nav>
      <div className="sidebar-bottom"><BookOpenCheck size={22} /><div><strong>{auth?.local ? tr("Учебный режим") : 'Microsoft Entra ID'}</strong><span>MongoDB · FastAPI</span></div></div>
    </aside>
    <div className="main-area">
      <header className="topbar">
        <div className="topbar-title"><span className="connection-dot" /> {tr("Система учёта взаимопосещений")}</div>
        {activeTeacher && <div className="profile"><LocalePicker/><Notifications userId={activeTeacher._id} onOpen={openNotification} onOpenReport={id => navigate({kind:'admin',reportId:id})} /><div className="avatar">{activeTeacher.fullName.split(' ').slice(0, 2).map(word => word[0]).join('')}</div><div className="profile-text"><strong>{activeTeacher.fullName}</strong><span>{activeTeacher.roles.map(role => tr(roleNames[role] ?? role)).join(', ')}</span></div><button className="button secondary" onClick={async () => { if (!saveGuard.current || await saveGuard.current()) window.location.href = '/auth/logout'; }}>{tr("Выйти")}</button></div>}
      </header>
      <main>
        {loading ? <div className="loading-state"><LoaderCircle size={30} className="spin" /><p>{tr("Загрузка данных…")}</p></div> : error ? <div className="loading-state"><div className="notice error">{tr(error)}</div><button className="button primary" onClick={() => void load()}>{tr("Повторить")}</button></div> : !activeTeacher ? <div className="loading-state"><p>{tr("Войдите в систему.")}</p></div> : screen.kind === 'profile' ? <ProfileSummary user={activeTeacher} departments={departments} /> : screen.kind === 'admin' ? <Admin userId={activeTeacherId} canManage={activeTeacher.roles.includes('admin')} demoMode={auth?.local ?? false} onContextChanged={updateAdminContext} reportId={screen.reportId} /> : screen.kind === 'new' ? <NewObservation teacher={activeTeacher} teachers={teachers} departments={departments} periods={periods} templates={templates} onCancel={() => void navigate({ kind: 'list' })} onCreated={item => { onSaved(item); setScreen({ kind: 'editor', id: item._id }); }} /> : screen.kind === 'editor' && activeObservation && activeTemplate ? <ObservationEditor key={activeObservation._id} observation={activeObservation} template={activeTemplate} teachers={teachers} activeTeacherId={activeTeacherId} onBack={() => void navigate({ kind: 'list' })} onSaved={onSaved} onDeleted={id => { setObservations(previous => previous.filter(item => item._id !== id)); setScreen({kind:'list'}); }} registerSave={registerSave} demoMode={auth?.local ?? false} /> : <Dashboard teacher={activeTeacher} teachers={teachers} observations={observations} tab={tab} setTab={setTab} onNew={() => void navigate({ kind: 'new' })} onOpen={id => void navigate({ kind: 'editor', id })} />}
      </main>
    </div>
  </div>;
}

createRoot(document.getElementById('root')!).render(<LocaleProvider><App /></LocaleProvider>);
