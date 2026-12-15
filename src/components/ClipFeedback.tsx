import React from 'react';
import type { AnalyzeResponse, ViralClip } from '../types';
import { trackClip } from '../shared/telemetry.ts';
import { REJECT_REASONS, type RejectReason } from '../shared/telemetryTypes.ts';

export type ClipDecision = { kind: 'keep' } | { kind: 'reject'; reason: RejectReason };

const REASON_LABELS: Record<RejectReason, string> = {
  wrong_moment: 'Wrong moment', bad_start: 'Bad start', bad_end: 'Bad end', boring: 'Boring',
  audio_issue: 'Audio issue', duplicate: 'Duplicate', other: 'Other',
};

/** Keep / Reject + one-tap reason chips. Each change of decision emits one event; repeating the same one doesn't. */
export const ClipFeedback: React.FC<{
  result: AnalyzeResponse;
  clip: ViralClip;
  decision: ClipDecision | undefined;
  setDecision: (d: ClipDecision) => void;
}> = ({ result, clip, decision, setDecision }) => {
  const [choosing, setChoosing] = React.useState(false);

  const decide = (d: ClipDecision) => {
    setChoosing(false);
    if (decision?.kind === d.kind && (d.kind === 'keep' || (decision.kind === 'reject' && decision.reason === d.reason))) return;
    setDecision(d);
    if (d.kind === 'keep') trackClip(result, clip, 'clip_keep');
    else trackClip(result, clip, 'clip_reject', { reason: d.reason });
  };
  const showReasons = choosing || decision?.kind === 'reject';

  return (
    <div className="clip-feedback" role="group" aria-label="Clip feedback" onClick={e => e.stopPropagation()}>
      <button type="button" className="clip-feedback-btn" aria-pressed={decision?.kind === 'keep'} onClick={() => decide({ kind: 'keep' })}>
        Keep
      </button>
      <button type="button" className="clip-feedback-btn" aria-pressed={decision?.kind === 'reject'} aria-expanded={showReasons}
        onClick={() => setChoosing(c => !c)}>
        Reject
      </button>
      {showReasons && REJECT_REASONS.map(reason => (
        <button key={reason} type="button" className="clip-feedback-btn clip-feedback-chip"
          aria-pressed={decision?.kind === 'reject' && decision.reason === reason}
          onClick={() => decide({ kind: 'reject', reason })}>
          {REASON_LABELS[reason]}
        </button>
      ))}
    </div>
  );
};
