import { tr, localeTag } from './i18n';
import { useEffect, useState } from 'react';
import { CheckSquare, Download, FileArchive, FileText, LoaderCircle, X } from 'lucide-react';
import { api } from './api';
import { statusLabels, languageLabels } from './types';
import type { Language, Status } from './types';

export interface RegistryRow {
  _id: string;
  number: string;
  lessonTopic?: string;
  observer: string;
  teacher: string;
  department?: string;
  status: Status;
  language: Language;
  observationDate?: string;
  conclusion?: string;
  exportable: boolean;
}

interface DocumentCardData {
  _id: string;
  number: string;
  status: Status;
  language: Language;
  viewLanguage: Language;
  title: string;
  templateVersion: number;
  observer: string;
  teacher: string;
  sections: {code: string; title: string; fields: {code: string; label: string; value: string}[]}[];
  signatures: {role: 'observer' | 'teacher'; fullName: string; iinMasked: string; certificateSerial: string; timestamp: string; ocspVerified: boolean; verifiedAt?: string}[];
  history: {action: string; fromStatus?: Status; toStatus: Status; at: string; actorName: string; comment?: string}[];
  exportable: boolean;
  isDemo: boolean;
}

async function downloadFile(url: string, fallback: string, body?: unknown) {
  const response = await fetch(url, body === undefined ? undefined : {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body),
  });
  if (!response.ok) {
    let message = tr("Не удалось выгрузить документ.");
    try { const result = await response.json(); if (typeof result.detail === 'string') message = result.detail; } catch {}
    throw new Error(message);
  }
  const content = await response.blob();
  const fileName = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ?? fallback;
  const href = URL.createObjectURL(content);
  const link = document.createElement('a');
  link.href = href; link.download = fileName; link.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 3000);
}

function LanguageSelect({ value, onChange, label }: {value:Language;onChange:(language:Language)=>void;label:string}) {
  return <label className="export-language"><span>{tr(label)}</span><select className="input" value={value} onChange={event => onChange(event.target.value as Language)}>
    {Object.entries(languageLabels).map(([code,name]) => <option key={code} value={code}>{name} ({code})</option>)}
  </select></label>;
}

function ObservationCard({ row, initialLanguage, onClose }: { row:RegistryRow;initialLanguage:Language;onClose:()=>void }) {
  const [language, setLanguage] = useState(initialLanguage);
  const [card, setCard] = useState<DocumentCardData | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setCard(null); setError('');
    api<DocumentCardData>('/api/admin/observations/' + row._id + '/card?language=' + language)
      .then(result => { if (active) setCard(result); })
      .catch(cause => { if (active) setError(cause instanceof Error ? cause.message : tr("Не удалось открыть лист.")); });
    return () => { active = false; };
  }, [row._id, language]);
  const download = async (kind:'pdf'|'cms'|'visual'|'zip') => {
    setBusy(true);setError('');
    try { await downloadFile('/api/admin/observations/' + row._id + '/export?language=' + language + '&kind=' + kind, row.number + '.' + (kind === 'cms' || kind === 'zip' ? kind : 'pdf')); }
    catch (cause) { setError(cause instanceof Error ? cause.message : tr("Не удалось выгрузить лист.")); }
    finally { setBusy(false); }
  };
  return <div className="dialog-backdrop"><section className="panel dialog document-card" role="dialog" aria-modal="true" aria-labelledby="document-card-title">
    <div className="document-card-heading"><div><span className="muted">{row.number}</span><h2 id="document-card-title">{row.lessonTopic || tr("Лист наблюдения")}</h2></div><button className="icon-button" onClick={onClose} aria-label={tr("Закрыть карточку")}><X size={20}/></button></div>
    <div className="document-card-toolbar"><LanguageSelect value={language} onChange={setLanguage} label={tr("Язык просмотра и выгрузки")}/><span className={'status status-' + row.status}><i/>{tr(statusLabels[row.status])}</span></div>
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    {!card ? !error && <div className="loading-state"><LoaderCircle className="spin" size={24}/> {tr("Загрузка листа…")}</div> : <>
      <div className="document-card-meta"><div><span>{tr("Наблюдатель")}</span><strong>{card.observer}</strong></div><div><span>{tr("Посещённый преподаватель")}</span><strong>{card.teacher}</strong></div><div><span>{tr("Оригинал / версия")}</span><strong>{card.language} · {card.templateVersion}</strong></div></div>
      {card.exportable && <div className="document-card-actions">
        <button className="button primary" disabled={busy} onClick={() => void download('pdf')}><Download size={16}/> {language === card.language ? tr("PDF оригинал") : tr("PDF перевод")}</button>
        {!card.isDemo && <><button className="button secondary" disabled={busy} onClick={() => void download('cms')}><Download size={16}/> CMS</button>{language === card.language && <button className="button secondary" disabled={busy} onClick={() => void download('visual')}><FileText size={16}/> {tr("Со штампами")}</button>}</>}
        <button className="button secondary" disabled={busy} onClick={() => void download('zip')}><FileArchive size={16}/> ZIP</button>
      </div>}
      <h3 className="document-card-section-title">{card.title}</h3>
      {card.sections.map((section,index) => <details className="document-section" key={section.code} open={index === 0 || undefined}>
        <summary>{section.code}. {section.title}</summary><dl>{section.fields.map(field => <div key={field.code}><dt>{field.label}</dt><dd>{field.value}</dd></div>)}</dl>
      </details>)}
      <h3 className="document-card-section-title">{tr("Электронные подписи")}</h3>
      {card.signatures.length ? card.signatures.map(signature => <div className="signature-card" key={signature.role}>
        <strong>{signature.role === 'observer' ? tr("Наблюдатель") : tr("Посещённый преподаватель")} · {signature.fullName}</strong><dl><div><dt>{tr("ИИН")}</dt><dd>{signature.iinMasked}</dd></div><div><dt>{tr("Серийный номер")}</dt><dd>{signature.certificateSerial}</dd></div><div><dt>{tr("Время TSP")}</dt><dd>{new Date(signature.timestamp).toLocaleString(localeTag())}</dd></div><div><dt>OCSP</dt><dd>{signature.ocspVerified ? tr("Проверен") : tr("Нет результата")}</dd></div></dl>
      </div>) : <p className="muted">{card.isDemo ? tr("Учебный режим. Действительных ЭЦП нет.") : tr("Подписей пока нет.")}</p>}
      <h3 className="document-card-section-title">{tr("История статусов")}</h3>
      {card.history.length ? <ol className="document-history">{card.history.map((event,index) => <li key={event.at + index}><strong>{tr(statusLabels[event.toStatus])}</strong><span>{event.actorName} · {new Date(event.at).toLocaleString(localeTag())}</span>{event.comment && <p>{event.comment}</p>}</li>)}</ol> : <p className="muted">{tr("История отсутствует.")}</p>}
    </>}
  </section></div>;
}

export function AdminRegistry({rows, query, filters}: {rows:RegistryRow[];query:string;filters:Record<string,string>}) {
  const [language,setLanguage] = useState<Language>('RU');
  const [selected,setSelected] = useState<string[]>([]);
  const [card,setCard] = useState<RegistryRow|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const eligible = rows.filter(row => row.exportable);
  useEffect(() => {setSelected([]);}, [query]);
  useEffect(() => {setSelected(previous => previous.filter(id => rows.some(row => row._id === id && row.exportable)));}, [rows]);
  const allSelected = eligible.length > 0 && selected.length === eligible.length;
  const downloadZip = async (onlySelected:boolean) => {
    setBusy(true);setError('');
    try {
      await downloadFile('/api/admin/observations/export-zip', 'observations-' + language + '.zip', {language, filters,
        ids:onlySelected ? selected : null});
    } catch(cause) { setError(cause instanceof Error ? cause.message : tr("Не удалось выгрузить архив.")); }
    finally {setBusy(false);}
  };
  return <section className="panel records-panel">
    <div className="table-toolbar"><div><strong>{tr("Листы (")}{rows.length})</strong><small className="registry-eligible muted">{eligible.length} {tr("доступно для выгрузки")}</small></div><a className="button secondary admin-download" href={'/api/admin/registry.xlsx?' + query}><Download size={17}/> {tr("Реестр XLSX")}</a></div>
    <div className="registry-export-toolbar"><LanguageSelect value={language} onChange={setLanguage} label={tr("Язык выгрузки")}/>
      <button className="button secondary" disabled={busy || !eligible.length} onClick={() => void downloadZip(false)}>{busy ? <LoaderCircle className="spin" size={16}/> : <FileArchive size={16}/>} {tr("ZIP по фильтру")}</button>
      <button className="button primary" disabled={busy || !selected.length} onClick={() => void downloadZip(true)}><CheckSquare size={16}/> {tr("ZIP выбранных (")}{selected.length})</button>
    </div>
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    <div className="records-table-wrap"><table className="records-table admin-table registry-export-table"><thead><tr><th><input type="checkbox" aria-label={tr("Выбрать все подтверждённые листы")} checked={allSelected} disabled={!eligible.length} onChange={event => setSelected(event.target.checked ? eligible.map(row => row._id) : [])}/></th><th>{tr("Лист")}</th><th>{tr("Наблюдатель")}</th><th>{tr("Преподаватель")}</th><th>{tr("Язык")}</th><th>{tr("Статус")}</th><th></th></tr></thead><tbody>
      {rows.map(row => <tr key={row._id}><td><input type="checkbox" aria-label={tr("Выбрать ") + row.number} disabled={!row.exportable} checked={selected.includes(row._id)} onChange={event => setSelected(previous => event.target.checked ? [...previous,row._id] : previous.filter(id => id !== row._id))}/></td><td><strong>{row.lessonTopic || tr("Лист наблюдения")}</strong><br/><small>{row.number}</small></td><td>{row.observer}</td><td>{row.teacher}</td><td>{row.language}</td><td><span className={'status status-' + row.status}><i/>{tr(statusLabels[row.status])}</span></td><td><button className="button secondary" onClick={() => setCard(row)}><FileText size={16}/> {tr("Открыть")}</button></td></tr>)}
    </tbody></table>{!rows.length && <div className="empty-state"><FileText size={30}/><h3>{tr("Листы не найдены")}</h3><p>{tr("Измените фильтры или дождитесь новых листов.")}</p></div>}</div>
    {card && <ObservationCard key={card._id} row={card} initialLanguage={language} onClose={() => setCard(null)}/>}
  </section>;
}
