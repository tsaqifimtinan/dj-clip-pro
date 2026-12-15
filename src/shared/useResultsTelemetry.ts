import { useCallback, useEffect, useRef } from 'react';
import type { AnalyzeResponse, ViralClip } from '../types';
import { trackClip, trackRunViewed } from './telemetry.ts';

const VISIBLE_RATIO = 0.5;
const VISIBLE_MS = 1000;
type CardRef = (el: HTMLElement | null) => (() => void) | undefined;

/**
 * Results page telemetry: run_viewed each time the page opens with a logged result, and clip_impression once per
 * clip per view, after the card is at least half visible for a full second. Returns `observeClip(clip)`, a ref
 * callback for clip cards. It is stable per clip, so the page's frequent re-renders don't restart the 1 s timer.
 */
export function useResultsTelemetry(result: AnalyzeResponse | null, isActive: boolean) {
  const resultRef = useRef(result);
  useEffect(() => { resultRef.current = result; }, [result]);   // before the effects below read it
  const seen = useRef(new Set<number>());                       // cand_ids impressed in this view
  const latest = useRef(new Map<number, ViralClip>());          // cand_id -> current clip (it may have been trimmed)
  const idOf = useRef(new WeakMap<Element, number>());
  const timers = useRef(new Map<Element, ReturnType<typeof setTimeout>>());
  const refs = useRef(new Map<number, CardRef>());
  const observer = useRef<IntersectionObserver | null>(null);
  const live = useRef(new Set<HTMLElement>());

  const runId = result?.run_id;
  useEffect(() => {
    if (!isActive || !runId) return;
    seen.current = new Set();                                   // a new view: impressions count again
    trackRunViewed(resultRef.current);
  }, [isActive, runId]);

  useEffect(() => {
    if (!isActive || !runId || typeof IntersectionObserver === 'undefined') return;
    const pending = timers.current;
    const io = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const id = idOf.current.get(entry.target);
        if (id === undefined) continue;
        if (entry.intersectionRatio < VISIBLE_RATIO) {
          clearTimeout(pending.get(entry.target));
          pending.delete(entry.target);
        } else if (!pending.has(entry.target) && !seen.current.has(id)) {
          pending.set(entry.target, setTimeout(() => {
            pending.delete(entry.target);
            const clip = latest.current.get(id);
            if (!clip || seen.current.has(id)) return;
            seen.current.add(id);
            trackClip(resultRef.current, clip, 'clip_impression');
          }, VISIBLE_MS));
        }
      }
    }, { threshold: [0, VISIBLE_RATIO] });
    observer.current = io;
    live.current.forEach(el => io.observe(el));                 // cards mounted before this effect ran
    return () => {
      io.disconnect();
      observer.current = null;
      pending.forEach(clearTimeout);
      pending.clear();
    };
  }, [isActive, runId]);

  return useCallback((clip: ViralClip): CardRef | undefined => {
    const id = clip.cand_id;
    if (id == null) return undefined;                           // manual clips: nothing to attribute
    latest.current.set(id, clip);
    let ref = refs.current.get(id);
    if (!ref) {
      ref = (el) => {
        if (!el) return undefined;
        idOf.current.set(el, id);
        live.current.add(el);
        observer.current?.observe(el);
        return () => {                                          // React 19 ref cleanup: card unmounted
          live.current.delete(el);
          observer.current?.unobserve(el);
          clearTimeout(timers.current.get(el));
          timers.current.delete(el);
        };
      };
      refs.current.set(id, ref);
    }
    return ref;
  }, []);
}
