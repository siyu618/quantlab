import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { I18nProvider } from '../i18n';
import { AppStateProvider } from '../state/AppState';
import { Markdown, sanitizeAssistantMarkdown } from './Markdown';
import { ErrorBubble, PlanCard, ToolCallCard, contextsEquivalent, quickPromptsFor } from './AssistantChat';
import { localizeStrategyIds, strategyDisplayName } from '../lib/strategies';

const t = (k: string) => k;

describe('Markdown renderer (safe, no raw HTML)', () => {
  it('renders headings, tables, code blocks, lists, links and KaTeX', () => {
    const md = [
      '# Title',
      '',
      'Paragraph with **bold**, *italic*, `inline` and $E=mc^2$.',
      '',
      '| A | B |',
      '| --- | --- |',
      '| 1 | 2 |',
      '',
      '- item one',
      '- item two',
      '',
      '```json',
      '{"a": 1}',
      '```',
      '',
      'See [factor](/alpha-library/factors/volatility_20) and [external](https://example.com/x).',
      '',
      '$$\\frac{a}{b}$$',
    ].join('\n');
    const { container } = render(<MemoryRouter><Markdown content={md} /></MemoryRouter>);
    expect(screen.getByText('Title')).toBeInTheDocument();
    expect(container.querySelector('.katex')).toBeTruthy();
    expect(container.querySelector('table')).toBeTruthy();
    expect(container.querySelector('pre.md-code')?.textContent).toContain('"a": 1');
    expect(screen.getByText('item one')).toBeInTheDocument();
    const factorLink = container.querySelector('a[href="/alpha-library/factors/volatility_20"]');
    expect(factorLink).toBeTruthy();
    const ext = container.querySelector('a[href="https://example.com/x"]');
    expect(ext?.getAttribute('rel')).toContain('noopener');
  });

  it('never injects raw HTML or unsafe URLs', () => {
    const { container } = render(<Markdown content={'<script>alert(1)</script> [x](javascript:alert(1))'} />);
    expect(container.querySelector('script')).toBeNull();
    expect(container.textContent).toContain('<script>alert(1)</script>');
    const links = Array.from(container.querySelectorAll('a'));
    expect(links.some((a) => (a.getAttribute('href') || '').includes('javascript:'))).toBe(false);
  });
});

describe('Research plan card', () => {
  it('executes, modifies and cancels and requires explicit over-budget acknowledgment', async () => {
    const onApprove = vi.fn().mockResolvedValue(undefined);
    const plan = {
      title: '回测计划', hypothesis: 'H1', data_range: '2024-01-01 .. 2024-03-31', factors: ['vol_20', 'max_lottery_21'],
      n_experiments: 2, controls: 'none', research_stage: 'EXPLORATORY',
      estimate: { within_budget: false, estimated_runtime_minutes: 3, estimated_memory_gb: 2, cost_model: { backtest_cost: 'local CPU' } },
      limitations: ['EXPLORATORY only'], spec_yaml: 'apiVersion: quantlab/v2', validation: { valid: true }, compilation: { plan_hash: 'abc123' },
    };
    render(<PlanCard plan={plan} status="WAITING_FOR_USER" t={t} onApprove={onApprove} />);
    const exec = screen.getByTestId('plan-execute') as HTMLButtonElement;
    expect(exec.disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox'));
    expect(exec.disabled).toBe(false);
    fireEvent.click(exec);
    await waitFor(() => expect(onApprove).toHaveBeenCalledWith('EXECUTE', true));
    await waitFor(() => expect((screen.getByTestId('plan-modify') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId('plan-modify'));
    await waitFor(() => expect(onApprove).toHaveBeenCalledWith('MODIFY', false));
    await waitFor(() => expect((screen.getByTestId('plan-cancel') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId('plan-cancel'));
    await waitFor(() => expect(onApprove).toHaveBeenCalledWith('CANCEL', false));
  });

  it('hides action buttons once decided', () => {
    render(<PlanCard plan={{ title: 'p', estimate: { within_budget: true } }} status="DECIDED" decided="EXECUTE" t={t} onApprove={vi.fn()} />);
    expect(screen.queryByTestId('plan-execute')).toBeNull();
  });
});

describe('Tool call card', () => {
  it('collapses summary and expands arguments/result', () => {
    render(<ToolCallCard t={t} call={{ tool_call_id: 'tc1', tool_name: 'get_account_summary', status: 'OK', summary: 'summary text', arguments: { include_fees: true }, result: { data: { total: 1 } }, duration_ms: 12 }} />);
    expect(screen.getByText('get_account_summary')).toBeInTheDocument();
    expect(screen.queryByText(/"include_fees": true/)).toBeNull();
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText(/"include_fees": true/)).toBeInTheDocument();
  });
});


describe('visual review regressions', () => {
  it('context equivalence ignores default filter differences and warns only on type/entity change', () => {
    const t = (k: string) => k;
    expect(contextsEquivalent({ context_type: 'Overview', filters: { range: '3M' } }, { context_type: 'Overview', filter_snapshot: {} })).toBe(true);
    expect(contextsEquivalent({ context_type: 'Forward', filters: { tab: 'overview' } }, { context_type: 'Forward', filter_snapshot: {} })).toBe(true);
    expect(contextsEquivalent({ context_type: 'Account', entity_id: 'P001' }, { context_type: 'Account', entity_id: 'P001', filter_snapshot: {} })).toBe(true);
    expect(contextsEquivalent({ context_type: 'Account', entity_id: 'P001' }, { context_type: 'Account', entity_id: 'P002' })).toBe(false);
    expect(contextsEquivalent({ context_type: 'Overview' }, { context_type: 'Account', entity_id: 'P001' })).toBe(false);
    expect(contextsEquivalent({ context_type: 'Pipeline' }, { context_type: 'Account', entity_id: 'D001' })).toBe(false);
    expect(quickPromptsFor('/papers', t)[0]).toBe('assistant.qpPaper');
    expect(quickPromptsFor('/papers/amihud_2002', t)[0]).toBe('assistant.qpPaper');
    expect(quickPromptsFor('/papers', t)).not.toContain('assistant.qpAccount');
    expect(quickPromptsFor('/paper', t)[0]).toBe('assistant.qpAccount');
    expect(quickPromptsFor('/paper/accounts/P001', t)[0]).toBe('assistant.qpAccount');
    expect(quickPromptsFor('/alpha-library/factors/x', t)[0]).toBe('assistant.qpFactorCompare');
    expect(quickPromptsFor('/', t)[0]).toBe('assistant.qpPnl');
  });

  it('Chinese/English strategy business names and markdown localization', () => {
    expect(strategyDisplayName('low_amount_top30', 'zh')).toBe('低成交额 Top30');
    expect(strategyDisplayName('low_amount_top30', 'en')).toBe('Low Amount Top30');
    expect(strategyDisplayName('unknown_custom', 'zh')).toBe('unknown_custom');
    expect(localizeStrategyIds('| low_amount_top30 | -1.05% |', 'zh')).toBe('| 低成交额 Top30 | -1.05% |');
    expect(localizeStrategyIds('min_float_market_cap_top30 and low_volatility_top30', 'en')).toBe('Min Float Cap Top30 and Low Volatility Top30');
  });

  it('DSML/XML pseudo-tool markup is stripped defensively and tc_ citations are clickable buttons', () => {
    const raw = '<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="get_research_details">\n<｜｜DSML｜｜ parameter name="study_id" string="true">study_001_low_amount_v2</｜｜DSML｜｜ parameter>\n</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>';
    const san = sanitizeAssistantMarkdown(raw);
    expect(san.hidden).toBe(true);
    expect(san.text).not.toContain('DSML');
    const { container } = render(<MemoryRouter><AppStateProvider><I18nProvider><Markdown content={raw} /></I18nProvider></AppStateProvider></MemoryRouter>);
    expect(container.textContent).not.toContain('DSML');
    expect(container.querySelector('[data-testid="unparsed-tool-hidden"]')).toBeTruthy();
    // unpaired closing DSML tag with full-width bars (legacy session edge case)
    const stray = '</｜｜DSML｜｜ calls>';
    const san2 = sanitizeAssistantMarkdown(stray);
    expect(san2.hidden).toBe(true);
    expect(san2.text).not.toContain('DSML');
    expect(san2.text).not.toContain('｜');
    const { container: cStray } = render(<MemoryRouter><AppStateProvider><I18nProvider><Markdown content={`Answer text\n${stray}`} /></I18nProvider></AppStateProvider></MemoryRouter>);
    expect(cStray.textContent).toContain('Answer text');
    expect(cStray.textContent).not.toContain('DSML');
    expect(cStray.querySelector('[data-testid="unparsed-tool-hidden"]')).toBeTruthy();
    // mixed answer + citation tc_
    const { container: c2 } = render(<MemoryRouter><AppStateProvider><I18nProvider><Markdown content={'Answer text with tc_40a5f50d27eb46 citation.'} /></I18nProvider></AppStateProvider></MemoryRouter>);
    const btn = c2.querySelector('button[title="tool_call_id: tc_40a5f50d27eb46"]');
    expect(btn).toBeTruthy();
    expect(btn?.textContent).toBe('tc_40a5f50d27eb46');
  });

  it('ErrorBubble shows a concise localized summary and hides raw detail behind disclosure', () => {
    const t = (k: string) => k;
    render(<ErrorBubble content={'EMPTY_RESULT raw stderr {"model":"deepseek"} /secret'} meta={{ error_code: 'EMPTY_RESULT', error_detail: 'raw stderr detail' }} t={t} onRetry={vi.fn()} canRetry />);
    expect(screen.getByTestId('assistant-error-message')).toBeInTheDocument();
    expect(screen.getByText('assistant.errEmptyResult')).toBeInTheDocument();
    expect(screen.getByText('assistant.errorDetails')).toBeInTheDocument();
    expect(screen.queryByText(/raw stderr detail/)).not.toBeVisible();
  });

  it('markdown tables use a horizontally scrollable nowrap wrapper class', () => {
    const { container } = render(<MemoryRouter><AppStateProvider><I18nProvider><Markdown content={'| Account | Strategy | PnL |\n|---|---|---:|\n| P002 | min_float_market_cap_top30 | -16,159.46 |'} /></I18nProvider></AppStateProvider></MemoryRouter>);
    expect(container.querySelector('.md-table-wrap table.md-table')).toBeTruthy();
    expect(container.textContent).toContain('最小流通市值 Top30');
  });
});
