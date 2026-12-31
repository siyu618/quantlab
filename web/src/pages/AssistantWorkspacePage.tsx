import { Bot, History, Plus, RefreshCw, Sparkles } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChatCore } from '../components/AssistantChat';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, Panel, StatusBadge } from '../components/ui';
import { useI18n } from '../i18n';
import { fmtDateTime } from '../lib/format';
import { useAssistant } from '../state/AssistantState';

export default function AssistantWorkspacePage() {
  const t = useI18n().t;
  const a = useAssistant();
  const navigate = useNavigate();
  const [showHistory, setShowHistory] = useState(true);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [renameText, setRenameText] = useState('');

  useEffect(() => { a.refreshSessions(); }, [a.refreshSessions]);

  return (
    <PageBody>
      <PageHeader
        title={t('assistant.workspaceTitle')}
        subtitle={t('assistant.workspaceSubtitle')}
        actions={(
          <div className="flex items-center gap-1.5">
            <Button size="sm" onClick={() => { a.newSession({}).then(() => undefined); }}><Plus size={13} /> {t('assistant.newChat')}</Button>
            <Button size="sm" variant="ghost" onClick={() => a.refreshSessions()}><RefreshCw size={13} /></Button>
            <Button size="sm" variant="ghost" onClick={() => navigate('/jobs')}><History size={13} /> {t('nav.jobs')}</Button>
          </div>
        )}
      />
      <div className="grid grid-cols-1 min-[1360px]:grid-cols-[238px_minmax(0,1fr)] 2xl:grid-cols-[260px_minmax(0,1fr)_260px] gap-3 min-h-[calc(100vh-190px)]">
        <Panel className="order-2 min-[1360px]:order-1 min-h-0 max-h-[220px] min-[1360px]:max-h-none min-[1360px]:min-h-[320px]" title={<><History size={14} /> {t('assistant.history')}</>} noPadding>
          <div className="h-full max-h-[180px] min-[1360px]:max-h-[calc(100vh-250px)] overflow-y-auto" data-testid="workspace-history">
            {a.sessions.length === 0 && <div className="p-4 text-[12px] text-muted">{t('assistant.noSessions')}</div>}
            {a.sessions.map((s: any) => (
              <div key={s.session_id} className={`px-3 py-2 border-b border-border/70 cursor-pointer hover:bg-surface2 ${s.session_id === a.currentSessionId ? 'bg-brandweak/60' : ''}`} onClick={() => { if (renaming !== s.session_id) a.selectSession(s.session_id); }}>
                <div className="flex items-center gap-1.5">
                  <div className="min-w-0 flex-1">
                    {renaming === s.session_id ? (
                      <input autoFocus className="input !h-6 !text-[11.5px] w-full" value={renameText} onChange={(e) => setRenameText(e.target.value)} onBlur={() => setRenaming(null)} onKeyDown={(e) => { if (e.key === 'Enter') { a.renameSession(s.session_id, renameText || s.title); setRenaming(null); } if (e.key === 'Escape') setRenaming(null); }} onClick={(e) => e.stopPropagation()} />
                    ) : <div className="text-[12.5px] font-medium truncate">{s.title}</div>}
                    <div className="text-[10.5px] text-muted truncate">{s.mode} · {s.agent_runtime} · {fmtDateTime(s.updated_at).slice(0, 16)}</div>
                  </div>
                  <StatusBadge status={s.status} />
                </div>
                {s.last_message_preview && <div className="text-[11px] text-muted mt-1 line-clamp-2">{s.last_message_preview}</div>}
              </div>
            ))}
          </div>
        </Panel>

        <Panel className="order-1 min-[1360px]:order-2 min-h-[460px] 2xl:min-h-0 !p-0 overflow-hidden min-w-0" noPadding>
          <div className="h-[calc(100dvh-210px)] min-h-[460px] 2xl:h-[calc(100vh-250px)]">
            <ChatCore variant="page" />
          </div>
        </Panel>

        <div className="order-3 hidden 2xl:block space-y-3 min-w-0">
          <Panel title={<><Sparkles size={14} /> {t('assistant.agentStatus')}</>}>
            <div className="space-y-2 p-3">
              {(a.agents || []).map((ag: any) => (
                <div key={ag.runtime_id} className="flex items-center justify-between gap-2 text-[11.5px]">
                  <div className="min-w-0">
                    <div className="font-medium truncate">{ag.label || ag.runtime_id}</div>
                    <div className="text-[10.5px] text-muted truncate">{ag.version || ag.reason || ''}</div>
                  </div>
                  <Badge variant={ag.available ? (ag.synthetic_demo_only ? 'warn' : 'ok') : 'neutral'}>{ag.available ? (ag.synthetic_demo_only ? 'MOCK' : 'AVAILABLE') : 'UNAVAILABLE'}</Badge>
                </div>
              ))}
              <div className="text-[10.5px] text-muted pt-1 border-t border-border">{t('assistant.mockHint')} · {t('assistant.toolsLabel')}: {a.toolsCount}</div>
            </div>
          </Panel>
          <Panel title={<><Bot size={14} /> {t('assistant.sessionInfo')}</>}>
            <div className="p-3 space-y-1.5 text-[11.5px]">
              <div className="flex justify-between gap-2"><span className="text-muted">{t('assistant.sessionTitleLabel')}</span><span className="font-medium truncate">{a.currentSession?.title || '—'}</span></div>
              <div className="flex justify-between gap-2"><span className="text-muted">Agent</span><span className="mono">{a.currentSession?.agent_runtime || '—'}</span></div>
              <div className="flex justify-between gap-2"><span className="text-muted">{t('common.mode')}</span><span className="mono">{a.currentSession?.mode || '—'}</span></div>
              <div className="flex justify-between gap-2"><span className="text-muted">{t('assistant.toolsUsed')}</span><span className="mono">{a.currentSession?.tool_calls?.length ?? 0}</span></div>
              <div className="flex justify-between gap-2"><span className="text-muted">tokens</span><span className="mono">{(a.currentSession?.total_input_tokens || 0) + (a.currentSession?.total_output_tokens || 0)}</span></div>
              {a.currentSession?.meta?.last_turn?.timings && (
                <div className="pt-1 border-t border-border text-[10.5px] text-muted space-y-0.5">
                  <div>{t('assistant.timings')}</div>
                  {(() => {
                    const tm = a.currentSession.meta.last_turn.timings || {};
                    return ['first_event_ms', 'first_visible_token_ms', 'first_tool_ms', 'end_to_end_ms', 'tool_count', 'resume_count', 'rounds'].filter((k) => tm[k] != null).map((k) => (
                      <div key={k} className="flex justify-between gap-2"><span className="truncate">{k}</span><span className="mono break-all">{String(tm[k])}</span></div>
                    ));
                  })()}
                </div>
              )}
            </div>
          </Panel>
          <Panel title={t('assistant.quickPrompts')}>
            <div className="p-3 text-[11.5px] text-muted space-y-1.5">
              <div>{t('assistant.composerHint')}</div>
              <div>{t('assistant.mockHint')}</div>
            </div>
          </Panel>
          {showHistory && <button type="button" className="hidden" onClick={() => setShowHistory(false)}>hide</button>}
        </div>
      </div>
    </PageBody>
  );
}
