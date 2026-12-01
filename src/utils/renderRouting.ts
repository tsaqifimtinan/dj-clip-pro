import type { HardwareAccelOption } from '../types';

export type BrowserRenderer = 'webcodecs' | 'wasm';

/**
 * Which browser engine renders an uploaded file. The browser must render uploads, so a server encoder
 * choice (nvenc/amf/qsv/auto) can't apply; WebCodecs is used instead of falling to WASM by accident.
 * Explicit WASM choices (cpu, browser_wasm) are respected. Only the per-render value changes, never the saved setting.
 */
export function resolveUploadRenderer(
  hardwareAccel: HardwareAccelOption | undefined,
  hasVideoEncoder: boolean,
): BrowserRenderer {
  if (!hasVideoEncoder || hardwareAccel === 'cpu' || hardwareAccel === 'browser_wasm') return 'wasm';
  return 'webcodecs';
}

export type SourceType = 'youtube' | 'upload' | 'gdrive' | 'twitch' | 'local';

type RoutableResult = { video_id: string; video_url?: string; source_type?: SourceType; clips?: { kind?: unknown }[] };

/** The result's source type: the server's explicit `source_type`. Id prefixes are only read for results cached
 *  before the field existed, and never yield 'local' (a local source is only ever named by the server). */
export function resultSourceType(r: RoutableResult): SourceType {
  if (r.source_type) return r.source_type;
  const id = r.video_id || '';
  if (id.startsWith('twitch_')) return 'twitch';
  if (id.startsWith('gdrive_')) return 'gdrive';
  if (id.startsWith('upload_')) return 'upload';
  return 'youtube';
}

export interface SourceRoute {
  type: SourceType;
  /** <video src> for in-app playback; null = YouTube/Twitch embed. */
  playbackUrl: string | null;
  /** "Download Full Video" served directly (local: the original file); null = the server download job. */
  fullVideoUrl: string | null;
  /** Source fields for server endpoints (render-batch, download-raw-clip, detect-face, ...). */
  request: { video_id: string; video_url: string; source_type?: 'local' };
  /** The browser has no copy (local: the server reads the file in place), so render and polish on the server. */
  serverRenderOnly: boolean;
  /** DJ upload: the server copy is the 22 kHz analysis audio, so rendering needs the original File re-selected. */
  needsLocalFile: boolean;
}

/** One place that decides how every consumer reaches a result's media. */
export function sourceRoute(r: RoutableResult, opts: { url?: string; hasLocalFile?: boolean } = {}): SourceRoute {
  const type = resultSourceType(r);
  const id = r.video_id;
  const usable = r.video_url && !r.video_url.startsWith('blob:') ? r.video_url : '';
  if (type === 'local') {
    return { type, playbackUrl: `/api/local-media/${id}`, fullVideoUrl: `/api/local-media/${id}?download=1`,
      request: { video_id: id, video_url: '', source_type: 'local' }, serverRenderOnly: true, needsLocalFile: false };
  }
  const serverFile = type === 'upload' || type === 'gdrive';
  const video_url = usable || (serverFile ? `/api/video/${id}` : (opts.url?.trim() || `https://www.youtube.com/watch?v=${id}`));
  return {
    type,
    playbackUrl: r.video_url || (serverFile ? `/api/video/${id}` : null),
    fullVideoUrl: null,
    request: { video_id: id, video_url },
    serverRenderOnly: false,
    needsLocalFile: type === 'upload' && Boolean(r.clips?.some(c => c.kind)) && !opts.hasLocalFile,
  };
}
