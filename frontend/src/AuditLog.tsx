import { tr, localeTag } from './i18n';
import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Filter, History, RefreshCw, Search } from 'lucide-react';
import { api } from './api';

const actions: Record<string,string> = {
  create_directory:'Создание записи справочника', update_directory:'Изменение записи справочника', update_settings:'Изменение настроек', publish_template:'Публикация шаблона',
  login:'Вход в систему', logout:'Выход из системы', complete_profile:'Заполнение профиля', update_language:'Изменение языка интерфейса',
  create_observation:'Создание листа', update_observation:'Редактирование листа', sign_observation:'Подписание ЭЦП',
  submit:'Отправка на согласование', confirm:'Подтверждение листа', return:'Возврат на исправление', recall:'Отзыв листа',
  export_observation:'Выгрузка листа', export_observations_zip:'Пакетная выгрузка ZIP', export_registry:'Экспорт реестра XLSX', export_analytics:'Экспорт аналитики',
  manual_admin_assignment:'Назначение администратора', update_user:'Изменение ролей / пользователя',
  create_period:'Создание учебного периода', update_period:'Изменение учебного периода',
  create_report:'Запрос отчёта', generate_report:'Формирование отчёта', download_report:'Выгрузка отчёта',
  prepare_signing_test:'Подготовка теста ЭЦП', verify_signing_test:'Проверка тестовой ЭЦП', verify_cms_test:'Проверка тестового CMS',
};

const objectTypes: Record<string,string> = {
  department:'Подразделение', discipline:'Дисциплина', group:'Группа', settings:'Настройки', template:'Шаблон',
  user:'Пользователь', observation:'Лист наблюдения', academic_period:'Учебный период', report:'Отчёт',
  observation_export:'Выгрузка листов', signing_test:'Тест ЭЦП',
};

const detailLabels: Record<string,string> = {
  number:'Номер листа', language:'Язык', role:'Роль', fromStatus:'Начальный статус', toStatus:'Новый статус', format:'Формат',
  fields:'Изменённые поля', previousRoles:'Предыдущие роли', roles:'Роли', isActive:'Активность', departmentId:'Подразделение',
  academicYear:'Учебный год', periodType:'Тип периода', periodNumber:'Номер периода', visitsRequired:'Норма посещений',
  startDate:'Начало', endDate:'Окончание', count:'Количество', confirmedCount:'Подтверждено', sha256:'SHA-256',
  provider:'Провайдер', verificationStatus:'Результат проверки', source:'Источник',
};

interface AuditEntry {
  _id:string;
  actorId?:string;
  actorName:string;
  at:string;
  ip?:string|null;
  objectType:string;
  objectId:string;
  action:string;
  details?:Record<string,unknown>;
}
interface FilterData {
  actors: {_id:string;fullName:string;email:string}[];
  actions:string[];
  objectTypes:string[];
}

export function AuditLog() {
  const [items,setItems] = useState<AuditEntry[]>([]);
  const [total,setTotal] = useState(0);
  const [filters,setFilters] = useState<Record<string,string>>({});
  const [options,setOptions] = useState<FilterData>({actors:[],actions:[],objectTypes:[]});
  const [offset,setOffset] = useState(0);
  const [refresh,setRefresh] = useState(0);
  const [loading,setLoading] = useState(true);
  const [error,setError] = useState('');
  const limit = 50;
  const query = new URLSearchParams({...Object.fromEntries(Object.entries(filters).filter(([,value])=>value)),limit:String(limit),offset:String(offset)}).toString();

  useEffect(() => {
    let active = true;
    api<FilterData>('/api/admin/audit/filters').then(data => { if(active) setOptions(data); }).catch(() => {});
    return () => { active=false; };
  }, [refresh]);
  useEffect(() => {
    let active = true;
    setLoading(true);setError('');
    const timer = window.setTimeout(async () => {
      try {
        const result = await api<{items:AuditEntry[];total:number}>('/api/admin/audit?' + query);
        if(active){setItems(result.items);setTotal(result.total);}
      } catch(cause) {
        if(active) setError(cause instanceof Error ? cause.message : tr("Не удалось загрузить журнал."));
      } finally {if(active) setLoading(false);}
    }, 200);
    return () => { active=false; window.clearTimeout(timer); };
  }, [query,refresh]);
  const change = (key:string,value:string) => {
    setFilters(previous=>({...previous,[key]:value}));
    setOffset(0);
  };
  const actionOptions = [...new Set([...options.actions,...Object.keys(actions)])].sort((a,b)=>(tr(actions[a] ?? a)).localeCompare(tr(actions[b] ?? b),'ru'));
  const select = (name:string,label:string,choices:{value:string;label:string}[]) => <label className="form-field"><span>{tr(label)}</span><select className="input" value={filters[name] ?? ''} onChange={event=>change(name,event.target.value)}><option value="">{tr("Все")}</option>{choices.map(choice=><option key={choice.value} value={choice.value}>{tr(choice.label)}</option>)}</select></label>;
  return <div className="audit-page">
    <section className="panel admin-filters audit-filters">
      <div className="admin-filter-header"><h3><Filter size={17}/> {tr("Фильтры журнала")}</h3><button className="text-button" onClick={()=>{setFilters({});setOffset(0);}}>{tr("Сбросить")}</button></div>
      <div className="search-field audit-search"><Search size={17}/><input aria-label={tr("Поиск в журнале")} placeholder={tr("ФИО, номер листа, IP или идентификатор")} value={filters.search ?? ''} onChange={event=>change('search',event.target.value)}/></div>
      <div className="admin-filter-grid">
        {select('actorId',tr("Пользователь"),options.actors.map(actor=>({value:actor._id,label:actor.fullName + ' · ' + actor.email})))}
        {select('action',tr("Действие"),actionOptions.map(action=>({value:action,label:tr(actions[action] ?? action)})))}
        {select('objectType',tr("Объект"),options.objectTypes.map(type=>({value:type,label:tr(objectTypes[type] ?? type)})))}
        <label className="form-field"><span>{tr("Дата с (UTC)")}</span><input type="date" className="input" value={filters.fromDate ?? ''} onChange={event=>change('fromDate',event.target.value)}/></label>
        <label className="form-field"><span>{tr("Дата по (UTC)")}</span><input type="date" className="input" value={filters.toDate ?? ''} onChange={event=>change('toDate',event.target.value)}/></label>
      </div>
    </section>
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    <section className="panel records-panel">
      <div className="table-toolbar"><div className="audit-title"><History size={22}/><div><h3>{tr("Журнал действий")}</h3><span className="muted">{total} {tr("записей")}</span></div></div><button className="button secondary" onClick={()=>setRefresh(value=>value+1)}><RefreshCw size={16}/> {tr("Обновить")}</button></div>
      <div className="records-table-wrap"><table className="records-table admin-table audit-table"><thead><tr><th>{tr("Время (UTC)")}</th><th>{tr("Пользователь")}</th><th>{tr("Действие")}</th><th>{tr("Объект")}</th><th>{tr("IP-адрес")}</th><th>{tr("Детали")}</th></tr></thead><tbody>
        {items.map(entry=><tr key={entry._id}><td>{new Date(entry.at).toLocaleString(localeTag(),{timeZone:'UTC',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'})}</td><td><strong>{entry.actorName || '—'}</strong></td><td><span className="audit-action">{tr(actions[entry.action] ?? entry.action)}</span></td><td><strong>{tr(objectTypes[entry.objectType] ?? entry.objectType)}</strong><small>{typeof entry.details?.number === 'string' ? entry.details.number : entry.objectId}</small></td><td className="audit-ip">{entry.ip || '—'}</td><td>{entry.details && Object.keys(entry.details).length > 0 ? <details className="audit-details"><summary>{tr("Подробнее")}</summary><dl>{Object.entries(entry.details).map(([key,value])=><div key={key}><dt>{tr(detailLabels[key] ?? key)}</dt><dd>{value === null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd></div>)}</dl></details>:'—'}</td></tr>)}
      </tbody></table>
        {loading && <div className="empty-state">{tr("Загрузка журнала…")}</div>}
        {!loading && !items.length && <div className="empty-state"><History size={30}/><h3>{tr("Записей не найдено")}</h3><p>{tr("Измените параметры фильтра.")}</p></div>}
      </div>
      {total>0 && <div className="table-footer report-pagination"><button className="icon-button" aria-label={tr("Предыдущая страница")} disabled={offset===0 || loading} onClick={()=>setOffset(value=>Math.max(0,value-limit))}><ChevronLeft size={18}/></button><span>{offset+1}–{Math.min(offset+limit,total)} {tr("из")} {total}</span><button className="icon-button" aria-label={tr("Следующая страница")} disabled={offset+limit>=total || loading} onClick={()=>setOffset(value=>value+limit)}><ChevronRight size={18}/></button></div>}
    </section>
  </div>;
}
