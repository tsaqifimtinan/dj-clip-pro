import React from 'react';
import type { AnalysisMode, DjOptions } from '../types';
import { MAX_CLIP_LEN_SEC, normalizeDjOptions } from '../utils/djOptions';

const card: React.CSSProperties = {
  display: 'flex', flexDirection: 'column', gap: '1rem', padding: '1.25rem', borderRadius: 0,
  background: 'rgba(255, 255, 255, 0.02)', border: '1px solid var(--border-color)',
};
const label: React.CSSProperties = { fontSize: '0.875rem', fontWeight: 600, color: 'var(--text-secondary)' };
const hint: React.CSSProperties = { fontSize: '0.72rem', color: 'var(--text-muted)', lineHeight: 1.4 };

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
    <div style={card} id="dj-options-card">
      <h3 style={{ fontSize: '0.9rem', color: 'var(--secondary)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', margin: 0 }}>
        DJ Set Options
      </h3>
      <div style={{ display: 'flex', gap: '1.25rem', flexWrap: 'wrap' }}>
        <label style={{ ...label, display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
          Min length (s)
          <input type="number" min={5} max={MAX_CLIP_LEN_SEC} key={`min_len-${rev}`} {...field('min_len')} disabled={disabled} className="form-input" style={{ width: '110px', padding: '0.5rem 0.75rem' }} />
        </label>
        <label style={{ ...label, display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
          Max length (s)
          <input type="number" min={5} max={MAX_CLIP_LEN_SEC} key={`max_len-${rev}`} {...field('max_len')} disabled={disabled} className="form-input" style={{ width: '110px', padding: '0.5rem 0.75rem' }} />
        </label>
        <label style={{ ...label, display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
          Max clips
          <input type="number" min={1} max={50} key={`max_clips-${rev}`} {...field('max_clips')} disabled={disabled} className="form-input" style={{ width: '110px', padding: '0.5rem 0.75rem' }} />
        </label>
      </div>
      <label style={{ ...label, display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
        <input
          type="checkbox"
          checked={options.snap_to_bar}
          onChange={e => setOptions({ ...options, snap_to_bar: e.target.checked })}
          disabled={disabled}
        />
        Snap clip edges to the bar grid
      </label>
      <span style={hint}>
        Audio-only detection of drops, build-ups and peaks. No API key needed. Renders use no captions or face tracking.
      </span>
    </div>
  );
};
