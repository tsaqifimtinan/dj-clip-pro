// Run: npm test (Node type stripping; see renderRouting.test.ts)
import { afterEach, beforeEach, mock, test } from 'node:test';
import assert from 'node:assert/strict';
import {
  FLUSH_MS, MAX_BATCH, SETTING_KEY, _queued, flush, setTelemetryEnabled, track, trackClip, trackRunViewed,
} from '../src/shared/telemetry.ts';
import type { AnalyzeResponse, ViralClip } from '../src/types.ts';
import type { TelemetryEventInput } from '../src/shared/telemetryTypes.ts';

const RUN = 'r_2026-12-15T06-50-41Z_2505';
const ev = (): TelemetryEventInput => ({ type: 'run_viewed', run_id: RUN, set_id: 's', n_shown: 3 });

const store = new Map<string, string>();
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) },
});

let sent: { events: { event_id: string; type: string }[] }[] = [];
let respond: () => Promise<Response> = async () => new Response(null, { status: 202 });
const tick = () => new Promise(resolve => setImmediate(resolve));   // let a fire-and-forget flush() settle

beforeEach(async () => {
  store.clear();
  sent = [];
  respond = async () => new Response(null, { status: 202 });
  globalThis.fetch = (async (_url: unknown, init?: RequestInit) => {
    sent.push(JSON.parse(String(init?.body)));
    return respond();
  }) as typeof fetch;
  mock.timers.enable({ apis: ['setTimeout'] });
});

afterEach(async () => {
  mock.timers.reset();
  respond = async () => new Response(null, { status: 202 });
  await flush();   // leave the module queue empty for the next test
});

test('sends nothing until 20 events, then exactly one batch of 20', async () => {
  for (let i = 0; i < MAX_BATCH - 1; i++) track(ev());
  await tick();
  assert.equal(sent.length, 0);
  track(ev());
  await tick();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].events.length, MAX_BATCH);
  assert.equal(new Set(sent[0].events.map(e => e.event_id)).size, MAX_BATCH);
});

test('a partial batch is flushed by the timer after FLUSH_MS', async () => {
  track(ev());
  track(ev());
  mock.timers.tick(FLUSH_MS - 1);
  await tick();
  assert.equal(sent.length, 0);
  mock.timers.tick(1);
  await tick();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].events.length, 2);
});

test('5xx re-queues and retries the same events; the next send succeeds', async () => {
  respond = async () => new Response(null, { status: 503 });
  track(ev());
  await flush();
  assert.equal(_queued().length, 1);
  respond = async () => new Response(null, { status: 202 });
  mock.timers.tick(FLUSH_MS);
  await tick();
  assert.equal(sent.length, 2);
  assert.equal(sent[1].events[0].event_id, sent[0].events[0].event_id);   // same id: the server dedupes
  assert.equal(_queued().length, 0);
});

test('network errors re-queue too', async () => {
  respond = async () => { throw new TypeError('Failed to fetch'); };
  track(ev());
  await flush();
  assert.equal(_queued().length, 1);
});

test('4xx drops the batch and does not retry', async () => {
  respond = async () => new Response(null, { status: 403 });   // e.g. TELEMETRY_DISABLED
  track(ev());
  await flush();
  assert.equal(_queued().length, 0);
  mock.timers.tick(FLUSH_MS * 3);
  await tick();
  assert.equal(sent.length, 1);
});

test('no-op when the user turned it off; turning it off discards the queue', async () => {
  track(ev());
  setTelemetryEnabled(false);
  assert.equal(store.get(SETTING_KEY), 'off');
  assert.equal(_queued().length, 0);
  for (let i = 0; i < MAX_BATCH; i++) track(ev());
  mock.timers.tick(FLUSH_MS);
  await tick();
  assert.equal(sent.length, 0);
  assert.equal(_queued().length, 0);
});

test('helpers skip results without a run log and clips without a candidate', () => {
  const clip: ViralClip = { title: 'Drop', start_time: 10, end_time: 40, virality_score: 80, key_quotes: [], transcript: '' };
  const result = { video_id: 'v', clips: [clip] } as unknown as AnalyzeResponse;
  trackRunViewed(result);                                           // no run_id (transcript mode / logging off)
  trackClip({ ...result, run_id: RUN }, clip, 'clip_keep');          // manual clip: no cand_id
  assert.equal(_queued().length, 0);
  trackClip({ ...result, run_id: RUN }, { ...clip, cand_id: 7, rank: 2 }, 'clip_reject', { reason: 'boring' });
  const [e] = _queued() as unknown as { type: string; clip: { clip_id: string; rank: number }; reason: string }[];
  assert.deepEqual([e.type, e.clip.clip_id, e.clip.rank, e.reason], ['clip_reject', `${RUN}:7`, 2, 'boring']);
});

test('run_viewed: n_shown counts detector clips only, not manual ones', () => {
  const clip = (i: number, source?: 'manual'): ViralClip => ({
    title: `Clip ${i}`, start_time: i * 60, end_time: i * 60 + 30, virality_score: 50, key_quotes: [], transcript: '',
    ...(source ? { source } : { cand_id: i, rank: i + 1 }),
  });
  const clips = [...Array.from({ length: 10 }, (_, i) => clip(i)), ...Array.from({ length: 3 }, (_, i) => clip(20 + i, 'manual'))];
  trackRunViewed({ video_id: 'v', title: 'Set', duration: 3600, heatmap: [], summary: '', clips, run_id: RUN });
  const events = _queued() as unknown as { type: string; n_shown: number }[];
  assert.deepEqual(events.map(e => [e.type, e.n_shown]), [['run_viewed', 10]]);
});
