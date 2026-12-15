// Static demo network layer: answers every fetch to /api/* in the browser, so the app runs with no backend.
// Loaded by src/main.tsx only when VITE_DEMO === "1". Node-testable: erasable syntax only, no DOM use at import time.
import type { AnalyzeResponse, FontItem, HardwareAccelInfo } from '../types';
import { getSelectedSet, videoUrl } from './demoState.ts';
import { DEMO_SETS } from './sets.ts';

export const NOT_IN_DEMO = 'Not available in the demo';
export const MAX_DELAY_MS = 1500;

export interface Recording {
  events: { delayMs: number; data: Record<string, unknown> }[];
  result: AnalyzeResponse;
}

type Fetch = typeof globalThis.fetch;

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

/**
 * Point the recorded result at the static files. Type "upload" plus an "upload_" id is the one combination where
 * every consumer (sourceRoute, useHistory, useVideoPlayer, the studio and the trimmer) plays `video_url` as given;
 * the recorded "local" type always plays /api/local-media/<id>, which a fetch override cannot answer.
 */
export function toDemoResult(result: AnalyzeResponse, setId: string): AnalyzeResponse {
  return { ...result, video_id: `upload_${setId}`, source_type: 'upload', video_url: videoUrl(setId) };
}

/** History entries in localStorage keep the video URL of the build that saved them. Point them at the current one. */
export function refreshHistoryUrls(storage: Storage) {
  for (const key of Object.keys(storage)) {
    const set = DEMO_SETS.find((s) => key.startsWith(`cheat_clip_cache_upload_${s.id}_`));
    if (!set) continue;
    try {
      const entry = JSON.parse(storage.getItem(key)!);
      if (entry.video_url === videoUrl(set.id)) continue;
      storage.setItem(key, JSON.stringify({ ...entry, video_url: videoUrl(set.id) }));
    } catch { /* unreadable entry or full storage: the app already copes with both */ }
  }
}

/** Replays a recording as the SSE stream POST /api/analyze sends. Aborting `signal` fails the read, like a real fetch. */
export function replayAnalysis(rec: Recording, setId: string, signal?: AbortSignal | null): Response {
  const encoder = new TextEncoder();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let onAbort: (() => void) | undefined;
  const cleanup = () => {
    clearTimeout(timer);
    if (onAbort) signal?.removeEventListener('abort', onAbort);
  };

  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      let i = 0;
      const next = () => {
        if (i >= rec.events.length) {
          cleanup();
          controller.close();
          return;
        }
        const { delayMs, data } = rec.events[i++];
        timer = setTimeout(() => {
          const event = data.done ? { ...data, result: toDemoResult(rec.result, setId) } : data;
          controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
          next();
        }, Math.min(Math.max(delayMs, 0), MAX_DELAY_MS));
      };
      onAbort = () => {
        cleanup();
        controller.error(new DOMException('The operation was aborted.', 'AbortError'));
      };
      if (signal?.aborted) return onAbort();
      signal?.addEventListener('abort', onAbort);
      next();
    },
    cancel: cleanup,
  });
  return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } });
}

const hardware: HardwareAccelInfo = {
  status: 'success',
  active_default: 'cpu',
  recommended: 'cpu',
  gpu_name: null,
  support: { nvenc: false, amf: false, qsv: false, cpu: true, recommended: 'cpu', gpu_name: null },
  options: [
    { id: 'auto', label: 'Auto Detect', sub: 'Recommended (CPU)', available: true },
    { id: 'cpu', label: 'CPU', sub: 'Software encoding', available: true },
  ],
};

const fonts: FontItem[] = ['Outfit', 'Montserrat', 'Inter', 'Impact', 'Bebas Neue', 'Anton', 'Poppins', 'Arial Black']
  .map((name) => ({ name, is_custom: false, filename: null, url: null }));

// A download job that is already cancelled. useRawDownload and useBatchDownload reset quietly on it; a plain error
// reply would instead leave an "Analysis failed" panel on the Source tab.
const cancelledJob = {
  job_id: 'demo', status: 'cancelled', state: 'cancelled', done: 0, total: 0, succeeded: 0, failed: 0,
  error: null, archive_name: '', aspect_ratio: '16:9', detail: NOT_IN_DEMO,
};

const FIXED: Record<string, unknown> = {
  '/api/system/version': {
    current_commit: 'demo', current_commit_full: '', commit_message: 'Demo', commit_date: '', branch: 'demo',
    remote_url: '', is_server: true, allow_update: false,   // false hides the update buttons
  },
  '/api/health': { status: 'ok', message: 'Demo' },
  '/api/hardware-accel': hardware,
  '/api/fonts': { success: true, fonts },
  '/api/models': { models: ['gemini-2.0-flash'] },
  '/api/openrouter-models': { models: [{ id: 'google/gemini-2.5-flash', name: 'Gemini 2.5 Flash', recommended: true }] },
  '/api/detect-face': { found: false, cx: 0.5, cy: 0.35, w: 0.22, h: 0.25 },
  '/api/clear-temp': { success: false, message: NOT_IN_DEMO },   // callers show `message` in their own toast
};

const DOWNLOAD_START = new Set(['/api/download-raw-video', '/api/download-raw-clip', '/api/clips/batch-download']);
const DOWNLOAD_STATUS = /^\/api\/(download-raw-status|download-raw-clip-status|clips\/batch-download\/status)\//;

export function createMockFetch(realFetch: Fetch, origin: string, notify: () => void): Fetch {
  return async (input, init) => {
    const request = input instanceof Request ? input : null;
    const url = new URL(request ? request.url : String(input), origin);
    if (url.origin !== origin || !url.pathname.startsWith('/api/')) return realFetch(input, init);
    const path = url.pathname;

    if (path === '/api/analyze') {
      const setId = getSelectedSet();
      const signal = init?.signal ?? request?.signal;
      try {
        const res = await realFetch(`/demo/${setId}/analysis.json`, { signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return replayAnalysis(await res.json(), setId, signal);
      } catch (err) {
        if (signal?.aborted) throw err;
        console.error(`[demo] Could not load the recording for ${setId}:`, err);
        return json({ detail: 'This demo set could not be loaded. Please reload the page and try again.' }, 404);
      }
    }

    if (path in FIXED) return json(FIXED[path]);
    if (DOWNLOAD_STATUS.test(path)) return json(cancelledJob);
    if (DOWNLOAD_START.has(path)) {
      notify();
      return json(cancelledJob);
    }
    // The cookie dialog already deleted the browser's copy and says so; a notice would contradict it.
    if (path !== '/api/cookies') notify();
    return json({ detail: NOT_IN_DEMO, error: NOT_IN_DEMO }, 501);   // 501: resilientFetch retries 502-504
  };
}

let hideTimer: ReturnType<typeof setTimeout> | undefined;

function showNotice() {
  // After React has painted: a download handler sets its "Downloading..." toast in the same tick as its fetch.
  setTimeout(() => {
    document.querySelector<HTMLButtonElement>('#root .toast-close-btn')?.click();
    let el = document.getElementById('demo-notice');
    if (!el) {
      el = document.createElement('div');
      el.id = 'demo-notice';
      el.className = 'toast-msg';
      el.setAttribute('role', 'status');
      document.body.append(el);
    }
    el.textContent = NOT_IN_DEMO;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => el.remove(), 4000);
  }, 100);
}

export function installMockApi() {
  window.fetch = createMockFetch(window.fetch.bind(window), window.location.origin, showNotice);

  // Every alert() in the app reports a failed render or upload, often with advice that is wrong here
  // ("Re-select the original file", "try an MP3"). In the demo they all mean the same thing.
  window.alert = showNotice;

  // Off localhost the app locks Auto Clipper. Open it with the app's own flag (useDevAccess reads it on first render)
  // and hide the "tester / developer mode" banner that flag adds right before the tab bar.
  try { localStorage.setItem('cheat_clip_dev_access', 'true'); } catch { /* storage blocked: the tab stays locked */ }
  try { refreshHistoryUrls(localStorage); } catch { /* storage blocked: there is no history either */ }
  const style = document.createElement('style');
  style.textContent = '.app-container > div:has(+ .workflow-tab-bar) { display: none !important; }';
  document.head.append(style);

  // History thumbnails are <img src="/api/frame/upload_<set>">, which fetch never sees: swap in the poster when one
  // fails. Capture phase on window runs before the component's own onError placeholder.
  window.addEventListener('error', (e) => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement)) return;
    const setId = new URL(img.src, window.location.origin).pathname.match(/^\/api\/frame\/upload_([\w-]+)$/)?.[1];
    if (!setId) return;
    e.stopImmediatePropagation();
    img.src = `/demo/${setId}/poster.jpg`;
  }, true);
}
