import { Bell, Check, CheckCheck } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useI18n } from '../i18n';
import { fmtDateTime } from '../lib/format';
import { useAssistant } from '../state/AssistantState';
import { Badge } from './ui';

export function NotificationsBell() {
  const t = useI18n().t;
  const a = useAssistant();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<'all' | 'unread'>('all');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('mousedown', onClick);
    window.addEventListener('keydown', onKey);
    return () => { window.removeEventListener('mousedown', onClick); window.removeEventListener('keydown', onKey); };
  }, [open]);

  const items = (a.notifications || []).filter((n: any) => (filter === 'unread' ? (!n.read && !n.resolved) : true));

  const clickItem = async (n: any) => {
    if (!n.read && !n.system) await a.markNotificationRead(n.notification_id);
    setOpen(false);
    if (n.action_url) navigate(n.action_url);
    else if (n.job_id) navigate(`/jobs/${n.job_id}`);
    else if (n.session_id) navigate(`/assistant?session_id=${n.session_id}`);
  };

  const typeLabel = (type: string) => {
    const key = `notif.types.${type}`;
    const label = t(key);
    return label === key ? type : label;
  };

  return (
    <div className="relative" ref={ref}>
      <button type="button" className="btn btn-ghost btn-sm !px-1.5 relative" title={t('notif.title')} aria-label={t('notif.title')} onClick={() => { setOpen((v) => !v); a.refreshNotifications(); }} data-testid="notifications-bell">
        <Bell size={15} />
        {a.unreadCount > 0 && (
          <span className={`absolute -top-1 -right-1 min-w-[15px] h-[15px] rounded-full text-[9px] leading-[15px] text-center px-0.5 ${a.unreadActionCount > 0 ? 'bg-warn text-white' : 'bg-brand text-white'}`} data-testid="notifications-unread">{a.unreadCount > 99 ? '99+' : a.unreadCount}</span>
        )}
      </button>
      {open && (
        <div className="notif-panel-mobile absolute right-0 mt-1 w-[340px] max-w-[calc(100vw-16px)] rounded-md border border-border bg-surface shadow-lg z-50" data-testid="notifications-panel">
          <div className="flex items-center gap-2 px-3 py-2 border-b border-border">
            <span className="text-[12.5px] font-semibold flex-1">{t('notif.title')}</span>
            <div className="flex rounded border border-border overflow-hidden text-[11px]">
              <button type="button" className={`px-2 py-0.5 ${filter === 'all' ? 'bg-brandweak text-brand' : 'text-muted'}`} onClick={() => setFilter('all')}>{t('notif.all')}</button>
              <button type="button" className={`px-2 py-0.5 ${filter === 'unread' ? 'bg-brandweak text-brand' : 'text-muted'}`} onClick={() => setFilter('unread')}>{t('notif.unread')} ({a.unreadCount})</button>
            </div>
            <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[11px]" onClick={() => a.markAllNotificationsRead()} title={t('notif.markAll')}><CheckCheck size={12} /> {t('notif.markAll')}</button>
          </div>
          <div className="max-h-[360px] overflow-y-auto">
            {items.length === 0 && <div className="p-5 text-center text-[12px] text-muted">{t('notif.empty')}</div>}
            {items.map((n: any) => {
              const resolved = Boolean(n.resolved);
              const typeVariant = resolved ? 'neutral' : (n.type.includes('FAILED') || n.type === 'TASK_FAILED' ? 'danger' : n.type === 'USER_INPUT_REQUIRED' ? 'warn' : n.type === 'RESEARCH_COMPLETED' ? 'ok' : 'blue');
              const typeText = resolved && n.type === 'USER_INPUT_REQUIRED' ? t('notif.planConfirmation') : typeLabel(n.type);
              return (
              <div key={n.notification_id} className={`px-3 py-2 border-b border-border/60 hover:bg-surface2 cursor-pointer ${n.requires_action && !n.read && !n.resolved ? 'border-l-2 border-l-warn bg-warn/5' : ''}`} onClick={() => clickItem(n)} data-testid="notification-item">
                <div className="flex items-center gap-1.5">
                  <Badge variant={typeVariant}>{typeText}</Badge>
                  {n.system && <Badge variant="blue">{t('notif.system')}</Badge>}
                  {resolved && <Badge variant="neutral">{t('notif.resolved')}</Badge>}
                  {n.requires_action && !n.read && !n.resolved && <Badge variant="warn">{t('notif.action')}</Badge>}
                  {!n.read && !resolved && <span className="w-1.5 h-1.5 rounded-full bg-brand" aria-label="unread" />}
                  <div className="flex-1" />
                  <span className="text-[10px] text-muted mono">{fmtDateTime(n.created_at).slice(5, 16)}</span>
                </div>
                <div className={`text-[12px] mt-1 ${(n.read || resolved) ? 'text-muted' : 'font-medium'}`}>{n.title}</div>
                {n.body && <div className="text-[11px] text-muted mt-0.5 line-clamp-2">{n.body}</div>}
                <div className="flex justify-end gap-1 mt-1">
                  {!n.read && !resolved && <button type="button" className="btn btn-ghost btn-sm !h-5 !px-1 text-[10.5px]" onClick={(e) => { e.stopPropagation(); a.markNotificationRead(n.notification_id); }}><Check size={10} /> {t('notif.markRead')}</button>}
                </div>
              </div>
              );
            })}
          </div>
          <div className="px-3 py-1.5 text-[10px] text-muted border-t border-border">{t('notif.inAppOnly')}</div>
        </div>
      )}
    </div>
  );
}
