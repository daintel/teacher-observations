import { useEffect, useState } from 'react';
import { Edit3, Plus, Save, X } from 'lucide-react';
import { api } from './api';
import { getLanguage, tr } from './i18n';
import type { Language, Template, Translation } from './types';

const languages: Language[] = ['RU','KZ','EN'];
type Kind = 'department' | 'discipline' | 'group';
type Entry = { _id: string; code: string; name: Translation; revision?: number; type?: 'school'|'department'; parentId?: string|null; kind?: Kind; isActive?: boolean };
type Settings = { approvalDays: number; emailDomains: string[]; revision: number };
type Version = Template & { status: string };
const emptyName = (): Translation => ({RU:'',KZ:'',EN:''});

function EntryEditor({kind, entry, units, onClose, onSaved}: {kind: Kind; entry: Entry|null; units: Entry[]; onClose:()=>void; onSaved:()=>void}) {
  const [code,setCode]=useState(entry?.code ?? '');
  const [name,setName]=useState(entry?.name ?? emptyName());
  const [type,setType]=useState(entry?.type ?? 'school');
  const [parent,setParent]=useState(entry?.parentId ?? '');
  const [active,setActive]=useState(entry?.isActive ?? true);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const save=async()=>{
    setBusy(true); setError('');
    try {
      const path=kind==='department'?'/api/admin/directories/departments':'/api/admin/directories/catalogs/'+kind;
      await api(path+(entry?'/'+entry._id:''),entry?'PATCH':'POST',{code,name,revision:entry?.revision??0,...(kind==='department'?{type,parentId:type==='department'?parent:null}:{isActive:active})});
      onSaved();
    } catch(e) {setError(e instanceof Error?e.message:tr('Не удалось сохранить.'));} finally {setBusy(false);}
  };
  return <div className="dialog-backdrop"><form className="dialog panel management-dialog" role="dialog" aria-modal="true" onSubmit={e=>{e.preventDefault();void save();}}>
    <div className="dialog-heading"><h2>{entry?tr('Изменить'):tr('Добавить запись')}</h2><button type="button" className="icon-button" onClick={onClose} disabled={busy} aria-label={tr('Закрыть')}><X size={20}/></button></div>
    <label className="form-field"><span>{tr('Код')}</span><input className="input" required disabled={kind==='department'&&!!entry} value={code} pattern="[A-Za-z0-9][A-Za-z0-9_.-]*" onChange={e=>setCode(e.target.value)}/></label>
    {languages.map(lang=><label className="form-field" key={lang}><span>{tr('Название')} · {lang}</span><input className="input" required maxLength={2000} value={name[lang]} onChange={e=>setName({...name,[lang]:e.target.value})}/></label>)}
    {kind==='department'?<><label className="form-field"><span>{tr('Тип подразделения')}</span><select className="input" disabled={!!entry} value={type} onChange={e=>setType(e.target.value as 'school'|'department')}><option value="school">{tr('Школа')}</option><option value="department">{tr('Кафедра')}</option></select></label>
      {type==='department'&&<label className="form-field"><span>{tr('Родительская школа')}</span><select className="input" required disabled={!!entry} value={parent} onChange={e=>setParent(e.target.value)}><option value="">{tr('Выберите школу')}</option>{units.filter(u=>u.type==='school').map(u=><option key={u._id} value={u._id}>{u.name[getLanguage()]}</option>)}</select></label>}</>:<label className="choice"><input type="checkbox" checked={active} onChange={e=>setActive(e.target.checked)}/>{tr('Активен')}</label>}
    {error&&<div className="notice error" role="alert">{tr(error)}</div>}
    <div className="form-footer"><button className="button secondary" type="button" disabled={busy} onClick={onClose}>{tr('Отмена')}</button><button className="button primary" type="submit" disabled={busy}><Save size={17}/>{tr('Сохранить')}</button></div>
  </form></div>;
}

function SystemSettings() {
  const [settings,setSettings]=useState<Settings|null>(null);
  const [domains,setDomains]=useState('');
  const [error,setError]=useState('');
  const [saved,setSaved]=useState(false);
  const [busy,setBusy]=useState(false);
  useEffect(()=>{api<Settings>('/api/admin/settings').then(value=>{setSettings(value);setDomains(value.emailDomains.join('\n'));}).catch(e=>setError(e.message));},[]);
  const save=async()=>{
    if(!settings)return;
    setBusy(true);setError('');setSaved(false);
    try {const result=await api<Settings>('/api/admin/settings','PUT',{...settings,emailDomains:domains.split(/[\s,;]+/).filter(Boolean)});setSettings(result);setDomains(result.emailDomains.join('\n'));setSaved(true);}
    catch(e){setError(e instanceof Error?e.message:tr('Не удалось сохранить.'));}finally{setBusy(false);}
  };
  return <section className="panel records-panel"><div className="table-toolbar"><h3>{tr('Настройки системы')}</h3></div>
    {settings&&<form className="directory-form" onSubmit={e=>{e.preventDefault();void save();}}><label className="form-field"><span>{tr('Срок согласования (рабочие дни)')}</span><input className="input" type="number" required min={1} max={60} value={settings.approvalDays} onChange={e=>{setSettings({...settings,approvalDays:Number(e.target.value)});setSaved(false);}}/></label>
      <label className="form-field"><span>{tr('Разрешённые почтовые домены')}</span><textarea className="input" required rows={4} value={domains} onChange={e=>{setDomains(e.target.value);setSaved(false);}}/><small>{tr('Укажите по одному домену на строку.')}</small></label>
      <button className="button primary" disabled={busy}><Save size={17}/>{tr('Сохранить')}</button></form>}
    {error&&<div className="notice error" role="alert">{tr(error)}</div>}{saved&&<div className="notice success" role="status">{tr('Настройки сохранены.')}</div>}
  </section>;
}

function collectTranslations(value: unknown, path='', result: Record<string,Translation>={}) {
  if(!value||typeof value!=='object')return result;
  const item=value as Record<string,unknown>;
  if(Object.keys(item).length===3&&languages.every(lang=>typeof item[lang]==='string')) result[path]={...(item as Translation)};
  else Object.entries(item).forEach(([key,child])=>collectTranslations(child,path+'/'+key,result));
  return result;
}

function TemplateVersions({onChanged}:{onChanged:()=>void}) {
  const [versions,setVersions]=useState<Version[]>([]);
  const [draft,setDraft]=useState<Record<string,Translation>|null>(null);
  const [lang,setLang]=useState<Language>(getLanguage());
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const load=()=>api<Version[]>('/api/admin/template-versions').then(setVersions).catch(e=>setError(e.message));
  useEffect(()=>{void load();},[]);
  const base=versions[0];
  const publish=async()=>{
    if(!base||!draft)return;
    setBusy(true);setError('');
    try{await api('/api/admin/template-versions','POST',{baseId:base._id,translations:draft});setDraft(null);await load();onChanged();}
    catch(e){setError(e instanceof Error?e.message:tr('Не удалось сохранить.'));}finally{setBusy(false);}
  };
  function start(){if(base)setDraft(collectTranslations({title:base.title,languages:base.languages,ratingScale:base.ratingScale,sections:base.sections}));}
  return <section className="panel records-panel"><div className="table-toolbar"><div><h3>{tr('Версии шаблона')}</h3><span className="muted">{tr('Опубликованные версии сохраняются для ранее созданных листов.')}</span></div>{base&&!draft&&<button className="button primary" onClick={start}><Plus size={17}/>{tr('Новая версия')}</button>}</div>
    <div className="directory-form">{versions.map((v,index)=><div className="admin-directory" key={v._id}><strong>{tr('Версия')} {v.version}</strong><span>{v.title[getLanguage()]} · {index===0?tr('Текущая версия'):tr('Опубликовано')}</span></div>)}
    {draft&&<form onSubmit={e=>{e.preventDefault();void publish();}}><div className="table-toolbar"><h3>{tr('Редактирование переводов')}</h3><select className="input" value={lang} onChange={e=>setLang(e.target.value as Language)}>{languages.map(l=><option key={l}>{l}</option>)}</select></div>
      <div className="template-translation-list">{Object.entries(draft).map(([path,value])=><label className="form-field" key={path}><span>{value[getLanguage()] || value.RU}</span><textarea className="input" required maxLength={2000} rows={2} value={value[lang]} onChange={e=>setDraft({...draft,[path]:{...value,[lang]:e.target.value}})}/></label>)}</div><div className="form-footer"><button type="button" className="button secondary" disabled={busy} onClick={()=>setDraft(null)}>{tr('Отмена')}</button><button className="button primary" disabled={busy||Object.values(draft).some(v=>languages.some(l=>!v[l].trim()))}>{tr('Опубликовать версию')}</button></div></form>}</div>
    {error&&<div className="notice error" role="alert">{tr(error)}</div>}
  </section>;
}

export function Directories({onChanged}:{onChanged:()=>void}) {
  const [tab,setTab]=useState<Kind|'settings'|'templates'>('department');
  const [units,setUnits]=useState<Entry[]>([]);
  const [catalogs,setCatalogs]=useState<Entry[]>([]);
  const [editor,setEditor]=useState<{kind:Kind;entry:Entry|null}|null>(null);
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  const load=async()=>{setLoading(true);setError('');try{const [a,b]=await Promise.all([api<Entry[]>('/api/admin/directories/departments'),api<Entry[]>('/api/admin/directories/catalogs')]);setUnits(a);setCatalogs(b);}catch(e){setError(e instanceof Error?e.message:tr('Не удалось загрузить справочники.'));}finally{setLoading(false);}};
  useEffect(()=>{void load();},[]);
  const labels={department:'Подразделения',discipline:'Дисциплины',group:'Группы',settings:'Настройки',templates:'Шаблоны'};
  const shown=tab==='department'?units:catalogs.filter(c=>c.kind===tab);
  return <div className="directory-section"><div className="tabs panel admin-tabs">{Object.entries(labels).map(([key,label])=><button key={key} className={tab===key?'active':''} onClick={()=>setTab(key as typeof tab)}>{tr(label)}</button>)}</div>
    {tab==='settings'?<SystemSettings/>:tab==='templates'?<TemplateVersions onChanged={onChanged}/>:<section className="panel records-panel"><div className="table-toolbar"><h3>{tr(labels[tab])}</h3><button className="button primary" onClick={()=>setEditor({kind:tab,entry:null})}><Plus size={17}/>{tr('Добавить запись')}</button></div>
    {error&&<div className="notice error">{tr(error)}</div>}{loading?<p className="empty-state">{tr('Загрузка…')}</p>:<div className="records-table-wrap"><table className="records-table management-table"><thead><tr><th>{tr('Код')}</th><th>{tr('Название')}</th><th>{tab==='department'?tr('Тип подразделения'):tr('Статус')}</th><th>{tr('Действия')}</th></tr></thead><tbody>{shown.map(entry=><tr key={entry._id}><td>{entry.code}</td><td><strong>{entry.name[getLanguage()]}</strong>{entry.parentId&&<small>{units.find(u=>u._id===entry.parentId)?.name[getLanguage()]}</small>}</td><td>{tab==='department'?tr(entry.type==='school'?'Школа':'Кафедра'):tr(entry.isActive?'Активен':'Отключён')}</td><td><button className="button secondary" onClick={()=>setEditor({kind:tab,entry})}><Edit3 size={15}/>{tr('Изменить')}</button></td></tr>)}</tbody></table>{!shown.length&&<div className="empty-state">{tr('Записей пока нет')}</div>}</div>}</section>}
    {editor&&<EntryEditor kind={editor.kind} entry={editor.entry} units={units} onClose={()=>setEditor(null)} onSaved={()=>{setEditor(null);void load();onChanged();}}/>}
  </div>;
}
