import { test, mock } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createMockFetch, refreshHistoryUrls, replayAnalysis, MAX_DELAY_MS, NOT_IN_DEMO } from '../src/demo/mockApi.ts';
import type { Recording } from '../src/demo/mockApi.ts';
import { DEMO_SETS } from '../src/demo/sets.ts';
import { sourceRoute } from '../src/utils/renderRouting.ts';

const ORIGIN = 'https://demo.test';
const result = {
  video_id: 'local_0123456789abcdef', title: 'Sét', duration: 600, heatmap: [], summary: '', source_type: 'local',
  video_url: '/api/local-media/local_0123456789abcdef', clips: [{ title: 'Drop', kind: 'drop' }],
} as unknown as Recording['result'];
const recording = (...delays: number[]): Recording => ({
  events: [
    ...delays.map((delayMs, i) => ({ delayMs, data: { step: i + 1, stage: `Stage ${i + 1}` } })),
    { delayMs: 10, data: { done: true, result } },
  ],
  result,
});
const parse = (sse: string) => sse.split('\n\n').filter(Boolean).map((l) => JSON.parse(l.slice('data: '.length)));
const settle = () => new Promise<void>((r) => setImmediate(r));

test('replay: every event in order as SSE, ending with done and a result that plays the static file', async () => {
  const res = replayAnalysis(recording(5, 0), 'set-01');
  assert.equal(res.headers.get('content-type'), 'text/event-stream');
  const events = parse(await res.text());
  assert.deepEqual(events.slice(0, 2), [{ step: 1, stage: 'Stage 1' }, { step: 2, stage: 'Stage 2' }]);
  assert.equal(events.length, 3);
  assert.equal(events[2].done, true);
  assert.equal(events[2].result.title, 'Sét');
  assert.equal(sourceRoute(events[2].result).playbackUrl, '/demo/set-01/set.mp4?v=2');
});

test('replay honors delayMs and caps a single delay at MAX_DELAY_MS', async () => {
  assert.equal(MAX_DELAY_MS, 1500);
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const reader = replayAnalysis(recording(200, 60_000), 'set-01').body!.getReader();
    let got = 0;
    void (async () => { while (!(await reader.read()).done) got++; })();
    const at = async (ms: number) => { mock.timers.tick(ms); await settle(); return got; };
    assert.equal(await at(199), 0);
    assert.equal(await at(1), 1);      // 200 ms: delay honored
    assert.equal(await at(1499), 1);
    assert.equal(await at(1), 2);      // 60 s recorded, sent after 1500 ms
    assert.equal(await at(10), 3);     // done
  } finally {
    mock.timers.reset();
  }
});

test('cancelling the analysis fails the read with AbortError', async () => {
  const abort = new AbortController();
  const read = replayAnalysis(recording(1000), 'set-01', abort.signal).text();
  abort.abort();
  await assert.rejects(read, { name: 'AbortError' });
});

test('fetch routing: only same-origin /api/ is mocked', async () => {
  const passed: string[] = [];
  let notices = 0;
  const real = (async (u: string) => {
    passed.push(String(u));
    return String(u).endsWith('analysis.json') ? Response.json(recording()) : new Response('real');
  }) as unknown as typeof fetch;
  const f = createMockFetch(real, ORIGIN, () => { notices++; });

  await f('/demo/x.json');
  await f('https://other.test/api/thing');
  assert.deepEqual(passed, ['/demo/x.json', 'https://other.test/api/thing']);

  assert.equal((await (await f('/api/system/version')).json()).allow_update, false);
  assert.equal((await (await f('/api/health?refresh=true')).json()).status, 'ok');
  assert.equal(notices, 0);

  assert.ok(parse(await (await f('/api/analyze', { method: 'POST' })).text()).at(-1).done);
  assert.equal(passed.at(-1), '/demo/set-01/analysis.json');

  const refused = await f(new Request(`${ORIGIN}/api/render-batch`, { method: 'POST' }));
  assert.equal(refused.status, 501);
  assert.equal((await refused.json()).detail, NOT_IN_DEMO);
  assert.equal((await f('/api/something-new')).status, 501);
  assert.equal((await (await f('/api/download-raw-clip', { method: 'POST' })).json()).detail, NOT_IN_DEMO);
  assert.equal((await (await f('/api/download-raw-clip-status/demo')).json()).status, 'cancelled');
  assert.equal(notices, 3);
});

test('a missing recording becomes a JSON error the analysis screen can show', async () => {
  const html = (async () => new Response('<!doctype html>')) as unknown as typeof fetch;   // SPA fallback page
  mock.method(console, 'error', () => {});
  const res = await createMockFetch(html, ORIGIN, () => {})('/api/analyze', { method: 'POST' });
  assert.equal(res.status, 404);
  assert.match((await res.json()).detail, /could not be loaded/);
});

test('saved history entries of a demo set get the current video URL; everything else is left alone', () => {
  const stale = JSON.stringify({ video_id: 'upload_set-01', title: 'Sét', video_url: 'https://old.test/set-01/set.mp4' });
  const other = JSON.stringify({ video_id: 'upload_mine', video_url: '/api/video/upload_mine' });
  const items: Record<string, string> = {
    'cheat_clip_cache_upload_set-01_30s': stale,
    'cheat_clip_cache_upload_set-01_60s': '{broken',
    'cheat_clip_cache_upload_mine_30s': other,
    'cheat_clip_ts_upload_set-01_30s': '2026-12-10',
  };
  const before = { ...items };
  // Object.keys(localStorage) lists the stored keys; the methods live on the prototype.
  const storage = Object.assign(Object.create({
    getItem: (k: string) => storage[k] ?? null,
    setItem: (k: string, v: string) => { storage[k] = v; },
  }), items) as Storage;
  refreshHistoryUrls(storage);
  assert.deepEqual(JSON.parse(storage['cheat_clip_cache_upload_set-01_30s']),
    { video_id: 'upload_set-01', title: 'Sét', video_url: '/demo/set-01/set.mp4?v=2' });
  for (const k of Object.keys(before).slice(1)) assert.equal(storage[k], before[k]);
});

test('every set in the manifest has a poster and a recording that matches its card', () => {
  for (const set of DEMO_SETS) {
    const dir = new URL(`../public/demo/${set.id}/`, import.meta.url);
    assert.ok(existsSync(new URL('poster.jpg', dir)), `${set.id}: poster.jpg`);
    const rec: Recording = JSON.parse(readFileSync(new URL('analysis.json', dir), 'utf8'));
    assert.equal(rec.events.at(-1)!.data.done, true);
    assert.ok(rec.result.clips.length > 0);
    assert.equal(set.duration, Math.round(rec.result.duration));
    assert.equal(set.bpm, Math.round(rec.result.clips[0].bpm!));
  }
});
