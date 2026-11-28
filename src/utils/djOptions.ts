import type { DjOptions } from '../types';

/** Must equal MAX_CLIP_LEN_SEC in backend/schemas/analyze.py (tests/test_measure_gain.py checks). */
export const MAX_CLIP_LEN_SEC = 120;

const clamp = (v: number, lo: number, hi: number, fallback: number) =>
  Number.isFinite(v) ? Math.min(hi, Math.max(lo, Math.round(v))) : fallback;

/** Clamp to the backend DjOptions bounds (5-MAX_CLIP_LEN_SEC s, 1-50 clips) and keep max_len >= min_len (the backend rejects otherwise). */
export function normalizeDjOptions(o: DjOptions, edited: 'min_len' | 'max_len' | 'max_clips' = 'min_len'): DjOptions {
  const n = {
    min_len: clamp(o.min_len, 5, MAX_CLIP_LEN_SEC, 20),
    max_len: clamp(o.max_len, 5, MAX_CLIP_LEN_SEC, 45),
    max_clips: clamp(o.max_clips, 1, 50, 10),
    snap_to_bar: !!o.snap_to_bar,
  };
  // The field the user just edited wins; the other one moves to meet it.
  if (n.max_len < n.min_len) {
    if (edited === 'max_len') n.min_len = n.max_len;
    else n.max_len = n.min_len;
  }
  return n;
}
