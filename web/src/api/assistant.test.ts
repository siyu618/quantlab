import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { openSessionEvents } from './assistant';

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  url: string;
  closed = false;
  onmessage: ((e: any) => void) | null = null;
  onerror: ((e: any) => void) | null = null;
  listeners: Record<string, ((e: any) => void)[]> = {};
  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, fn: (e: any) => void) {
    (this.listeners[type] ||= []).push(fn);
  }
  close() { this.closed = true; }
  emit(type: string, data: any) {
    const e = { data: JSON.stringify(data), type };
    if (type === 'message' && this.onmessage) this.onmessage(e);
    for (const fn of this.listeners[type] || []) fn(e);
    if (type !== 'message' && this.onmessage) this.onmessage(e);
  }
  fail() { this.onerror?.({}); }
}

describe('openSessionEvents (SSE replay/dedupe/reconnect)', () => {
  beforeEach(() => {
    FakeEventSource.instances = [];
    (globalThis as any).EventSource = FakeEventSource;
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('resumes from last_event_id and dedupes by sequence and event_id across reconnects', () => {
    const received: any[] = [];
    const handle = openSessionEvents('ses_1', 5, (e) => received.push(e));
    expect(FakeEventSource.instances).toHaveLength(1);
    const es1 = FakeEventSource.instances[0];
    expect(es1.url).toContain('last_event_id=5');

    es1.emit('agent_delta', { sequence: 5, event_id: 'e5', event_type: 'agent_delta', payload: { delta: 'old' } });
    es1.emit('agent_delta', { sequence: 6, event_id: 'e6', event_type: 'agent_delta', payload: { delta: 'A' } });
    // duplicate sequence 6 (e.g., replay after resubscribe) -> ignored
    es1.emit('agent_delta', { sequence: 6, event_id: 'e6', event_type: 'agent_delta', payload: { delta: 'A' } });
    // same event_id with a different sequence -> ignored
    es1.emit('agent_delta', { sequence: 99, event_id: 'e6', event_type: 'agent_delta', payload: { delta: 'dup-id' } });
    expect(received.map((e) => e.sequence)).toEqual([6]);

    // connection error -> scheduled reconnect using the LAST delivered sequence (6), not 0
    es1.fail();
    expect(es1.closed).toBe(true);
    vi.advanceTimersByTime(1600);
    expect(FakeEventSource.instances).toHaveLength(2);
    const es2 = FakeEventSource.instances[1];
    expect(es2.url).toContain('last_event_id=6');
    es2.emit('agent_delta', { sequence: 6, event_id: 'e6', event_type: 'agent_delta', payload: { delta: 'A' } });
    es2.emit('agent_delta', { sequence: 7, event_id: 'e7', event_type: 'agent_delta', payload: { delta: 'B' } });
    expect(received.map((e) => e.sequence)).toEqual([6, 7]);
    expect(received.map((e) => e.payload.delta)).toEqual(['A', 'B']);

    // stream_end without sequence is ignored
    es2.emit('stream_end', { ok: true });
    expect(received).toHaveLength(2);

    handle.close();
    expect(es2.closed).toBe(true);
  });
});
