import { tr, localeTag } from './i18n';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, CheckCircle2, ChevronLeft, Cloud, Download, Fingerprint, LoaderCircle, RotateCcw, Save, Send, Trash2, X } from 'lucide-react';
import { api, ApiError } from './api';
import { FieldEditor, fieldComplete } from './Fields';
import { SigningTest } from './SigningTest';
import { CorporateSigning } from './CorporateSigning';
import { languageLabels, statusLabels } from './types';
import type { CatalogEntry, Language, Observation, Teacher, Template } from './types';

interface EditorProps {
  observation: Observation;
  template: Template;
  teachers: Teacher[];
  activeTeacherId: string;
  onBack: () => void;
  onSaved: (observation: Observation) => void;
  onDeleted: (id: string) => void;
  registerSave: (save: (() => Promise<boolean>) | null) => void;
  demoMode: boolean;
}

export function ObservationEditor({ observation, template, teachers, activeTeacherId, onBack, onSaved, onDeleted, registerSave, demoMode }: EditorProps) {
  const [catalogs, setCatalogs] = useState<CatalogEntry[]>([]);
  useEffect(() => { api<CatalogEntry[]>('/api/catalogs').then(setCatalogs).catch(() => {}); }, []);
  const [draft, setDraft] = useState(observation);
  const draftRef = useRef(observation);
  const changesRef = useRef<Record<string, unknown>>({});
  const savingRef = useRef<Promise<boolean> | null>(null);
  const [sectionIndex, setSectionIndex] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [lastSaved, setLastSaved] = useState(observation.updatedAt);
  const [workflowBusy, setWorkflowBusy] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState(false);
  const [dialog, setDialog] = useState<'confirm' | 'return' | null>(null);
  const [comment, setComment] = useState('');
  const [signingOpen, setSigningOpen] = useState(false);
  const [corporateRole, setCorporateRole] = useState<'observer' | 'teacher' | null>(null);
  const editable = observation.observerId === activeTeacherId && ['draft', 'returned', 'recalled'].includes(observation.status);
  const section = template.sections[sectionIndex];
  const scored = section.fields.every(field => field.type === 'score');
  const completedSections = template.sections.filter(item => item.fields.every(field => fieldComplete(field, draft))).length;

  const change = (field: string, value: unknown) => {
    const next = { ...draftRef.current, [field]: value };
    draftRef.current = next;
    changesRef.current[field] = value;
    setDraft(next);
    setDirty(true);
    setError('');
    setFieldErrors(previous => {
      const updated = { ...previous };
      for (const key of Object.keys(updated)) if (key === field || key.startsWith(`${field}.`)) delete updated[key];
      return updated;
    });
  };

  const save = useCallback(async (): Promise<boolean> => {
    if (!editable) return true;
    if (savingRef.current) {
      const success = await savingRef.current;
      return success && save();
    }
    const changes = changesRef.current;
    if (!Object.keys(changes).length) return true;
    changesRef.current = {};
    setSaving(true);
    setError('');
    setFieldErrors({});
    const operation = (async () => {
      try {
        const saved = await api<Observation>(`/api/observations/${observation._id}`, 'PATCH', changes);
        setLastSaved(saved.updatedAt);
        onSaved(saved);
        setDirty(Object.keys(changesRef.current).length > 0);
        return true;
      } catch (cause) {
        changesRef.current = { ...changes, ...changesRef.current };
        setError(cause instanceof Error ? cause.message : tr("Не удалось сохранить лист."));
        if (cause instanceof ApiError) setFieldErrors(cause.fields);
        setDirty(true);
        return false;
      } finally {
        setSaving(false);
        savingRef.current = null;
      }
    })();
    savingRef.current = operation;
    return operation;
  }, [editable, observation._id, onSaved]);

  useEffect(() => {
    registerSave(save);
    const timer = window.setInterval(() => { void save(); }, 20000);
    return () => {
      window.clearInterval(timer);
      registerSave(null);
    };
  }, [save, registerSave]);

  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', beforeUnload);
    return () => window.removeEventListener('beforeunload', beforeUnload);
  }, [dirty]);

  const selectSection = (index: number) => {
    setSectionIndex(index);
    void save();
  };

  const changeLanguage = (language: Language) => {
    if (editable) {
      change('language', language);
    } else {
      const next = { ...draftRef.current, language };
      draftRef.current = next;
      setDraft(next);
    }
  };

  const performAction = async (action: 'submit' | 'confirm' | 'return' | 'recall') => {
    setWorkflowBusy(true);
    setError('');
    try {
      if (!await save()) return;
      const endpoint = demoMode ? `/api/demo/observations/${observation._id}/workflow/${action}` : `/api/observations/${observation._id}/approval/${action}`;
      const payload = demoMode ? { actorId: activeTeacherId, comment: action === 'confirm' || action === 'return' ? comment : undefined } : { comment: action === 'return' ? comment : '' };
      const updated = await api<Observation>(endpoint, 'POST', payload);
      draftRef.current = updated;
      setDraft(updated);
      setLastSaved(updated.updatedAt);
      setDirty(false);
      setDialog(null);
      setComment('');
      onSaved(updated);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось изменить статус листа."));
    } finally {
      setWorkflowBusy(false);
    }
  };

  const downloadPdf = async () => {
    setDownloadBusy(true);
    setError('');
    try {
      if (!await save()) return;
      const language = draftRef.current.language;
      const response = await fetch(`/api/demo/observations/${observation._id}/pdf?language=${language}`);
      if (!response.ok) throw new Error(tr("Не удалось сформировать PDF."));
      const fileUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = fileUrl;
      link.download = `${observation.number}-${language}.pdf`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(fileUrl), 1000);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось скачать PDF."));
    } finally {
      setDownloadBusy(false);
    }
  };

  const openDialog = (action: 'confirm' | 'return') => {
    setComment('');
    setDialog(action);
  };
  const canReview = draft.status === 'pending' && observation.observedTeacherId === activeTeacherId;
  const canRecall = draft.status === 'pending' && observation.observerId === activeTeacherId;
  const deleteRecalled = async () => {
    if (!window.confirm(tr('Удалить отозванный лист?'))) return;
    setWorkflowBusy(true);
    try {
      await api('/api/observations/' + observation._id, 'DELETE');
      onDeleted(observation._id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr('Не удалось удалить лист.'));
    } finally { setWorkflowBusy(false); }
  };
  const overdue = draft.status === 'pending' && !!draft.deadline && new Date(draft.deadline).getTime() < Date.now();

  return (
    <div className="page editor-page">
      <button className="text-button back-link" onClick={onBack}><ChevronLeft size={18} /> {tr("Все листы наблюдения")}</button>
      <div className="page-heading editor-heading">
        <div>
          <div className="heading-overline"><span>{draft.number.length > 25 ? `OBS-${draft.number.slice(-8).toUpperCase()}` : draft.number}</span><span className={`status status-${overdue ? 'overdue' : draft.status}`}><i />{(overdue ? tr("Просрочен") : tr(statusLabels[draft.status]))}</span></div>
          <h1>{draft.lessonTopic || tr("Лист наблюдения")}</h1>
          <p>{template.title[draft.language]}</p>
        </div>
        <div className="header-actions">
          {draft.status === 'recalled' && observation.observerId === activeTeacherId && <button className="button secondary" disabled={workflowBusy || saving} onClick={() => void deleteRecalled()}><Trash2 size={17}/>{tr('Удалить лист')}</button>}
          {demoMode && <button className="button secondary" disabled={workflowBusy || downloadBusy} onClick={() => setSigningOpen(true)}><Fingerprint size={18} /> NCALayer</button>}
          {demoMode && <button className="button secondary" disabled={downloadBusy || workflowBusy} onClick={() => void downloadPdf()}>{downloadBusy ? <LoaderCircle className="spin" size={18} /> : <Download size={18} />} PDF</button>}
          {editable && <button className="button primary" disabled={saving || !dirty || workflowBusy} onClick={() => void save()}>{saving ? <LoaderCircle className="spin" size={18} /> : <Save size={18} />} {tr("Сохранить черновик")}</button>}
        </div>
      </div>
      <div className="editor-toolbar">
        <div className="editor-progress"><span>{tr("Заполнено")} <strong>{completedSections} {tr("из 9")}</strong></span><div className="progress-track"><div style={{ width: `${completedSections / 9 * 100}%` }} /></div></div>
        <div className="language-switch" aria-label={editable ? tr("Язык формы") : tr("Язык просмотра")}>
          {(Object.keys(languageLabels) as Language[]).map(language => <button key={language} className={draft.language === language ? 'active' : ''} disabled={workflowBusy || downloadBusy} aria-pressed={draft.language === language} title={languageLabels[language]} onClick={() => changeLanguage(language)}>{language}</button>)}
        </div>
        <div className={`save-indicator ${error && dirty ? 'save-error' : ''}`} role="status">
          {saving ? <><LoaderCircle className="spin" size={16} /> {tr("Сохранение…")}</> : error && dirty ? <><Cloud size={16} /> {tr("Не сохранено")}</> : dirty ? <><Cloud size={16} /> {tr("Есть изменения")}</> : <><CheckCircle2 size={16} /> {tr("Сохранено")} {new Date(lastSaved).toLocaleTimeString(localeTag(), { hour: '2-digit', minute: '2-digit' })}</>}
        </div>
      </div>
      {demoMode ? <div className="workflow-panel panel">
        <div className="workflow-info"><strong>{tr("Учебное согласование")}</strong><span>{tr("Демонстрационный режим без ЭЦП")}{draft.status === 'pending' && draft.deadline ? tr(" · срок ответа {0}", [new Date(draft.deadline).toLocaleDateString(localeTag())]) : ''}</span></div>
        <div className="workflow-actions">
          {editable && <button className="button primary" disabled={workflowBusy || downloadBusy} onClick={() => void performAction('submit')}>{workflowBusy ? <LoaderCircle className="spin" size={17} /> : <Send size={17} />} {tr("На согласование")}</button>}
          {canReview && <><button className="button secondary" disabled={workflowBusy} onClick={() => openDialog('return')}><RotateCcw size={17} /> {tr("Вернуть")}</button><button className="button primary" disabled={workflowBusy} onClick={() => openDialog('confirm')}><Check size={17} /> {tr("Подтвердить")}</button></>}
          {canRecall && <button className="button secondary" disabled={workflowBusy} onClick={() => void performAction('recall')}><RotateCcw size={17} /> {tr("Отозвать")}</button>}
          {draft.status === 'confirmed' && <span className="confirmed-message"><CheckCircle2 size={19} /> {tr("Подтверждён в учебном режиме")}</span>}
        </div>
      </div> : <div className="workflow-panel panel">
        <div className="workflow-info"><strong>{tr("Согласование с ЭЦП")}</strong><span>{draft.status === 'confirmed' ? tr("Обе подписи сохранены") : draft.status === 'pending' ? tr("Ожидается вторая подпись") : tr("Подпись НУЦ РК через NCALayer")}</span></div>
        <div className="workflow-actions">
          {editable && <button className="button primary" disabled={workflowBusy || saving} onClick={() => setCorporateRole('observer')}><Fingerprint size={17}/> {tr("Подписать и отправить")}</button>}
          {canReview && <><button className="button secondary" disabled={workflowBusy} onClick={() => openDialog('return')}><RotateCcw size={17}/> {tr("Вернуть")}</button><button className="button primary" disabled={workflowBusy} onClick={() => setCorporateRole('teacher')}><Fingerprint size={17}/> {tr("Подписать и подтвердить")}</button></>}
          {canRecall && <button className="button secondary" disabled={workflowBusy} onClick={() => void performAction('recall')}><RotateCcw size={17}/> {tr("Отозвать")}</button>}
          {['pending','confirmed'].includes(draft.status) && <><a className="button secondary" href={`/api/observations/${observation._id}/signed-files/pdf`}><Download size={16}/> {tr("Оригинал PDF")}</a><a className="button secondary" href={`/api/observations/${observation._id}/signed-files/cms`}><Download size={16}/> CMS</a><a className="button secondary" href={`/api/observations/${observation._id}/signed-files/visual`}><Download size={16}/> {tr("PDF со штампами")}</a></>}
        </div>
      </div>}
      {draft.returnReason && draft.status === 'returned' && <div className="notice warning"><strong>{tr("Причина возврата:")}</strong> {draft.returnReason}</div>}
      {draft.observedTeacherComment && draft.status === 'confirmed' && <div className="notice success"><strong>{tr("Комментарий преподавателя:")}</strong> {draft.observedTeacherComment}</div>}
      {error && <div className="notice error" role="alert">{tr(error)}</div>}
      <div className="editor-layout">
        <aside className="section-list panel" aria-label={tr("Разделы формы")}>
          <h3>{tr("Разделы формы")}</h3>
          {template.sections.map((item, index) => {
            const complete = item.fields.every(field => fieldComplete(field, draft));
            return <button key={item.code} className={`section-button ${index === sectionIndex ? 'active' : ''}`} onClick={() => selectSection(index)} aria-label={`${item.code} ${item.title[draft.language]}`} title={item.title[draft.language]} aria-current={index === sectionIndex ? 'step' : undefined}>
              <span className={`section-number ${complete ? 'complete' : ''}`}>{complete ? <Check size={14} /> : item.code}</span><span>{item.title[draft.language]}</span>
            </button>;
          })}
        </aside>
        <section className="panel editor-form">
          <div className="form-section-header"><span className="section-kicker">{tr("Раздел")} {section.code} / 9</span><h2>{section.title[draft.language]}</h2></div>
          {scored ? (
            <>
              <div className="rating-scale">{template.ratingScale.map(item => <div key={item.value}><b>{item.value}</b><span>{item.label[draft.language]}</span></div>)}</div>
              <div className="score-table" role="group" aria-label={section.title[draft.language]}>
                {section.fields.map(field => <div className="score-row" key={field.code}>
                  <div className="criterion"><span>{field.code}</span>{field.label[draft.language]}</div>
                  <div className="score-options" aria-label={field.label[draft.language]}>
                    {[0, 1, 2, 3].map(score => <button key={score} aria-label={`${field.code}: ${score}`} aria-pressed={draft.scores?.[field.code] === score} disabled={!editable || workflowBusy} className={draft.scores?.[field.code] === score ? 'selected' : ''}
                      onClick={() => change('scores', { ...draft.scores, [field.code]: draft.scores?.[field.code] === score ? null : score })}>{score}</button>)}
                  </div>
                  {fieldErrors[`scores.${field.code}`] && <div className="field-error" role="alert">{fieldErrors[`scores.${field.code}`]}</div>}
                </div>)}
              </div>
            </>
          ) : (
            <div className={`fields ${section.code === '1' ? 'general-fields' : ''}`}>
              {section.fields.map(field => <div className={field.code === 'lessonTopic' || field.code === 'room' || field.code === 'lessonTime' ? 'field-wrap span-both' : 'field-wrap'} key={field.code}>
                {field.code === 'practiceElements' && section.practiceHeading && <h3 className="subheading">{section.practiceHeading[draft.language]}</h3>}
                <FieldEditor field={field} draft={draft} teachers={teachers} catalogs={catalogs} disabled={!editable || workflowBusy} onChange={change} error={fieldErrors[field.code] ?? Object.entries(fieldErrors).find(([key]) => key.startsWith(`${field.code}.`))?.[1]} />
              </div>)}
            </div>
          )}
          <div className="form-footer">
            <button className="button secondary" disabled={sectionIndex === 0} onClick={() => selectSection(sectionIndex - 1)}><ArrowLeft size={17} /> {tr("Назад")}</button>
            {sectionIndex < template.sections.length - 1 ? <button className="button primary" onClick={() => selectSection(sectionIndex + 1)}>{tr("Следующий раздел")} <ArrowRight size={17} /></button> : <button className="button primary" onClick={onBack}><Check size={17} /> {tr("Завершить редактирование")}</button>}
          </div>
        </section>
      </div>
      {draft.statusHistory && draft.statusHistory.length > 0 && <details className="panel history-panel"><summary>{tr("История согласования (")}{draft.statusHistory.length})</summary><div className="history-list">{[...draft.statusHistory].reverse().map((event, index) => <div className="history-event" key={`${event.at}-${index}`}><div><strong>{tr(statusLabels[event.toStatus])}</strong><span>{teachers.find(teacher => teacher._id === event.actorId)?.fullName ?? tr("Преподаватель")}</span>{event.comment && <p>{event.comment}</p>}</div><time>{new Date(event.at).toLocaleString(localeTag(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</time></div>)}</div></details>}
      {dialog && <div className="dialog-backdrop"><form className="dialog panel" role="dialog" aria-modal="true" aria-labelledby="dialog-title" onSubmit={event => { event.preventDefault(); void performAction(dialog); }}><div className="dialog-heading"><h2 id="dialog-title">{dialog === 'confirm' ? tr("Подтвердить лист") : tr("Вернуть на исправление")}</h2><button className="icon-button" type="button" aria-label={tr("Закрыть")} disabled={workflowBusy} onClick={() => setDialog(null)}><X size={18} /></button></div><p>{dialog === 'confirm' ? tr("Лист будет подтверждён в учебном режиме и станет доступен для просмотра и выгрузки.") : tr("Наблюдатель сможет исправить лист и отправить его повторно.")}</p><label className="form-field"><span>{dialog === 'confirm' ? tr("Комментарий (необязательно)") : tr("Причина возврата *")}</span><textarea className="input" rows={4} maxLength={2000} required={dialog === 'return'} value={comment} onChange={event => setComment(event.target.value)} /></label>{error && <div className="notice error">{tr(error)}</div>}<div className="form-footer"><button type="button" className="button secondary" disabled={workflowBusy} onClick={() => setDialog(null)}>{tr("Отмена")}</button><button type="submit" disabled={workflowBusy || (dialog === 'return' && !comment.trim())} className="button primary">{workflowBusy && <LoaderCircle className="spin" size={16} />}{dialog === 'confirm' ? tr("Подтвердить (демо)") : tr("Вернуть лист")}</button></div></form></div>}
      {corporateRole && <CorporateSigning observation={observation} role={corporateRole} save={save} onSigned={updated => { draftRef.current = updated; setDraft(updated); setLastSaved(updated.updatedAt); setDirty(false); onSaved(updated); }} onClose={() => setCorporateRole(null)} />}
      {signingOpen && <SigningTest observation={observation} actorId={activeTeacherId} save={save} onClose={() => setSigningOpen(false)} />}
    </div>
  );
}
