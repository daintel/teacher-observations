import { tr } from './i18n';
import { useEffect, useRef, useState } from 'react';
import { Download, Fingerprint, LoaderCircle, X } from 'lucide-react';
import { api } from './api';
import { downloadBase64, sha256Hex, signCms } from './ncalayer';
import type { Language, Observation } from './types';

interface Preparation {
  sessionId: string;
  inputBase64: string;
  pdfBase64: string;
  sha256: string;
  language: Language;
  role: 'observer' | 'teacher';
}

export function CorporateSigning({ observation, role, save, onSigned, onClose }: {
  observation: Observation;
  role: 'observer' | 'teacher';
  save: () => Promise<boolean>;
  onSigned: (observation: Observation) => void;
  onClose: () => void;
}) {
  const [prepared, setPrepared] = useState<Preparation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const abort = useRef<AbortController | null>(null);
  const url = `/api/observations/${observation._id}/signature`;
  useEffect(() => () => abort.current?.abort(), []);

  const prepare = async () => {
    setError('');
    setBusy(true);
    try {
      if (!await save()) throw new Error(tr("Сначала сохраните изменения."));
      const result = await api<Preparation>(url + '/prepare', 'POST', { role });
      if (await sha256Hex(result.pdfBase64) !== result.sha256) throw new Error(tr("Хеш исходного PDF не совпал."));
      setPrepared(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось подготовить лист."));
    } finally {
      setBusy(false);
    }
  };

  const sign = async () => {
    if (!prepared) return;
    setBusy(true);
    setError('');
    const controller = new AbortController();
    abort.current = controller;
    try {
      const cmsBase64 = await signCms(prepared.inputBase64, prepared.language, controller.signal, [], null);
      const updated = await api<Observation>(url + '/complete', 'POST', { sessionId: prepared.sessionId, cmsBase64 });
      onSigned(updated);
      onClose();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("ЭЦП не прошла проверку."));
    } finally {
      abort.current = null;
      setBusy(false);
    }
  };

  return <div className="dialog-backdrop"><section className="dialog panel" role="dialog" aria-modal="true" aria-labelledby="signing-title">
    <div className="dialog-heading"><h2 id="signing-title">{role === 'observer' ? tr("Подписать и отправить") : tr("Подписать и подтвердить")}</h2><button className="icon-button" onClick={onClose} disabled={busy} aria-label={tr("Закрыть")}><X size={20}/></button></div>
    <p>{role === 'observer' ? tr("Будет подписан PDF листа на выбранном языке.") : tr("Вторая подпись добавляется в исходный CMS с подписью наблюдателя.")} {tr("Для подписания понадобится действующая ЭЦП НУЦ РК и запущенный NCALayer.")}</p>
    {prepared && <><button className="button secondary" disabled={busy} onClick={() => downloadBase64(prepared.pdfBase64, observation.number + '.pdf', 'application/pdf')}><Download size={17}/> {tr("Просмотреть исходный PDF")}</button><div className="signing-hash"><span>SHA-256 PDF</span><code>{prepared.sha256}</code></div></>}
    {error && <div className="notice error" role="alert">{tr(error)}</div>}
    <div className="form-footer"><button className="button secondary" disabled={busy} onClick={onClose}>{tr("Отмена")}</button>
      {prepared ? <button className="button primary" disabled={busy} onClick={() => void sign()}>{busy ? <LoaderCircle className="spin" size={18}/> : <Fingerprint size={18}/>} {tr("Подписать через NCALayer")}</button>
        : <button className="button primary" disabled={busy} onClick={() => void prepare()}>{busy ? <LoaderCircle className="spin" size={18}/> : <Download size={18}/>} {tr("Подготовить PDF")}</button>}
    </div>
  </section></div>;
}
