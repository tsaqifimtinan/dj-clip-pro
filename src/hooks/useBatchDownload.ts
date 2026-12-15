import { useState, useCallback, useEffect, useRef } from 'react';
import type { AnalyzeResponse, ViralClip } from '../types';
import { getStoredCookies } from '../utils/cookieUtils';
import { sourceRoute } from '../utils/renderRouting';
import { trackClip } from '../shared/telemetry.ts';
import type { Translations } from '../locales/en';

export type BatchAspectRatio = '16:9' | '9:16';

export interface BatchDownloadStatus {
  job_id: string;
  state: 'running' | 'ready' | 'failed' | 'cancelled';
  done: number;
  total: number;
  succeeded: number;
  failed: number;
  error: string | null;
  archive_name: string;
  aspect_ratio: BatchAspectRatio;
}

interface UseBatchDownloadOptions {
  result: AnalyzeResponse | null;
  url: string;
  /** The browser renders uploads itself (per-clip download does too), so the server has nothing to slice. */
  browserOnly: boolean;
  setToastMessage: (msg: string | null) => void;
  setError: (err: string | null) => void;
  t: Translations;
}

/** "Download All (.zip)": POST starts a server job, status is polled, the finished ZIP downloads by itself. */
export function useBatchDownload({ result, url, browserOnly, setToastMessage, setError, t }: UseBatchDownloadOptions) {
  const [batchDownload, setBatchDownload] = useState<BatchDownloadStatus | null>(null);
  const pollRef = useRef<number | null>(null);

  const stopPolling = () => {
    if (pollRef.current !== null) window.clearInterval(pollRef.current);
    pollRef.current = null;
  };
  useEffect(() => stopPolling, []);   // unmount: stop polling; the server cancels once polls stop

  const startBatchDownload = useCallback(async (clips: ViralClip[], aspectRatio: BatchAspectRatio) => {
    if (!result || !clips.length || pollRef.current !== null || browserOnly) return;
    const source = sourceRoute(result, { url });
    // show the progress row (hides the buttons) before the POST returns, so a double click can't start two batches
    setBatchDownload({ job_id: '', state: 'running', done: 0, total: clips.length, succeeded: 0, failed: 0, error: null, archive_name: '', aspect_ratio: aspectRatio });
    try {
      const res = await fetch('/api/clips/batch-download', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...source.request,
          cookies: getStoredCookies() || undefined,
          aspect_ratio: aspectRatio,
          clips: clips.map(c => ({ start_time: c.start_time, end_time: c.end_time, title: c.title })),
        }),
      });
      const job: BatchDownloadStatus & { detail?: string } = await res.json();
      if (!res.ok) throw new Error(job.detail || t.results.batchDownloadFailed);
      setBatchDownload(job);

      pollRef.current = window.setInterval(async () => {
        try {
          const statusRes = await fetch(`/api/clips/batch-download/status/${job.job_id}`);
          if (!statusRes.ok) throw new Error(t.results.batchDownloadFailed);
          const s: BatchDownloadStatus = await statusRes.json();
          setBatchDownload(s);
          if (s.state === 'running') return;
          stopPolling();
          if (s.state === 'ready') {
            const a = document.createElement('a');
            a.href = `/api/clips/batch-download/download/${s.job_id}`;
            a.download = s.archive_name;
            document.body.appendChild(a);
            a.click();
            a.remove();
            setToastMessage(t.results.batchDownloadSummary(s.succeeded, s.total));
            // ponytail: the status doesn't say which clips failed, so a partial ZIP exports nothing
            if (s.succeeded === s.total) {
              for (const c of clips) trackClip(result, c, 'clip_export', { final_start: c.start_time, final_end: c.end_time, format: `zip_${aspectRatio}` });
            }
            window.setTimeout(() => setBatchDownload(null), 4000);
          } else {
            setBatchDownload(null);
            if (s.state === 'failed') setError(s.error || t.results.batchDownloadFailed);
          }
        } catch (err) {
          stopPolling();
          setBatchDownload(null);
          setError(err instanceof Error ? err.message : t.results.batchDownloadFailed);
        }
      }, 1000);
    } catch (err) {
      setBatchDownload(null);
      setError(err instanceof Error ? err.message : t.results.batchDownloadFailed);
    }
  }, [browserOnly, result, setError, setToastMessage, t, url]);

  const cancelBatchDownload = useCallback(async () => {
    const jobId = batchDownload?.job_id;
    stopPolling();
    setBatchDownload(null);
    if (jobId) {
      // best effort: if this request is lost the server still cancels once polling stops
      await fetch(`/api/clips/batch-download/cancel/${jobId}`, { method: 'POST' }).catch(() => undefined);
    }
    setToastMessage(t.results.batchDownloadCancelled);
  }, [batchDownload, setToastMessage, t]);

  return { batchDownload, batchDownloadUnavailable: browserOnly, startBatchDownload, cancelBatchDownload };
}
