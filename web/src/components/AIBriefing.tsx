import { ArrowUpRight, Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { useI18n } from '../i18n';
import { DASH, fmtDate, fmtSignedMoney } from '../lib/format';
import { useAssistantOptional } from '../state/AssistantState';
import { Badge, Button } from './ui';

export function AIBriefing({ data }: { data: any }) {
  const t = useI18n().t;
  const a = useAssistantOptional();
  const navigate = useNavigate();
  const k = data?.kpis || {};
  const facts = [
    { label: t('common.latestTradingDay'), value: data?.latest_trading_day ? fmtDate(data.latest_trading_day) : DASH },
    { label: t('overview.totalAssets'), value: k?.total_assets_cny != null ? `¥${Number(k.total_assets_cny).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : DASH },
    { label: t('overview.todayPnl'), value: k?.today_pnl_cny != null ? fmtSignedMoney(k.today_pnl_cny) : DASH },
    { label: t('overview.activeStrategies'), value: k?.active_strategies ?? DASH },
    { label: t('overview.dataIssues') || 'data issues', value: (data?.data_issues || []).length },
    { label: t('overview.riskAlerts') || 'risk alerts', value: (data?.risk_alerts || []).length },
  ];

  const ask = (prompt: string) => {
    if (!a) return;
    a.openPanel();
    void a.sendMessage(prompt, { context_type: 'Overview', filters: { range: '3M' } });
  };

  return (
    <section className="panel border-brand/25 bg-gradient-to-r from-brandweak/50 to-surface p-3" data-testid="ai-briefing">
      <div className="flex items-start gap-3 flex-wrap">
        <div className="flex items-center gap-2 min-w-[180px]">
          <div className="w-8 h-8 rounded-md bg-brand/10 text-brand flex items-center justify-center shrink-0"><Sparkles size={16} /></div>
          <div>
            <div className="text-[13px] font-semibold flex items-center gap-1.5">{t('overview.aiBriefing')} <Badge variant="blue">AI</Badge></div>
            <div className="text-[11px] text-muted max-w-md">{t('overview.aiBriefingSubtitle')}</div>
          </div>
        </div>
        <div className="flex-1 min-w-[240px] grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-1.5">
          {facts.map((f) => (
            <div key={f.label} className="rounded border border-border bg-surface px-2 py-1">
              <div className="text-[10px] text-muted truncate">{f.label}</div>
              <div className="mono text-[12px] font-semibold truncate">{f.value}</div>
            </div>
          ))}
        </div>
        <div className="flex items-center gap-1.5 flex-wrap">
          <Button size="sm" variant="primary" onClick={() => { if (a) a.openPanel(); else navigate('/assistant'); }} data-testid="ai-open-btn"><Sparkles size={12} /> {t('overview.aiOpen')}</Button>
          <Button size="sm" variant="ghost" onClick={() => navigate('/assistant')}><ArrowUpRight size={12} /> {t('assistant.fullscreen')}</Button>
        </div>
      </div>
      <div className="mt-2.5 flex items-center gap-1.5 flex-wrap">
        <span className="text-[10.5px] text-muted">{t('assistant.quickPrompts')}:</span>
        <button type="button" className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] hover:border-brand/50 hover:text-brand" onClick={() => ask(t('assistant.qpPnl'))} disabled={!a} data-testid="ai-quick-pnl">{t('overview.aiAskPnl')}</button>
        <button type="button" className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] hover:border-brand/50 hover:text-brand" onClick={() => ask(t('assistant.qpForward'))} disabled={!a}>{t('overview.aiAskForward')}</button>
        <button type="button" className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] hover:border-brand/50 hover:text-brand" onClick={() => ask(t('assistant.qpHealth'))} disabled={!a}>{t('overview.aiAskHealth')}</button>
        <button type="button" className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] hover:border-brand/50 hover:text-brand" onClick={() => ask(t('assistant.qpDataQuality'))} disabled={!a}>{t('overview.aiAskData')}</button>
        <span className="text-[10px] text-muted ml-auto hidden xl:inline">{t('overview.aiLocalNote')}</span>
      </div>
    </section>
  );
}
