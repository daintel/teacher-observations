import { tr } from './i18n';
import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Download, Fingerprint, LoaderCircle, ShieldCheck, X } from 'lucide-react';
import { api } from './api';
import { checkNcLayer, downloadBase64, sha256Hex, signCms } from './ncalayer';
import type { Language, Observation } from './types';

interface Preparation {
  sessionId: string;
  pdfBase64: string;
  sha256: string;
  filename: string;
  language: Language;
  expiresAt: string;
  certificateChain: string[];
  tsaUrl: string | null;
}

interface Inspection {
  contentMatches: boolean | null;
  sha256: string;
  signerCount: number;
  distinctSignerCount: number;
  timestampTokenCount: number;
  cryptographicallyVerified: boolean;
  certificateChainVerified?: boolean;
  ocspVerified?: boolean;
  timestampVerified?: boolean;
  verificationStatus: 'sdk_required' | 'sdk_error' | 'test_verified' | 'test_incomplete';
  acceptedForApproval: boolean;
}

async function encodeFile(file: File) {
  if (file.size > 6_000_000) throw new Error(tr("Максимальный размер файла — 6 МБ."));
  const bytes = new Uint8Array(await file.arrayBuffer());
  let value = '';
  for (let index = 0; index < bytes.length; index += 16384) {
    value += String.fromCharCode(...bytes.subarray(index, index + 16384));
  }
  return btoa(value);
}

function VerificationDetails({ result }: { result: Inspection }) {
  return <div className={`signing-result ${result.verificationStatus !== 'test_verified' ? 'verification-partial' : ''}`}>
    <strong><ShieldCheck size={17} /> {result.verificationStatus === 'test_verified' ? tr("Тестовая ЭЦП проверена KalkanCrypt") : tr("Проверка CMS завершена")}</strong>
    <dl>
      <div><dt>{tr("Подписантов в контейнере")}</dt><dd>{result.signerCount}</dd></div>
      <div><dt>{tr("Криптографическая подпись")}</dt><dd>{result.cryptographicallyVerified ? tr("Проверена") : tr("Не подтверждена")}</dd></div>
      <div><dt>{tr("Цепочка сертификатов")}</dt><dd>{result.certificateChainVerified ? tr("Проверена") : tr("Не подтверждена")}</dd></div>
      <div><dt>OCSP</dt><dd>{result.ocspVerified ? tr("Действителен") : tr("Не подтверждён")}</dd></div>
      <div><dt>{tr("Метка времени TSP")}</dt><dd>{result.timestampVerified ? tr("Проверена") : tr("Не подтверждена")}</dd></div>
      <div><dt>{tr("Сравнение с исходным PDF")}</dt><dd>{result.contentMatches === true ? tr("Совпадает") : tr("Исходный PDF не выбран")}</dd></div>
    </dl>
    <div className="signing-hash"><span>{tr("SHA-256 вложенного PDF")}</span><code>{result.sha256}</code></div>
  </div>;
}

function SavedCmsVerification() {
  const [cmsFile, setCmsFile] = useState<File | null>(null);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [result, setResult] = useState<Inspection | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const verify = async () => {
    if (!cmsFile) return;
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const cmsBase64 = await encodeFile(cmsFile);
      const expectedSha256 = pdfFile ? await sha256Hex(await encodeFile(pdfFile)) : undefined;
      setResult(await api<Inspection>('/api/demo/signing/verify-file', 'POST', { cmsBase64, expectedSha256 }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось проверить CMS."));
    } finally {
      setBusy(false);
    }
  };

  return <details className="panel saved-cms-panel">
    <summary>{tr("Проверить скачанный CMS")}</summary>
    <div className="saved-cms-fields">
      <label className="form-field"><span>{tr("Файл CMS")}</span><input type="file" className="input" accept=".cms,.p7s,.p7m" disabled={busy} onChange={event => { setCmsFile(event.target.files?.[0] ?? null); setResult(null); }} /></label>
      <label className="form-field"><span>{tr("Исходный PDF (для сравнения, необязательно)")}</span><input type="file" className="input" accept=".pdf,application/pdf" disabled={busy} onChange={event => { setPdfFile(event.target.files?.[0] ?? null); setResult(null); }} /></label>
      <button className="button primary" disabled={!cmsFile || busy} onClick={() => void verify()}>{busy ? <LoaderCircle className="spin" size={16} /> : <ShieldCheck size={16} />} {tr("Проверить подпись файла")}</button>
      {error && <div className="notice error" role="alert">{tr(error)}</div>}
      {result && <VerificationDetails result={result} />}
    </div>
  </details>;
}

export function SigningTest({ observation, actorId, save, onClose }: {
  observation: Observation;
  actorId: string;
  save: () => Promise<boolean>;
  onClose: () => void;
}) {
  const [connection, setConnection] = useState<'idle' | 'checking' | 'connected' | 'failed'>('idle');
  const [sdkReady, setSdkReady] = useState(false);
  const [session, setSession] = useState<Preparation | null>(null);
  const [cms, setCms] = useState('');
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [busy, setBusy] = useState<'preparing' | 'signing' | 'inspecting' | null>(null);
  const [error, setError] = useState('');
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    void api<{ serverCertificateVerification: string }>('/api/signing/status').then(status => {
      setSdkReady(status.serverCertificateVerification === 'test_sdk_ready');
    }).catch(() => setSdkReady(false));
  }, []);

  const connect = async () => {
    setConnection('checking');
    setError('');
    try {
      await checkNcLayer();
      setConnection('connected');
    } catch (cause) {
      setConnection('failed');
      setError(cause instanceof Error ? cause.message : tr("Не удалось подключиться к NCALayer."));
    }
  };

  const prepare = async () => {
    setBusy('preparing');
    setError('');
    try {
      if (!await save()) throw new Error(tr("Сначала исправьте ошибку сохранения листа."));
      const prepared = await api<Preparation>(`/api/demo/observations/${observation._id}/signing-test`, 'POST', { actorId });
      if (await sha256Hex(prepared.pdfBase64) !== prepared.sha256) throw new Error(tr("Хеш PDF не совпал."));
      setSession(prepared);
      setCms('');
      setInspection(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось подготовить PDF."));
    } finally {
      setBusy(null);
    }
  };

  const sign = async (append: boolean) => {
    if (!session) return;
    setBusy('signing');
    setError('');
    const controller = new AbortController();
    abort.current = controller;
    try {
      const signed = await signCms(append ? cms : session.pdfBase64, session.language, controller.signal, session.certificateChain, session.tsaUrl);
      setBusy('inspecting');
      const result = await api<Inspection>(`/api/demo/signing-tests/${session.sessionId}/inspect`, 'POST', { actorId, cmsBase64: signed });
      if (append && inspection && result.signerCount <= inspection.signerCount) throw new Error(tr("NCALayer не добавил второго подписанта к CMS."));
      setCms(signed);
      setInspection(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tr("Не удалось получить подпись."));
    } finally {
      abort.current = null;
      setBusy(null);
    }
  };

  return (
    <div className="dialog-backdrop">
      <section className="dialog signing-dialog panel" role="dialog" aria-modal="true" aria-labelledby="signing-title">
        <div className="dialog-heading"><h2 id="signing-title"><Fingerprint size={22} /> NCALayer</h2><button className="icon-button" onClick={onClose} disabled={Boolean(busy)} aria-label={tr("Закрыть")}><X size={18} /></button></div>
        <p>{tr("Учебный тест подписания PDF через NCALayer. Используйте тестовый сертификат НУЦ РК. Выбор ключа и ввод пароля происходят в отдельном окне NCALayer.")}</p>
        <div className={`notice ${sdkReady ? 'success' : 'warning'}`}><strong>{sdkReady ? tr("Тестовый SDK НУЦ РК подключён.") : tr("Серверная проверка ЭЦП требует SDK НУЦ РК.")}</strong> {tr("Тестовый CMS можно скачать, а статус согласования листа не меняется.")}</div>
        <div className="signing-step"><div><strong>{tr("1. Подключение NCALayer")}</strong><span>{connection === 'connected' ? tr("Защищённое локальное соединение установлено") : tr("Порт 13579, защищённый WebSocket")}</span></div><button className="button secondary" disabled={connection === 'checking' || Boolean(busy)} onClick={() => void connect()}>{connection === 'checking' ? <LoaderCircle className="spin" size={16} /> : connection === 'connected' ? <CheckCircle2 size={16} /> : <ShieldCheck size={16} />}{connection === 'connected' ? tr("Проверить снова") : tr("Проверить")}</button></div>
        <div className="signing-step"><div><strong>{tr("2. Подготовка PDF")}</strong><span>{session ? tr("Исходный PDF, язык {0}", [session.language]) : tr("Полностью заполненный лист")}</span></div><button className="button secondary" disabled={Boolean(busy)} onClick={() => void prepare()}>{busy === 'preparing' ? <LoaderCircle className="spin" size={16} /> : <CheckCircle2 size={16} />}{session ? tr("Подготовить заново") : tr("Подготовить PDF")}</button></div>
        {session && <div className="signing-hash"><span>SHA-256</span><code>{session.sha256}</code><button className="text-button" onClick={() => downloadBase64(session.pdfBase64, session.filename, 'application/pdf')}><Download size={15} /> {tr("Скачать исходный PDF")}</button></div>}
        <div className="signing-step"><div><strong>{tr("3. CMS-подпись")}</strong><span>{inspection ? tr("CMS получен, содержимое совпадает с PDF") : tr("Запрашивается метка времени TSP")}</span></div><button className="button primary" disabled={connection !== 'connected' || !session || Boolean(busy) || Boolean(cms)} onClick={() => void sign(false)}>{busy === 'signing' || busy === 'inspecting' ? <LoaderCircle className="spin" size={17} /> : <Fingerprint size={17} />} {tr("Подписать")}</button></div>
        {busy === 'signing' && <div className="signing-wait"><span>{tr("Завершите операцию в окне NCALayer.")}</span><button className="text-button" onClick={() => abort.current?.abort()}>{tr("Отменить")}</button></div>}
        {inspection && session && <div className="signing-result"><strong><CheckCircle2 size={17} /> {inspection.verificationStatus === 'test_verified' ? tr("Тестовая ЭЦП проверена KalkanCrypt") : tr("Структура CMS проверена")}</strong><dl><div><dt>{tr("Подписантов в контейнере")}</dt><dd>{inspection.signerCount}</dd></div><div><dt>{tr("Уникальных идентификаторов сертификатов")}</dt><dd>{inspection.distinctSignerCount}</dd></div><div><dt>{tr("Метки времени в CMS")}</dt><dd>{inspection.timestampTokenCount}</dd></div><div><dt>{tr("Криптографическая подпись")}</dt><dd>{inspection.cryptographicallyVerified ? tr("Проверена") : tr("Не подтверждена")}</dd></div><div><dt>{tr("Цепочка тестовых сертификатов")}</dt><dd>{inspection.certificateChainVerified ? tr("Проверена") : tr("Не подтверждена")}</dd></div><div><dt>OCSP</dt><dd>{inspection.ocspVerified ? tr("Действителен") : tr("Не подтверждён")}</dd></div><div><dt>{tr("Метка времени TSP")}</dt><dd>{inspection.timestampVerified ? tr("Проверена") : tr("Не подтверждена")}</dd></div></dl><span>{tr("Результат тестовой проверки. Юридическое согласование требует корпоративной авторизации и сверки ИИН.")}</span><div className="header-actions"><button className="button secondary" disabled={Boolean(busy) || inspection.signerCount >= 2} onClick={() => void sign(true)}>{tr("Добавить подпись")}</button><button className="button primary" onClick={() => downloadBase64(cms, session.filename.replace(/\.pdf$/, '.cms'), 'application/pkcs7-mime')}><Download size={17} /> {tr("Скачать CMS")}</button></div></div>}
        {error && <div className="notice error" role="alert">{tr(error)}</div>}
        <SavedCmsVerification />
      </section>
    </div>
  );
}
