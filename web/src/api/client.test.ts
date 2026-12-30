import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiGet, buildUrl, configureMode } from './client';

describe('api client', () => {
  beforeEach(() => {
    configureMode('FORWARD_PAPER', '60d');
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });
  it('builds urls skipping null/empty params', () => {
    expect(buildUrl('/positions', { account_id: 'P001', q: null, offset: 0, limit: 50, empty: '' })).toBe('/api/v1/positions?account_id=P001&offset=0&limit=50');
  });
  it('sends mode headers and replay window only for replay', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    await apiGet('/overview', { range: '3M' });
    let headers = (fetchMock.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers['X-QuantLab-Mode']).toBe('FORWARD_PAPER');
    expect(headers['X-QuantLab-Replay-Window']).toBeUndefined();
    configureMode('HISTORICAL_REPLAY', '250d');
    await apiGet('/overview');
    headers = (fetchMock.mock.calls[1][1] as RequestInit).headers as Record<string, string>;
    expect(headers['X-QuantLab-Mode']).toBe('HISTORICAL_REPLAY');
    expect(headers['X-QuantLab-Replay-Window']).toBe('250d');
  });
  it('throws structured ApiError from error envelope', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'account_not_found', message: 'account not found', detail: { id: 'X' }, status: 404 }, status: 404 }), { status: 404 })));
    await expect(apiGet('/accounts/X')).rejects.toMatchObject({ status: 404, code: 'account_not_found', message: 'account not found' });
    try {
      await apiGet('/accounts/X');
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError);
    }
  });
  it('only exposes GET (no write helper exported)', async () => {
    const mod = await import('./client');
    expect(Object.keys(mod).filter((k) => /post|put|patch|delete/i.test(k))).toEqual([]);
  });
});
