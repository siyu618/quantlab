import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { Markdown } from './Markdown';
import { PlanCard, ToolCallCard } from './AssistantChat';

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
