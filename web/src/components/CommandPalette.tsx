import { useQuery } from '@tanstack/react-query';
import clsx from 'clsx';
import { BookOpenText, Database, FlaskConical, GitCompareArrows, LayoutDashboard, Search, Sigma, SquareTerminal, Wallet, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useDebounced } from '../api/hooks';
import { apiGet } from '../api/client';
import { useT } from '../i18n';
import { useAppState } from '../state/AppState';
import { EmptyState, Spinner } from './ui';

interface SearchItem { id: string; title: string; subtitle?: string; link: string; badge?: string }
interface SearchGroup { type: string; label: string; items: SearchItem[]; total: number }

const GROUP_KEY: Record<string, string> = {
  account: 'accounts', factor: 'factors', alpha: 'alphas', study: 'studies', hypothesis: 'hypotheses', gap: 'gaps',
  experiment: 'experiments', paper: 'papers', dataset: 'datasets', stock: 'stocks', task: 'tasks',
};

const TYPE_ICON: Record<string, any> = {
  account: Wallet, factor: Sigma, alpha: Sigma, study: FlaskConical, hypothesis: FlaskConical, gap: FlaskConical,
  experiment: GitCompareArrows, paper: BookOpenText, dataset: Database, stock: Database, task: SquareTerminal,
};

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  const navigate = useNavigate();
  const { mode, replayWindow } = useAppState();
  const [q, setQ] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const debounced = useDebounced(q.trim(), 220);

  useEffect(() => {
    if (open) {
      setQ('');
      setActive(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const { data, isFetching, error } = useQuery<{ groups: SearchGroup[]; total: number }>({
    queryKey: ['search', mode, mode === 'HISTORICAL_REPLAY' ? replayWindow : '', debounced],
    queryFn: ({ signal }) => apiGet('/search', { q: debounced, limit: 6 }, { signal, modeOverride: { mode, replayWindow } }),
    enabled: open && debounced.length > 0,
    staleTime: 5000,
  });

  const flat = useMemo(() => {
    const out: { group: SearchGroup; item: SearchItem }[] = [];
    (data?.groups || []).forEach((g) => g.items.forEach((item) => out.push({ group: g, item })));
    return out;
  }, [data]);

  useEffect(() => { setActive(0); }, [debounced, data]);

  const go = (item: SearchItem) => {
    onClose();
    navigate(item.link);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(flat.length - 1, a + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === 'Enter' && flat[active]) { e.preventDefault(); go(flat[active].item); }
    else if (e.key === 'Escape') { e.preventDefault(); onClose(); }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center pt-[10vh] px-4" role="dialog" aria-modal="true" aria-label={t('palette.title')}>
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative w-full max-w-[680px] bg-surface border border-border rounded-lg shadow-2xl overflow-hidden" onKeyDown={onKeyDown}>
        <div className="flex items-center gap-2 px-3.5 h-12 border-b border-border">
          <Search size={16} className="text-muted shrink-0" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={t('palette.placeholder')}
            className="flex-1 bg-transparent outline-none text-[13.5px] text-ink placeholder:text-muted"
            aria-label={t('palette.title')}
          />
          {isFetching && <Spinner className="text-muted" />}
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label={t('common.close')}><X size={15} /></button>
        </div>
        <div className="max-h-[56vh] overflow-y-auto">
          {!debounced ? (
            <EmptyState title={t('palette.noQuery')} hint={t('palette.hint')} icon={<Search size={20} />} />
          ) : error ? (
            <EmptyState title={t('common.error')} hint={(error as Error).message} />
          ) : !data ? (
            <div className="flex items-center justify-center py-10 text-muted gap-2 text-[12.5px]"><Spinner /> {t('palette.searching')}</div>
          ) : flat.length === 0 ? (
            <EmptyState title={t('palette.noResults')} hint={debounced} icon={<Search size={20} />} />
          ) : (
            <div className="py-1.5">
              {data.groups.map((g) => {
                const Icon = TYPE_ICON[g.type] || LayoutDashboard;
                return (
                  <div key={g.type} className="mb-1">
                    <div className="px-3.5 pt-1.5 pb-1 text-[10.5px] uppercase tracking-wider text-muted font-semibold flex items-center justify-between">
                      <span>{GROUP_KEY[g.type] ? t(`palette.groups.${GROUP_KEY[g.type]}`) : g.label}</span>
                      <span className="mono">{g.total}</span>
                    </div>
                    {g.items.map((item) => {
                      const idx = flat.findIndex((f) => f.item === item);
                      return (
                        <button
                          key={`${g.type}-${item.id}`}
                          type="button"
                          onMouseEnter={() => setActive(idx)}
                          onClick={() => go(item)}
                          className={clsx('w-full flex items-center gap-2.5 px-3.5 py-1.5 text-left hover:bg-surface2', idx === active && 'bg-surface2')}
                        >
                          <Icon size={14} className="text-muted shrink-0" />
                          <span className="min-w-0 flex-1">
                            <span className="block text-[12.5px] text-ink truncate">{item.title}</span>
                            {item.subtitle && <span className="block text-[11px] text-muted truncate">{item.subtitle}</span>}
                          </span>
                          {item.badge && <span className="badge badge-neutral text-[10px] shrink-0">{item.badge}</span>}
                        </button>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          )}
        </div>
        <div className="border-t border-border px-3.5 py-2 flex items-center justify-between text-[11px] text-muted">
          <span>{t('palette.hint')}</span>
          {data && debounced && <span>{t('palette.resultCount', { n: data.total })}</span>}
        </div>
      </div>
    </div>
  );
}
