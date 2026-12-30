import { describe, expect, it } from 'vitest';
import { deriveFreshness } from './freshness';

describe('topbar freshness mapping', () => {
  it('only shows fresh when overall is HEALTHY and data section is HEALTHY', () => {
    expect(deriveFreshness('HEALTHY', 'HEALTHY').key).toBe('fresh');
    expect(deriveFreshness('HEALTHY', 'UNKNOWN').key).toBe('unknown');
    expect(deriveFreshness('HEALTHY', undefined).key).toBe('unknown');
    expect(deriveFreshness('READY', 'HEALTHY').key).toBe('fresh');
  });
  it('shows waiting for WAITING/WAITING_FOR_DATA/WAITING_FOR_PROVIDER', () => {
    expect(deriveFreshness('WAITING', 'WAITING').key).toBe('waiting');
    expect(deriveFreshness('WAITING', 'HEALTHY').key).toBe('waiting');
    expect(deriveFreshness('HEALTHY', 'WAITING').key).toBe('waiting');
    expect(deriveFreshness('WAITING_FOR_DATA', 'HEALTHY').key).toBe('waiting');
    expect(deriveFreshness('WAITING_FOR_PROVIDER', 'HEALTHY').key).toBe('waiting');
  });
  it('shows degraded for DEGRADED/PARTIAL/STALE and failure for FAILED/BLOCKED', () => {
    expect(deriveFreshness('DEGRADED', 'HEALTHY').key).toBe('degraded');
    expect(deriveFreshness('HEALTHY', 'PARTIAL').key).toBe('degraded');
    expect(deriveFreshness('STALE', 'HEALTHY').key).toBe('degraded');
    expect(deriveFreshness('FAILED', 'HEALTHY').key).toBe('failed');
    expect(deriveFreshness('HEALTHY', 'FAILED').key).toBe('failed');
    expect(deriveFreshness('BLOCKED', 'HEALTHY').key).toBe('blocked');
    expect(deriveFreshness(null, undefined).key).toBe('unknown');
    expect(deriveFreshness('SOMETHING_NEW', 'HEALTHY').key).toBe('unknown');
  });
});
