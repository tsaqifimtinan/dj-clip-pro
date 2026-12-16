// Run: npm test (Node type stripping; see renderRouting.test.ts)
import { afterEach, beforeEach, mock, test } from 'node:test';
import assert from 'node:assert/strict';
import {
  USER_CLIPS_PREFIX, addUserClip, loadUserClips, mergeUserClips, removeUserClip, saveUserClips, updateUserClip,
} from '../src/shared/userClips.ts';
import type { UserClip } from '../src/shared/userClips.ts';
import { _queued, clipRef, flush, trackManualAdd } from '../src/shared/telemetry.ts';
import type { AnalyzeResponse, ViralClip } from '../src/types.ts';

const VID = 'upload_abc';
const KEY = USER_CLIPS_PREFIX + VID;

const store = new Map<string, string>();
let quotaFull = false;
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => {
      if (quotaFull) throw new DOMException('quota', 'QuotaExceededError');
      store.set(k, v);
    },
    removeItem: (k: string) => void store.delete(k),
  },
});

const uc = (start: number, end: number, title = `Manual ${start}`): UserClip =>
  ({ start_time: start, end_time: end, title, created_at: '2026-12-16T00:00:00.000Z', bpm: 126 });
const det = (start: number, end: number, rank: number): ViralClip => ({
  title: `Drop ${rank}`, start_time: start, end_time: end, virality_score: 90 - rank, key_quotes: [], transcript: '',
  cand_id: rank * 10, rank,
});
const result = (clips: ViralClip[]): AnalyzeResponse => ({
  video_id: VID, title: 'Set', duration: 3600, heatmap: [], summary: '', clips, run_id: 'r_test',
});

let warn: ReturnType<typeof mock.method>;
beforeEach(() => {
  store.clear();
  quotaFull = false;
  warn = mock.method(console, 'warn', () => {});
  globalThis.fetch = (async () => new Response(null, { status: 202 })) as typeof fetch;
});
afterEach(async () => {
  warn.mock.restore();
  await flush();
});

test('roundtrip: save then load returns the same clips', () => {
  const clips = [uc(10, 40), { ...uc(100, 130), run_id: 'r_1', bpm: null }];
  assert.equal(saveUserClips(VID, clips), true);
  assert.deepEqual(loadUserClips(VID), clips);
  assert.deepEqual(JSON.parse(store.get(KEY)!).version, 1);
});

test('missing, corrupted or wrong-version data returns []', () => {
  assert.deepEqual(loadUserClips(VID), []);
  store.set(KEY, '{not json');
  assert.deepEqual(loadUserClips(VID), []);
  store.set(KEY, JSON.stringify({ version: 2, clips: [uc(1, 2)] }));
  assert.deepEqual(loadUserClips(VID), []);
  store.set(KEY, JSON.stringify({ version: 1, clips: 'nope' }));
  assert.deepEqual(loadUserClips(VID), []);
  store.set(KEY, 'null');
  assert.deepEqual(loadUserClips(VID), []);
});

test('invalid entries are dropped, valid ones kept', () => {
  store.set(KEY, JSON.stringify({ version: 1, clips: [
    uc(10, 40), null, 'x', { start_time: 5, end_time: 5 }, { start_time: 9, end_time: 3 },
    { start_time: 'a', end_time: 9 }, { start_time: -1, end_time: 9 }, { start_time: 1, end_time: null },
    { start_time: 50, end_time: 80 },   // missing title/created_at/bpm: defaults
  ] }));
  const got = loadUserClips(VID);
  assert.deepEqual(got.map(c => [c.start_time, c.end_time]), [[10, 40], [50, 80]]);
  assert.equal(got[1].bpm, null);
  assert.equal(typeof got[1].title, 'string');
});

test('a full quota does not throw: save returns false, warns, keeps the old data', () => {
  saveUserClips(VID, [uc(10, 40)]);
  quotaFull = true;
  assert.doesNotThrow(() => addUserClip(VID, uc(100, 130)));
  assert.equal(addUserClip(VID, uc(100, 130)), false);
  assert.ok(warn.mock.callCount() > 0);
  assert.deepEqual(loadUserClips(VID).map(c => c.start_time), [10]);
});

test('dedupe by start_end on add and on load', () => {
  addUserClip(VID, uc(10, 40, 'first'));
  addUserClip(VID, uc(10, 40, 'second'));
  assert.deepEqual(loadUserClips(VID).map(c => c.title), ['first']);
  store.set(KEY, JSON.stringify({ version: 1, clips: [uc(1, 2), uc(1, 2), uc(3, 4)] }));
  assert.equal(loadUserClips(VID).length, 2);
});

test('update keeps the position and patches bounds; unknown clip is a no-op', () => {
  addUserClip(VID, uc(10, 40));
  addUserClip(VID, uc(100, 130));
  assert.equal(updateUserClip(VID, 10, 40, { start_time: 12, end_time: 38, title: 'Trimmed' }), true);
  assert.deepEqual(loadUserClips(VID).map(c => [c.start_time, c.end_time, c.title]),
    [[12, 38, 'Trimmed'], [100, 130, 'Manual 100']]);
  const before = store.get(KEY);
  assert.equal(updateUserClip(VID, 999, 1000, { start_time: 1 }), true);   // e.g. a detector clip trimmed
  assert.equal(store.get(KEY), before);
});

test('remove deletes only the match; removing the last one clears the key', () => {
  addUserClip(VID, uc(10, 40));
  addUserClip(VID, uc(100, 130));
  assert.equal(removeUserClip(VID, 10, 40), true);
  assert.deepEqual(loadUserClips(VID).map(c => c.start_time), [100]);
  assert.equal(removeUserClip(VID, 5, 6), true);   // no match: no-op
  removeUserClip(VID, 100, 130);
  assert.equal(store.has(KEY), false);
  assert.deepEqual(loadUserClips(VID), []);
});

test('merge: detector rank order kept, manual clips follow in add order, tagged manual', () => {
  const r = result([det(3000, 3030, 1), det(500, 530, 2)]);
  const merged = mergeUserClips(r, [uc(2000, 2030), uc(100, 130)]);
  assert.deepEqual(merged.clips.map(c => c.start_time), [3000, 500, 2000, 100]);
  assert.deepEqual(merged.clips.map(c => c.source ?? 'detector'), ['detector', 'detector', 'manual', 'manual']);
  assert.equal(merged.clips[2].cand_id, undefined);
  assert.deepEqual(r.clips.map(c => c.start_time), [3000, 500]);   // input not mutated
});

test('merge: no duplicates when a clip is already present; merging twice is a no-op', () => {
  const r = result([det(500, 530, 1)]);
  const saved = [uc(500, 530), uc(100, 130)];
  const once = mergeUserClips(r, saved);
  assert.deepEqual(once.clips.map(c => c.start_time), [500, 100]);
  assert.equal(mergeUserClips(once, saved), once);
  assert.equal(mergeUserClips(r, []), r);
});

test('restoring saved manual clips queues no telemetry; a live add queues exactly one manual_clip_add', () => {
  addUserClip(VID, uc(100, 130));
  const restored = mergeUserClips(result([det(500, 530, 1)]), loadUserClips(VID));
  assert.equal(_queued().length, 0);
  const manual = restored.clips.find(c => c.source === 'manual')!;
  assert.equal(clipRef(restored, manual), null);   // no cand_id: never an impression or clip event
  trackManualAdd(restored, 200, 230);              // control: the live add path does queue
  assert.deepEqual(_queued().map(e => e.type), ['manual_clip_add']);
});
