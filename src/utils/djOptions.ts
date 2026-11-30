import type { AspectRatioOption, BackgroundStyle, DjOptions } from '../types';

/** DJ render layout by source orientation (unknown = horizontal, e.g. YouTube/Drive). Always 1080x1920 output.
 *  Horizontal: the whole frame fitted over a blurred cover of itself ('16:9' is the app's fitted-box layout).
 *  Vertical/square: 9:16 centre crop. The explicit centre faceBox stops WebCodecs from running face detection. */
export function djRenderLayout(width?: number, height?: number): {
  aspectRatio: AspectRatioOption; backgroundStyle: BackgroundStyle; cropXPercent: number; faceBox: { found: boolean; cx: number; cy: number };
} {
  const vertical = Boolean(width && height && height >= width);
  return {
    aspectRatio: vertical ? '9:16' : '16:9',
    backgroundStyle: vertical ? 'crop' : 'blurred',
    cropXPercent: 50,
    faceBox: { found: true, cx: 0.5, cy: 0.5 },
  };
}

/** Must equal MAX_CLIP_LEN_SEC in backend/schemas/analyze.py (tests/test_measure_gain.py checks). */
export const MAX_CLIP_LEN_SEC = 120;

/** The "Local path" source only works when the app itself is opened on this machine (the server enforces it too). */
export const isLocalhostApp = () => ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);

/** Audio-only upload (DJ set as mp3/wav/flac/m4a): rendered over a static background. */
export const isAudioFile = (f: File) => f.type.startsWith('audio/') || /\.(mp3|wav|flac|m4a|aac|ogg)$/i.test(f.name);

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
