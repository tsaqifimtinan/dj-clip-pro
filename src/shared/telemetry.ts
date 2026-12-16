// Usage events -> POST /api/telemetry/events (docs/TELEMETRY_PLAN.md §3.4). Local only, never third-party.
// Node-testable (npm test): erasable syntax only, no DOM use at import time.
import type { AnalyzeResponse, ViralClip } from '../types';
import type { ClipEvent, ClipRef, TelemetryEvent, TelemetryEventInput } from './telemetryTypes.ts';

export const ENDPOINT = '/api/telemetry/events';
export const MAX_BATCH = 20;
export const FLUSH_MS = 5_000;
export const MAX_QUEUE = 200;                         // = the backend's batch limit
export const SETTING_KEY = 'djclip_telemetry';        // "off" = user opted out in DJ Set Options

const env: Record<string, string | undefined> = (import.meta as { env?: Record<string, string> }).env ?? {};   // no env under node --test
const APP_VERSION = env.VITE_APP_VERSION || 'dev';
const sessionId: string = crypto.randomUUID();
const queue: TelemetryEvent[] = [];
let timer: ReturnType<typeof setTimeout> | null = null;

/** The demo build sets VITE_DEMO=1 (see main.tsx); accept "true" too. Any other value, or none, is a normal build. */
export const isDemo = (): boolean => env.VITE_DEMO === '1' || env.VITE_DEMO === 'true';

export function isTelemetryEnabled(): boolean {
  if (env.VITE_TELEMETRY === 'off' || isDemo()) return false;
  try {
    return globalThis.localStorage?.getItem(SETTING_KEY) !== 'off';
  } catch {
    return true;   // storage blocked: the default (on) applies
  }
}

export function setTelemetryEnabled(on: boolean): void {
  try {
    globalThis.localStorage?.setItem(SETTING_KEY, on ? 'on' : 'off');
  } catch { /* storage blocked: the choice lasts for this page only */ }
  if (!on) {
    queue.length = 0;   // opting out also discards what hasn't been sent yet
    if (timer) { clearTimeout(timer); timer = null; }
  }
}

function schedule(): void {
  timer ??= setTimeout(() => { timer = null; void flush(); }, FLUSH_MS);
}

export function track(e: TelemetryEventInput): void {
  if (!isTelemetryEnabled()) return;
  queue.push({ ...e, session_id: sessionId, app_version: APP_VERSION, event_id: crypto.randomUUID(), ts: new Date().toISOString() });
  if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);   // keep the most recent
  if (queue.length >= MAX_BATCH) void flush();
  else schedule();
}

/** Send everything queued. 5xx and network errors re-queue and retry in FLUSH_MS (the server dedupes by event_id);
 * 4xx drops the batch, since sending it again would fail the same way. */
export async function flush(): Promise<void> {
  if (timer) { clearTimeout(timer); timer = null; }
  const batch = queue.splice(0, MAX_QUEUE);
  if (batch.length === 0) return;
  let retry: boolean;
  try {
    const res = await fetch(ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ events: batch }),
      keepalive: true,
    });
    retry = res.status >= 500;
  } catch {
    retry = true;   // offline / backend down
  }
  if (!retry || !isTelemetryEnabled()) return;
  queue.unshift(...batch);
  if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
  // ponytail: fixed retry interval while the backend is down; add backoff if that ever costs anything
  schedule();
}

// Last chance on tab close / navigation: fetch may be cut off, sendBeacon isn't.
if (typeof addEventListener === 'function') {
  addEventListener('pagehide', () => {
    if (queue.length === 0 || typeof navigator === 'undefined' || !navigator.sendBeacon) return;
    navigator.sendBeacon(ENDPOINT, new Blob([JSON.stringify({ events: queue.splice(0, MAX_QUEUE) })], { type: 'application/json' }));
  });
}

// ---- Helpers for hook points: they no-op for results without a run log (transcript mode, demo, logging off)
// and for clips the detector didn't suggest (manual adds have no cand_id).

export function clipRef(result: AnalyzeResponse | null, clip: ViralClip): ClipRef | null {
  if (!result?.run_id || clip.cand_id == null || clip.rank == null || !(clip.end_time > clip.start_time)) return null;
  return { clip_id: `${result.run_id}:${clip.cand_id}`, cand_id: clip.cand_id, rank: clip.rank,
    start: clip.start_time, end: clip.end_time, score: clip.virality_score };
}

type ClipExtra<T extends ClipEvent['type']> = Omit<Extract<ClipEvent, { type: T }>, 'type' | 'clip' | 'run_id' | 'set_id'>;

export function trackClip<T extends ClipEvent['type']>(
  result: AnalyzeResponse | null, clip: ViralClip, type: T, ...extra: keyof ClipExtra<T> extends never ? [] : [ClipExtra<T>]
): void {
  const ref = clipRef(result, clip);
  if (!ref || !result?.run_id) return;
  track({ type, run_id: result.run_id, set_id: result.set_id ?? result.video_id, clip: ref, ...(extra[0] ?? {}) } as TelemetryEventInput);
}

export function trackRunViewed(result: AnalyzeResponse | null): void {
  if (result?.run_id) track({ type: 'run_viewed', run_id: result.run_id, set_id: result.set_id ?? result.video_id, n_shown: result.clips.filter((c) => c.source !== 'manual').length });
}

export function trackManualAdd(result: AnalyzeResponse | null, start: number, end: number): void {
  if (result?.run_id) track({ type: 'manual_clip_add', run_id: result.run_id, set_id: result.set_id ?? result.video_id, start, end });
}

/** Test hook: the queued events (read-only copy). */
export const _queued = (): TelemetryEvent[] => queue.slice();
