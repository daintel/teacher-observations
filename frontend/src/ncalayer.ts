import { tr } from './i18n';
const NCALAYER_URL = 'wss://127.0.0.1:13579/';
const CONNECTION_ERROR = 'NCALayer недоступен. Запустите NCALayer и проверьте доверие к его локальному сертификату.';

export function checkNcLayer(): Promise<void> {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(NCALAYER_URL);
    const timer = window.setTimeout(() => {
      socket.close();
      reject(new Error(CONNECTION_ERROR));
    }, 8000);
    socket.onopen = () => {
      window.clearTimeout(timer);
      socket.close();
      resolve();
    };
    socket.onerror = () => {
      window.clearTimeout(timer);
      socket.close();
      reject(new Error(CONNECTION_ERROR));
    };
    socket.onclose = () => {
      window.clearTimeout(timer);
      reject(new Error(CONNECTION_ERROR));
    };
  });
}

function cmsBase64(result: unknown): string {
  const signatures = result && typeof result === 'object' && 'signatures' in result ? result.signatures : result;
  const single = Array.isArray(signatures) && signatures.length === 1 ? signatures[0] : signatures;
  if (typeof single !== 'string') throw new Error(tr("NCALayer вернул неизвестный формат CMS."));
  const encoded = single.replace(/-----BEGIN (?:CMS|PKCS7)-----|-----END (?:CMS|PKCS7)-----/g, '').replace(/\s/g, '');
  if (!encoded || !/^[A-Za-z0-9+/]+={0,2}$/.test(encoded)) throw new Error(tr("NCALayer не вернул CMS в формате Base64."));
  // Validate the encoding before sending the result to the local inspection API.
  atob(encoded);
  return encoded;
}

export function signCms(data: string, language: 'RU' | 'KZ' | 'EN', signal: AbortSignal, testChain: string[], testTsaUrl: string | null): Promise<string> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new Error(tr("Операция отменена.")));
      return;
    }
    const socket = new WebSocket(NCALAYER_URL);
    let settled = false;
    let timer = window.setTimeout(() => finish(undefined, new Error(CONNECTION_ERROR)), 8000);

    function finish(value?: string, error?: Error) {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      signal.removeEventListener('abort', cancel);
      socket.close();
      if (error) reject(error);
      else resolve(value!);
    }

    function cancel() {
      finish(undefined, new Error(tr("Операция отменена.")));
    }
    signal.addEventListener('abort', cancel, { once: true });
    socket.onopen = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => finish(undefined, new Error(tr("NCALayer не ответил. Повторите попытку."))), 240000);
      socket.send(JSON.stringify({
        module: 'kz.gov.pki.knca.basics',
        method: 'sign',
        args: {
          format: 'cms',
          data,
          signingParams: { decode: true, encapsulate: true, digested: false, tsaProfile: testTsaUrl ? { tsaURL: testTsaUrl, hashAlgorithm: 'HASH_SHA256', tsaPolicy: 'TSA_RSA' } : {} },
          signerParams: { extKeyUsageOids: ['1.3.6.1.5.5.7.3.4'], ...(testChain.length ? { chain: testChain } : {}) },
          locale: language === 'KZ' ? 'kk' : 'ru',
        },
      }));
    };
    socket.onmessage = event => {
      try {
        const response = JSON.parse(event.data);
        // The service may first send connection information rather than a method result.
        if (response.status === false) {
          finish(undefined, new Error(tr("NCALayer завершил операцию с кодом {0}.", [String(response.code ?? tr("ошибка"))])));
        } else if (response.status === true && response.body?.result !== undefined) {
          finish(cmsBase64(response.body.result));
        }
      } catch {
        finish(undefined, new Error(tr("Не удалось обработать ответ NCALayer.")));
      }
    };
    socket.onerror = () => finish(undefined, new Error(CONNECTION_ERROR));
    socket.onclose = () => finish(undefined, new Error(tr("NCALayer закрыл соединение.")));
  });
}

export function base64Bytes(encoded: string): Uint8Array {
  return Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
}

export async function sha256Hex(encoded: string): Promise<string> {
  const bytes = base64Bytes(encoded);
  const digest = await crypto.subtle.digest('SHA-256', bytes.buffer as ArrayBuffer);
  return Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('');
}

export function downloadBase64(encoded: string, filename: string, mimeType: string) {
  const bytes = base64Bytes(encoded);
  const url = URL.createObjectURL(new Blob([bytes.buffer as ArrayBuffer], { type: mimeType }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
