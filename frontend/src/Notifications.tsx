import { tr, getLanguage, localeTag } from './i18n';
import { useEffect, useRef, useState } from 'react';
import { Bell, Check, CheckCheck, ExternalLink, X } from 'lucide-react';
import { api } from './api';

interface NotificationItem {
  id: string;
  observationId: string | null;
  reportId?: string | null;
  number: string;
  kind: string;
  title: string;
  message: string;
  createdAt: string;
  readAt: string | null;
  emailStatus: string;
}

interface NotificationsData {
  items: NotificationItem[];
  unread: number;
  outlookConfigured: boolean;
}

const emailLabels: Record<string, string> = {
  accepted: 'Письмо принято Outlook',
  queued: 'Письмо ожидает отправки',
  sending: 'Отправляется в Outlook',
  retry: 'Повторная попытка отправки',
  authorization_required: 'Требуется разрешение Microsoft',
  delivery_unknown: 'Статус отправки не подтверждён',
  rejected: 'Письмо отклонено',
  recipient_unavailable: 'Почта получателя недоступна',
};

export function Notifications({ userId, onOpen, onOpenReport }: { userId: string; onOpen: (id: string) => Promise<void>; onOpenReport: (id: string) => Promise<void> }) {
  const language = getLanguage();
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<NotificationsData>({ items: [], unread: 0, outlookConfigured: false });
  const [error, setError] = useState('');
  const wrapper = useRef<HTMLDivElement>(null);
  const load = async () => {
    try {
      setData(await api<NotificationsData>('/api/notifications?uiLanguage=' + language));
      setError('');
    } catch {
      setError(tr("Не удалось загрузить уведомления."));
    }
  };
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 15000);
    return () => window.clearInterval(timer);
  }, [userId, language]);
  useEffect(() => {
    if (!open) return;
    const handleClick = (event: MouseEvent) => {
      if (wrapper.current && !wrapper.current.contains(event.target as Node)) setOpen(false);
    };
    const handleKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKey);
    return () => { document.removeEventListener('mousedown', handleClick); document.removeEventListener('keydown', handleKey); };
  }, [open]);

  const markRead = async (id?: string) => {
    try {
      await api(id ? '/api/notifications/' + encodeURIComponent(id) + '/read' : '/api/notifications/read-all', 'POST');
      await load();
    } catch {
      setError(tr("Не удалось отметить уведомление."));
    }
  };
  const openItem = async (item: NotificationItem) => {
    if (!item.readAt) await markRead(item.id);
    try {
      if (item.reportId) await onOpenReport(item.reportId);
      else if (item.observationId) await onOpen(item.observationId);
      setOpen(false);
    } catch {
      setError(tr("Лист сейчас недоступен в вашем кабинете."));
    }
  };

  return <div className="notification-wrapper" ref={wrapper}>
    <button className={'icon-button notification-bell ' + (open ? 'active' : '')} aria-label={tr("Уведомления: ") + data.unread + tr(" непрочитанных")} aria-expanded={open} onClick={() => { setOpen(value => !value); if (!open) void load(); }}>
      <Bell size={22}/>{data.unread > 0 && <span className="notification-count">{data.unread > 99 ? '99+' : data.unread}</span>}
    </button>
    {open && <section className="notification-popover panel" aria-label={tr("Уведомления")}>
      <div className="notification-heading"><div><h3>{tr("Уведомления")}</h3><span>{data.unread ? data.unread + tr(" непрочитанных") : tr("Все прочитаны")}</span></div><button className="icon-button" aria-label={tr("Закрыть уведомления")} onClick={() => setOpen(false)}><X size={18}/></button></div>
      {!data.outlookConfigured && <div className="notification-mail-status">{tr("Outlook · отправка пока не настроена")}</div>}
      {data.unread > 0 && <button className="text-button notification-mark-all" onClick={() => void markRead()}><CheckCheck size={17}/> {tr("Прочитать все")}</button>}
      {error && <div className="notice error" role="alert">{tr(error)}</div>}
      <div className="notification-items">
        {data.items.length === 0 && <div className="notification-empty"><Bell size={29}/><strong>{tr("Пока уведомлений нет")}</strong><span>{tr("Здесь будут события по вашим листам.")}</span></div>}
        {data.items.map(item => <article className={'notification-item ' + (item.readAt ? '' : 'unread')} key={item.id}>
          <div className="notification-item-content"><strong>{item.title}</strong><p>{item.message}</p><time>{new Date(item.createdAt).toLocaleString(localeTag(), {day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'})}</time>
            {data.outlookConfigured && emailLabels[item.emailStatus] && <span className="notification-email">{tr(emailLabels[item.emailStatus])}</span>}
            {item.kind !== 'recalled' && (item.reportId || item.observationId) && <button className="text-button notification-open" onClick={() => void openItem(item)}>{item.reportId ? tr("Открыть отчёт") : tr("Открыть лист")} <ExternalLink size={13}/></button>}
          </div>
          {!item.readAt && <button className="icon-button notification-read" aria-label={tr("Отметить прочитанным")} onClick={() => void markRead(item.id)}><Check size={17}/></button>}
        </article>)}
      </div>
    </section>}
  </div>;
}
