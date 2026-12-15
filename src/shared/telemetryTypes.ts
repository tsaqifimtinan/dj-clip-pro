// Mirrors backend/services/telemetry/models.py (docs/TELEMETRY_PLAN.md §3.1). Keep the two in step.

export type RejectReason = 'wrong_moment' | 'bad_start' | 'bad_end' | 'boring' | 'audio_issue' | 'duplicate' | 'other';
export const REJECT_REASONS: readonly RejectReason[] = [
  'wrong_moment', 'bad_start', 'bad_end', 'boring', 'audio_issue', 'duplicate', 'other',
];

export interface ClipRef {
  clip_id: string;
  cand_id: number;
  rank: number;   // >= 1
  start: number;
  end: number;    // > start
  score: number;
}

interface RunFields {
  run_id: string;
  set_id: string;
}

export type ClipEvent = RunFields & { clip: ClipRef } & (
  | { type: 'clip_impression' }
  | { type: 'clip_play'; from_s: number }
  | { type: 'clip_play_end'; watched_s: number; completed: boolean }
  | { type: 'clip_keep' }
  | { type: 'clip_reject'; reason: RejectReason }
  | { type: 'clip_trim'; new_start: number; new_end: number }
  | { type: 'clip_export'; final_start: number; final_end: number; format: string }
  | { type: 'clip_caption_copy' }
  | { type: 'clip_delete' }
);

export type RunEvent = RunFields & (
  | { type: 'run_viewed'; n_shown: number }
  | { type: 'manual_clip_add'; start: number; end: number }   // nearest_cand_* are filled by the backend
);

/** What callers pass to track(); session_id, app_version, event_id and ts are added by the client. */
export type TelemetryEventInput = ClipEvent | RunEvent;

export type TelemetryEvent = TelemetryEventInput & {
  event_id: string;
  ts: string;
  session_id: string;
  app_version: string;
};
