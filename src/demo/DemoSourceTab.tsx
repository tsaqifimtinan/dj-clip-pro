import { useRef, useSyncExternalStore } from 'react';
import { createPortal, flushSync } from 'react-dom';
import type { SourceInputTabProps } from '../components/tabs/SourceInputTab';
import { useLanguage } from '../locales';
import { formatSeconds } from '../utils/formatUtils';
import { setSelectedSet, videoUrl } from './demoState';
import { RequestDemoButton } from './RequestDemoButton';
import { DEMO_SETS, type DemoSet } from './sets';

const onDomChange = (notify: () => void) => {
  const observer = new MutationObserver(notify);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => observer.disconnect();
};

/** An element another component renders, or null while it is not on screen. Portals into these leave AppHeader, AppFooter
 *  and RecommendedClipsTab untouched. */
const useElement = (selector: string) => useSyncExternalStore(onDomChange, () => document.querySelector(selector));

/** Stands in for SourceInputTab in the demo: pick a recorded set instead of uploading or pasting a URL. */
export function DemoSourceTab(props: SourceInputTabProps) {
  const { isActive, onSubmit, loading, error, setSourceMode, setAnalysisMode, setUploadedVideoFile, setUploadedVideoInfo } = props;
  const { t } = useLanguage();
  const formRef = useRef<HTMLFormElement>(null);

  const logo = useElement('.app-header .header-logo > div');
  const nav = useElement('.app-header .header-nav');
  const results = useElement('.dashboard-grid');
  const footer = useElement('.app-footer-inner');

  const pick = (set: DemoSet) => {
    setSelectedSet(set.id);
    // An "already uploaded" video sends the normal analyze flow straight to /api/analyze.
    // flushSync so the submit below runs the handler that already sees this state.
    flushSync(() => {
      setAnalysisMode('dj');
      setSourceMode('upload');
      setUploadedVideoFile(null);
      setUploadedVideoInfo({
        videoId: `upload_${set.id}`, filename: set.title, savedName: '', duration: set.duration,
        videoUrl: videoUrl(set.id), filePath: '', width: 0, height: 0,
      });
    });
    formRef.current?.requestSubmit();
  };

  return (
    <>
      {logo && createPortal(<span className="meta-badge">Interactive demo on pre-analyzed sets</span>, logo)}
      {nav && createPortal(<RequestDemoButton className="header-nav-btn" />, nav)}
      {footer && createPortal(
        <p>
          <strong>How it works:</strong> this demo replays pre-analyzed sets. The real engine runs locally on your computer.{' '}
          <a href="https://github.com/tsaqifimtinan/dj-clip-pro" target="_blank" rel="noopener noreferrer" className="app-footer-credit">
            View the code on GitHub
          </a>
        </p>,
        footer,
      )}
      {results && createPortal(
        <section className="glass-panel" style={{ gridColumn: '1 / -1' }}>
          <h2 className="heading-24">Want this for your own sets?</h2>
          <p className="body-16" style={{ color: 'var(--ink-muted)', margin: 'var(--space-10) 0 var(--space-20)' }}>
            This demo replays a recorded analysis. Ask for a demo with your own set.
          </p>
          <RequestDemoButton className="glowing-btn big-render-cta" />
        </section>,
        results,
      )}

      <section className="glass-panel source-panel" style={{ display: isActive ? 'block' : 'none' }}>
        <form ref={formRef} onSubmit={onSubmit}>
          <h2 className="heading-24" style={{ marginBottom: 'var(--space-20)' }}>Choose a sample set</h2>
          <div className="clips-list">
            {DEMO_SETS.map((set) => (
              <button
                key={set.id}
                type="button"
                className="clip-card"
                onClick={() => pick(set)}
                disabled={loading}
                style={{ textAlign: 'left', color: 'var(--ink)' }}
              >
                <img
                  src={`/demo/${set.id}/poster.jpg`}
                  alt=""
                  style={{ width: '100%', aspectRatio: '16 / 9', objectFit: 'cover', background: 'var(--page)' }}
                />
                <span className="clip-title">{set.title}</span>
                <span className="body-16" style={{ color: 'var(--ink-muted)' }}>{set.artist}</span>
                <span style={{ display: 'flex', gap: 'var(--space-10)' }}>
                  <span className="meta-badge">{set.bpm} BPM</span>
                  <span className="timestamp-pill">{formatSeconds(set.duration)}</span>
                </span>
              </button>
            ))}
          </div>
        </form>
      </section>

      {error && (
        <section className="glass-panel" role="alert" style={{ borderColor: 'var(--error)', background: 'var(--error-soft)' }}>
          <h3 className="heading-20" style={{ color: 'var(--error)' }}>{t.errors.analysisFailed}</h3>
          <p className="body-16">{error}</p>
        </section>
      )}
    </>
  );
}
