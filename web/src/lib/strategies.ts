import type { Lang } from '../state/AppState';

/** Central strategy display-name registry: Chinese business names by default, English in en UI. */
export const STRATEGY_NAMES: Record<string, { zh: string; en: string }> = {
  low_amount_top30: { zh: '低成交额 Top30', en: 'Low Amount Top30' },
  min_float_market_cap_top30: { zh: '最小流通市值 Top30', en: 'Min Float Cap Top30' },
  low_volatility_top30: { zh: '低波动 Top30', en: 'Low Volatility Top30' },
  ivol_proxy_top30: { zh: 'IVOL 代理 Top30', en: 'IVOL Proxy Top30' },
  max_lottery_low_top30: { zh: 'MAX 低彩票 Top30', en: 'Low MAX Top30' },
  reversal20_negative_control: { zh: '20 日反转（负向对照）', en: '20d Reversal (Neg. Control)' },
  random_top30_seed20260101: { zh: '随机基准 Top30', en: 'Random Top30' },
  theoretical_ew_market: { zh: '理论等权市场', en: 'Theoretical EW Market' },
  csi500_index: { zh: '中证500指数', en: 'CSI 500 Index' },
  demo_momentum_top10: { zh: '动量 Top10（演示）', en: 'Momentum Top10 (DEMO)' },
  demo_low_vol_top10: { zh: '低波动 Top10（演示）', en: 'Low Vol Top10 (DEMO)' },
};

export function strategyDisplayName(id: unknown, lang: Lang = 'zh'): string {
  const key = String(id ?? '');
  const row = STRATEGY_NAMES[key];
  if (!row) return key || '—';
  return lang === 'en' ? row.en : row.zh;
}

export function strategyLabel(id: unknown, lang: Lang = 'zh'): string {
  const key = String(id ?? '');
  const name = strategyDisplayName(key, lang);
  return name === key ? key : `${name} · ${key}`;
}

const STRATEGY_IDS = Object.keys(STRATEGY_NAMES).sort((a, b) => b.length - a.length);
const STRATEGY_RE = new RegExp(`\\b(${STRATEGY_IDS.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})\\b`, 'g');

/** Replace known strategy identifiers in prose/markdown text with the localized business name. */
export function localizeStrategyIds(text: string, lang: Lang = 'zh'): string {
  if (!text) return text;
  return text.replace(STRATEGY_RE, (m) => strategyDisplayName(m, lang));
}

export function contextDisplayName(ctx: any, lang: Lang = 'zh'): string {
  if (!ctx) return '';
  const summary = ctx.summary || {};
  if (ctx.context_type === 'Account' && ctx.entity_id && summary.strategy_id) {
    return lang === 'en'
      ? `Account ${ctx.entity_id} · ${strategyDisplayName(summary.strategy_id, 'en')}`
      : `账户 ${ctx.entity_id} · ${strategyDisplayName(summary.strategy_id, 'zh')}`;
  }
  return String(ctx.display_name || ctx.context_type || '');
}
