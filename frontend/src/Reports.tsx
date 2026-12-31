import { tr, getLanguage, localeTag } from './i18n';
import { useEffect, useState } from 'react';
import { CheckCircle2, ChevronLeft, ChevronRight, Download, FileSpreadsheet, FileText, LoaderCircle, Plus, RefreshCw } from 'lucide-react';
import { api } from './api';
import { periodLabel } from './types';
import type { Department, Language, Period } from './types';

interface Report {
  _id: string;
  authorName: string;
  createdAt: string;
  readyAt?: string;
  status: 'queued' | 'processing' | 'ready' | 'failed';
  error?: string;
  confirmedCount?: number;
  overdueCount?: number;
  parameters: {
    academicYear: string;
    periodType: 'semester' | 'trimester';
    periodNumber: number;
    departmentName?: string | null;
    language: Language;
  };
}

const statuses: Record<Report['status'], string> = {queued:'В очереди',processing:'Формируется',ready:'Готов',failed:'Ошибка'};
const statusClasses: Record<Report['status'], string> = {queued:'status-draft',processing:'status-pending',ready:'status-confirmed',failed:'status-returned'};

export function Reports({ periods, departments, highlightId }: { periods: Period[]; departments: Department[]; highlightId?: string }) {
  const [periodId, setPeriodId] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [language, setLanguage] = useState<Language>('RU');
  const [items, setItems] = useState<Report[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const pageSize = 30;

  useEffect(() => {
    setPeriodId(current => periods.some(period => period._id === current) ? current : periods[0]?._id ?? '');
  }, [periods]);

  const load = async (pageOffset = offset) => {
    try {
      const result = await api<{items:Report[];total:number}>('/api/admin/reports?limit=' + pageSize + '&offset=' + pageOffset);
      setItems(result.items);
      setTotal(result.total);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось загрузить отчёты."));
    }
  };
  useEffect(() => {
    void load(offset);
    const timer = window.setInterval(() => void load(offset), 3000);
    return () => window.clearInterval(timer);
  }, [offset]);
  useEffect(() => { if (highlightId) { setOffset(0); void load(0); } }, [highlightId]);

  const create = async () => {
    setError(''); setMessage(''); setBusy(true);
    try {
      await api<Report>('/api/admin/reports', 'POST', {academicPeriodId:periodId, departmentId:departmentId || null, language});
      setMessage(tr("Отчёт поставлен в очередь. Здесь появятся файлы после формирования."));
      setOffset(0);
      await load(0);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось создать отчёт."));
    } finally { setBusy(false); }
  };

  return <div className="report-sections">
    <section className="panel admin-report-form">
      <div className="admin-report-heading"><div className="summary-icon teal"><FileSpreadsheet size={23}/></div><div><h2>{tr("Сформировать общий отчёт")}</h2><p className="muted">{tr("Сводка, выполнение нормы и оценки по подтверждённым листам.")}</p></div></div>
      <form onSubmit={event => { event.preventDefault(); void create(); }}>
        <div className="admin-report-grid">
          <label className="form-field"><span>{tr("Учебный период")}</span><select className="input" required value={periodId} onChange={event => setPeriodId(event.target.value)}><option value="" disabled>{tr("Выберите период")}</option>{periods.map(period => <option key={period._id} value={period._id}>{period.academicYear} · {periodLabel(period)}</option>)}</select></label>
          <label className="form-field"><span>{tr("Подразделение")}</span><select className="input" value={departmentId} onChange={event => setDepartmentId(event.target.value)}><option value="">{tr("Весь университет")}</option>{departments.map(unit => <option key={unit._id} value={unit._id}>{unit.name[getLanguage()]}</option>)}</select></label>
          <label className="form-field"><span>{tr("Язык отчёта")}</span><select className="input" value={language} onChange={event => setLanguage(event.target.value as Language)}><option value="RU">Русский</option><option value="KZ">Қазақша</option><option value="EN">English</option></select></label>
        </div>
        {!periods.length && <div className="notice warning">{tr("Сначала добавьте учебный период в справочник.")}</div>}
        <div className="report-form-actions"><span className="muted"><FileText size={15}/> PDF <FileSpreadsheet size={15}/> XLSX</span><button type="submit" className="button primary" disabled={busy || !periodId}>{busy ? <LoaderCircle className="spin" size={18}/> : <Plus size={18}/>} {tr("Сформировать отчёт")}</button></div>
      </form>
    </section>
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    {message && <div className="notice success" role="status"><CheckCircle2 size={16}/> {message}</div>}
    <section className="panel records-panel">
      <div className="table-toolbar"><div><h3>{tr("История отчётов")}</h3><span className="muted">{total} {tr("сформировано / поставлено в очередь")}</span></div><button className="button secondary" onClick={() => void load()}><RefreshCw size={16}/> {tr("Обновить")}</button></div>
      <div className="records-table-wrap"><table className="records-table management-table report-table"><thead><tr><th>{tr("Параметры")}</th><th>{tr("Автор и дата")}</th><th>{tr("Статус")}</th><th>{tr("Посещений")}</th><th>{tr("Файлы")}</th></tr></thead>
        <tbody>{items.map(item => <tr key={item._id} className={item._id === highlightId ? 'report-highlight' : ''}>
          <td><strong>{item.parameters.academicYear} · {item.parameters.periodNumber} {item.parameters.periodType === 'trimester' ? tr("триместр") : tr("семестр")}</strong><small>{item.parameters.departmentName || tr("Весь университет")} · {item.parameters.language}</small></td>
          <td>{item.authorName}<small>{new Date(item.createdAt).toLocaleString(localeTag())}</small></td>
          <td><span className={'status ' + statusClasses[item.status]}><i/>{tr(statuses[item.status])}</span>{item.error && <small>{tr(item.error)}</small>}</td>
          <td>{item.confirmedCount ?? '—'}</td>
          <td>{item.status === 'ready' ? <div className="report-downloads"><a className="button secondary" href={'/api/admin/reports/' + item._id + '/files/pdf'}><Download size={15}/> PDF</a><a className="button secondary" href={'/api/admin/reports/' + item._id + '/files/xlsx'}><Download size={15}/> XLSX</a></div> : (item.status === 'processing' || item.status === 'queued') ? <LoaderCircle size={17} className="spin"/> : '—'}</td>
        </tr>)}</tbody></table>
        {!items.length && <div className="empty-state"><FileSpreadsheet size={32}/><h3>{tr("Отчётов пока нет")}</h3><p>{tr("Выберите период и сформируйте первый отчёт.")}</p></div>}
      </div>
      {total > pageSize && <div className="table-footer report-pagination"><button className="icon-button" disabled={offset === 0} onClick={() => setOffset(previous => Math.max(0, previous-pageSize))} aria-label={tr("Предыдущая страница")}><ChevronLeft size={18}/></button><span>{offset+1}–{Math.min(offset+pageSize,total)} {tr("из")} {total}</span><button className="icon-button" disabled={offset+pageSize >= total} onClick={() => setOffset(previous => previous+pageSize)} aria-label={tr("Следующая страница")}><ChevronRight size={18}/></button></div>}
    </section>
  </div>;
}
