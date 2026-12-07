import React, { Suspense, lazy } from 'react';
import { Wrench } from 'lucide-react';
import type { AnalyzeResponse, ViralClip, BatchRenderProgress, SourcePrepProgress } from '../../types';

const ClipStudioSection = lazy(() =>
  import('../ClipStudioSection').then(m => ({ default: m.ClipStudioSection }))
);

export interface ClipStudioTabProps {
  isActive: boolean;
  result: AnalyzeResponse | null;
  url: string;
  isLocalhost: boolean;
  isDevUnlocked: boolean;
  activeClip: ViralClip | null;
  markedClipsList: ViralClip[];
  onStartRender: (settings: any) => void;
  isLaunchingRender: boolean;
  toggleMarkedClip: (clipId: string) => void;
  toggleAllMarkedClips: (forceSelect?: boolean) => void;
  batchProgress: BatchRenderProgress | null;
  sourcePrepProgress: SourcePrepProgress | null;
  onDismissProgress: () => void;
  onRetryClip: (clipIndex?: number) => void;
  onCancelRender: () => void;
  isCancellingRender: boolean;
  allowAppUpdates: boolean;
  onOpenCookiesModal: () => void;
  onBackToClips: () => void;
}

export const ClipStudioTab: React.FC<ClipStudioTabProps> = ({
  isActive,
  result,
  url,
  isLocalhost,
  isDevUnlocked,
  activeClip,
  markedClipsList,
  onStartRender,
  isLaunchingRender,
  toggleMarkedClip,
  toggleAllMarkedClips,
  batchProgress,
  sourcePrepProgress,
  onDismissProgress,
  onRetryClip,
  onCancelRender,
  isCancellingRender,
  allowAppUpdates,
  onOpenCookiesModal,
  onBackToClips,
}) => {
  if (!result) return null;

  return (
    <div style={{ display: isActive ? 'block' : 'none' }}>
      {!isLocalhost && !isDevUnlocked ? (
        <div
          className="glass-panel"
          style={{
            padding: '2.5rem 2rem',
            textAlign: 'center',
            background: 'var(--fill-lavender)',
            border: '1.5px solid var(--line)',
            maxWidth: '680px',
            margin: '2rem auto',
          }}
        >
          <div
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '64px',
              height: '64px',
              borderRadius: 0,
              background: 'var(--surface-muted)',
              border: '1px solid var(--ink)',
              marginBottom: '1.25rem',
            }}
          >
            <Wrench size={32} color="#d946ef" />
          </div>
          <h3
            style={{
              fontSize: '1.25rem',
              fontFamily: 'var(--font-sans)',
              fontWeight: 800,
              color: 'var(--ink)',
              marginBottom: '0.8rem',
              letterSpacing: 0,
            }}
          >
            🛠️ FITUR AUTO CLIPPER SEDANG DALAM PENINGKATAN
          </h3>
          <p
            style={{
              color: 'var(--ink)',
              fontSize: '0.92rem',
              lineHeight: 1.6,
              maxWidth: '540px',
              margin: '0 auto 1.5rem',
            }}
          >
            Fitur rendering &amp; auto-cropping video pada server deployment sedang dioptimasi untuk menghasilkan proses render yang lebih cepat dan bebas antrean. silahkan gunakan versi lokal (localhost) untuk mengakses fitur ini, atau tunggu hingga perbaikan selesai.
          </p>
          <div
            style={{
              padding: '1rem',
              background: 'var(--surface-muted)',
              border: '1px solid var(--line)',
              color: 'var(--ink)',
              fontSize: '0.85rem',
              lineHeight: 1.5,
              maxWidth: '540px',
              margin: '0 auto 1.8rem',
              textAlign: 'left',
            }}
          >
            ✨ <strong>Rekomendasi:</strong> Anda tetap dapat menikmati seluruh hasil deteksi momen viral, memutar segmen video, dan mengekspor daftar timestamp di <strong>Tab 02 // RECOMMENDED CLIPS</strong>.
          </div>
          <div
            style={{
              display: 'flex',
              justifyContent: 'center',
              alignItems: 'center',
              gap: '1rem',
              flexWrap: 'wrap',
            }}
          >
            <button
              type="button"
              className="glowing-btn"
              onClick={onBackToClips}
              style={{
                padding: '0.65rem 1.6rem',
                background: 'var(--primary)',
                color: 'var(--on-fill)',
                fontWeight: 800,
                fontSize: '0.88rem',
              }}
            >
              [ &lt;- KEMBALI KE TAB 02 // CLIPS ]
            </button>
          </div>
        </div>
      ) : (
        <Suspense
          fallback={
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                minHeight: '360px',
                color: 'var(--ink-muted)',
              }}
            >
              <span className="pulsing-text">Loading Studio Engine...</span>
            </div>
          }
        >
          <ClipStudioSection
            videoUrl={result.video_url || url}
            videoId={result.video_id}
            sourceType={result.source_type}
            allClips={result.clips}
            transcript={result.transcript || []}
            markedClips={markedClipsList}
            activeClip={activeClip}
            onStartRender={onStartRender}
            isRendering={isLaunchingRender}
            onToggleMarkClip={(clip) => toggleMarkedClip(`${clip.start_time}_${clip.end_time}`)}
            onToggleAllClips={toggleAllMarkedClips}
            batchProgress={batchProgress}
            sourcePrepProgress={sourcePrepProgress}
            onDismissProgress={onDismissProgress}
            onRetryClip={onRetryClip}
            onCancelRender={onCancelRender}
            isCancellingRender={isCancellingRender}
            allowAppUpdates={allowAppUpdates}
            onOpenCookiesModal={onOpenCookiesModal}
            onBackToClips={onBackToClips}
          />
        </Suspense>
      )}
    </div>
  );
};
