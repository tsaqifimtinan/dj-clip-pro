// Run: npm test (Node type stripping; see renderRouting.test.ts)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { normalizeDjOptions } from '../src/utils/djOptions.ts';

const base = { min_len: 20, max_len: 45, max_clips: 10, snap_to_bar: true };

test('valid options pass through unchanged', () => {
  assert.deepEqual(normalizeDjOptions(base), base);
});

test('clamps to backend bounds and rounds', () => {
  assert.deepEqual(normalizeDjOptions({ ...base, min_len: 1, max_len: 999, max_clips: 0 }),
    { ...base, min_len: 5, max_len: 120, max_clips: 1 });
  assert.equal(normalizeDjOptions({ ...base, max_clips: 7.6 }).max_clips, 8);
});

test('non-finite values fall back to defaults', () => {
  assert.deepEqual(normalizeDjOptions({ ...base, min_len: NaN, max_len: Infinity, max_clips: NaN }), base);
});

test('max < min: the edited field wins', () => {
  assert.deepEqual(normalizeDjOptions({ ...base, min_len: 60 }, 'min_len'), { ...base, min_len: 60, max_len: 60 });
  assert.deepEqual(normalizeDjOptions({ ...base, max_len: 10 }, 'max_len'), { ...base, min_len: 10, max_len: 10 });
});

test('max_len 180 is clamped to MAX_CLIP_LEN_SEC (120)', () => {
  assert.equal(normalizeDjOptions({ ...base, max_len: 180 }, 'max_len').max_len, 120);
});

test('DJ layout: horizontal or unknown -> fitted over blur; vertical/square -> 9:16 centre crop', async () => {
  const { djRenderLayout } = await import('../src/utils/djOptions.ts');
  assert.deepEqual([djRenderLayout(1920, 1080).aspectRatio, djRenderLayout(1920, 1080).backgroundStyle], ['16:9', 'blurred']);
  assert.equal(djRenderLayout().backgroundStyle, 'blurred');
  assert.deepEqual([djRenderLayout(1080, 1920).aspectRatio, djRenderLayout(1080, 1920).backgroundStyle], ['9:16', 'crop']);
  assert.equal(djRenderLayout(1080, 1080).backgroundStyle, 'crop');
  assert.equal(djRenderLayout(1080, 1920).cropXPercent, 50);
});
