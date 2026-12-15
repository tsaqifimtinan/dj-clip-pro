import React from 'react';
import type { AnalysisMode, DjOptions } from '../types';
import { MAX_CLIP_LEN_SEC, normalizeDjOptions } from '../utils/djOptions';
import { isDemo, isTelemetryEnabled, setTelemetryEnabled } from '../shared/telemetry.ts';

export const AnalysisModeSwitch: React.FC<{
  mode: AnalysisMode;
  setMode: (m: AnalysisMode) => void;
  disabled?: boolean;
}> = ({ mode, setMode, disabled }) => (
  <div role="radiogroup" aria-label="Analysis mode" className="duration-selector" id="analysis-mode-switch">
    {(['dj', 'transcript'] as const).map(m => (
      <button
        key={m}
        type="button"
        role="radio"
        aria-checked={mode === m}
        className={`duration-btn ${mode === m ? 'active' : ''}`}
        onClick={() => setMode(m)}
        disabled={disabled}
      >
        {m === 'dj' ? 'DJ Set' : 'Transcript'}
      </button>
    ))}
  </div>
);

export const DjOptionsCard: React.FC<{
  options: DjOptions;
  setOptions: (o: DjOptions) => void;
  disabled?: boolean;
}> = ({ options, setOptions, disabled }) => {
  // Raw value on every keystroke (so Enter-to-submit sends what was typed; the request normalizes it), clamped and
  // ordered on blur. `rev` remounts the uncontrolled inputs so they show the normalized values.
  const [rev, setRev] = React.useState(0);
  const [telemetry, setTelemetry] = React.useState(isTelemetryEnabled);
  const field = (key: 'min_len' | 'max_len' | 'max_clips') => ({
    defaultValue: options[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) => {
      if (e.target.value.trim() && Number.isFinite(Number(e.target.value))) setOptions({ ...options, [key]: Number(e.target.value) });
    },
    onBlur: () => {
      setOptions(normalizeDjOptions(options, key));
      setRev(r => r + 1);
    },
  });
  return (
    <div className="dj-options-card" id="dj-options-card">
      <h3 className="dj-options-title">
        DJ Set Options
      </h3>
      <div className="dj-options-fields">
        <label className="dj-options-label">
          Min length (s)
          <input type="number" min={5} max={MAX_CLIP_LEN_SEC} key={`min_len-${rev}`} {...field('min_len')} disabled={disabled} className="form-input dj-options-input" />
        </label>
        <label className="dj-options-label">
          Max length (s)
          <input type="number" min={5} max={MAX_CLIP_LEN_SEC} key={`max_len-${rev}`} {...field('max_len')} disabled={disabled} className="form-input dj-options-input" />
        </label>
        <label className="dj-options-label">
          Max clips
          <input type="number" min={1} max={50} key={`max_clips-${rev}`} {...field('max_clips')} disabled={disabled} className="form-input dj-options-input" />
        </label>
      </div>
      <label className="dj-options-label dj-options-check">
        <input
          type="checkbox"
          checked={options.snap_to_bar}
          onChange={e => setOptions({ ...options, snap_to_bar: e.target.checked })}
          disabled={disabled}
        />
        Snap clip edges to the bar grid
      </label>
      {!isDemo() && (
        <label className="dj-options-label dj-options-check">
          <input
            type="checkbox"
            checked={telemetry}
            onChange={e => { setTelemetryEnabled(e.target.checked); setTelemetry(e.target.checked); }}
          />
          Help improve detection (store usage locally)
        </label>
      )}
      <span className="dj-options-hint">
        Audio-only detection of drops, build-ups and peaks. No API key needed. Renders use no captions or face tracking.
      </span>
    </div>
  );
};
