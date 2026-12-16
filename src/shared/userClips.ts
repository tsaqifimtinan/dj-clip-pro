// Manual clips per video, kept apart from the analysis cache (cheat_clip_cache_*) so re-analysis or a cache
// replacement never wipes them. Node-testable (npm test): erasable syntax only, no DOM use at import time.
// Every storage call is guarded: blocked storage, corrupt JSON or a full quota never throw; writes report false.
import type { AnalyzeResponse, ViralClip } from '../types';

export const USER_CLIPS_PREFIX = 'cheat_clip_user_clips_';

export interface UserClip {
  start_time: number;
  end_time: number;
  title: string;
  created_at: string;   // ISO
  bpm: number | null;
  run_id?: string;
}

export interface UserClipStore {
  version: 1;
  clips: UserClip[];
}

export type UserClipPatch = Partial<Pick<UserClip, 'start_time' | 'end_time' | 'title'>>;

export const clipKey = (start: number, end: number): string => `${start}_${end}`;

const storage = (): Storage | null => {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;   // access itself throws when storage is blocked
  }
};

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

function validClip(v: unknown): UserClip | null {
  if (!v || typeof v !== 'object') return null;
  const c = v as Record<string, unknown>;
  if (!isNum(c.start_time) || !isNum(c.end_time) || c.start_time < 0 || !(c.end_time > c.start_time)) return null;
  return {
    start_time: c.start_time,
    end_time: c.end_time,
    title: typeof c.title === 'string' && c.title ? c.title : 'Manual clip',
    created_at: typeof c.created_at === 'string' ? c.created_at : new Date(0).toISOString(),
    bpm: isNum(c.bpm) ? c.bpm : null,
    ...(typeof c.run_id === 'string' ? { run_id: c.run_id } : {}),
  };
}

/** First occurrence of each start_end pair wins. */
function dedupe(clips: UserClip[]): UserClip[] {
  const seen = new Set<string>();
  return clips.filter(c => {
    const k = clipKey(c.start_time, c.end_time);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

export function loadUserClips(videoId: string): UserClip[] {
  const ls = storage();
  if (!ls || !videoId) return [];
  try {
    const raw = ls.getItem(USER_CLIPS_PREFIX + videoId);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return [];
    const store = parsed as Partial<UserClipStore>;
    if (store.version !== 1 || !Array.isArray(store.clips)) return [];
    return dedupe(store.clips.map(validClip).filter((c): c is UserClip => c !== null));
  } catch (err) {
    console.warn('[userClips] could not read saved manual clips:', err);
    return [];
  }
}

/** Returns false if the write failed (quota full, storage blocked); the caller tells the user. */
export function saveUserClips(videoId: string, clips: UserClip[]): boolean {
  const ls = storage();
  if (!ls || !videoId) return false;
  try {
    const key = USER_CLIPS_PREFIX + videoId;
    const kept = dedupe(clips.map(validClip).filter((c): c is UserClip => c !== null));
    if (kept.length === 0) ls.removeItem(key);
    else ls.setItem(key, JSON.stringify({ version: 1, clips: kept } satisfies UserClipStore));
    return true;
  } catch (err) {
    console.warn('[userClips] could not save manual clips (storage full or blocked):', err);
    return false;
  }
}

export function addUserClip(videoId: string, clip: UserClip): boolean {
  return saveUserClips(videoId, [...loadUserClips(videoId), clip]);
}

/** No-op (true) when no saved clip matches. */
export function removeUserClip(videoId: string, start: number, end: number): boolean {
  const clips = loadUserClips(videoId);
  const kept = clips.filter(c => !(c.start_time === start && c.end_time === end));
  return kept.length === clips.length || saveUserClips(videoId, kept);
}

/** No-op (true) when no saved clip matches, e.g. a detector clip was trimmed. Keeps the clip's position. */
export function updateUserClip(videoId: string, oldStart: number, oldEnd: number, patch: UserClipPatch): boolean {
  const clips = loadUserClips(videoId);
  const i = clips.findIndex(c => c.start_time === oldStart && c.end_time === oldEnd);
  if (i < 0) return true;
  return saveUserClips(videoId, clips.with(i, { ...clips[i], ...patch }));
}

/** The card shape used for a manual clip, both when added and when restored, so the two look the same. */
export function toViralClip(u: UserClip): ViralClip {
  return {
    title: u.title, title_suggestion: u.title, start_time: u.start_time, end_time: u.end_time, hook_time: u.start_time,
    virality_score: 0, key_quotes: [], transcript: '', caption_suggestion: '', hashtag_suggestion: '#djset #dj',
    bpm: u.bpm, source: 'manual',
  };
}

/**
 * Detector clips keep their order (it is the detector's rank order, not time order); saved manual clips follow in
 * the order they were added, which is where handleAddManualClip puts them live. Clips already in the result are
 * skipped. Pure: no telemetry, no storage.
 */
export function mergeUserClips(result: AnalyzeResponse, saved: UserClip[]): AnalyzeResponse {
  if (!result || saved.length === 0) return result;
  const clips = Array.isArray(result.clips) ? result.clips : [];
  const have = new Set(clips.map(c => clipKey(c.start_time, c.end_time)));
  const extra = saved.filter(u => !have.has(clipKey(u.start_time, u.end_time))).map(toViralClip);
  return extra.length === 0 ? result : { ...result, clips: [...clips, ...extra] };
}
