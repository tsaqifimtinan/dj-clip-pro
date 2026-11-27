#!/usr/bin/env python3
"""Evaluate the DJ moment detector on one set, using the same functions as /api/analyze mode="dj".

usage: python scripts/dj_eval.py <path-or-youtube-url> [--truth drops.txt] [--tolerance 4.0] [--top 10] [--out eval_out/]

--truth: one drop per line as mm:ss, h:mm:ss or seconds ('#' comments and blank lines ignored).
Exit code is 0 for any completed report, including misses. It is 2 when the source can't be fetched or decoded.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.dj_audio_service import (  # noqa: E402
    AudioDecodeError, DjConfig, Moment, NoMomentsFound, compute_features, extract_audio, heatmap_bonus, pick_moments,
)


def parse_ts(text: str) -> float:
    parts = [float(p) for p in text.strip().split(":")]
    if not 1 <= len(parts) <= 3:
        raise ValueError(f"bad timestamp: {text!r}")
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def fmt_ts(t: float) -> str:
    """Truncates like the app's clip titles ("Drop @ 00:44" for 44.98 s) and the snippet filenames."""
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def load_truth(path: Path) -> list[float]:
    lines = (ln.split("#", 1)[0].strip() for ln in path.read_text().splitlines())
    return sorted(parse_ts(ln) for ln in lines if ln)


@dataclass(frozen=True)
class EvalResult:
    hits: list[tuple[float, Moment | None]]     # per truth: the matching "drop" moment, or None
    near_non_drop: dict[float, Moment]          # truths missed as "drop" but found under another kind
    precision: float                            # top-N moments within tolerance of any truth / N
    recall: float                               # truths hit by a "drop" moment / #truths
    false_positives: list[Moment]               # top-N moments not within tolerance of any truth


def evaluate(moments: list[Moment], truth: list[float], tolerance: float) -> EvalResult:
    def near(m: Moment, t: float) -> bool:
        return abs(m.hook - t) <= tolerance

    hits: list[tuple[float, Moment | None]] = []
    near_non_drop: dict[float, Moment] = {}
    for t in truth:
        drop = min((m for m in moments if m.kind == "drop" and near(m, t)), key=lambda m: abs(m.hook - t), default=None)
        hits.append((t, drop))
        if drop is None:
            other = next((m for m in moments if near(m, t)), None)
            if other:
                near_non_drop[t] = other
    fps = [m for m in moments if not any(near(m, t) for t in truth)]
    precision = (len(moments) - len(fps)) / len(moments) if moments else 0.0
    recall = sum(1 for _, m in hits if m) / len(truth) if truth else 0.0
    return EvalResult(hits, near_non_drop, precision, recall, fps)


def resolve_source(src: str, proxy: str | None) -> tuple[Path, list[dict], str]:
    """(audio/video file, YouTube heatmap or [], label). Local paths are used in place; URLs go via the app's cache."""
    local = Path(src).expanduser()
    if local.exists():
        return local, [], local.name
    from backend.config import TEMP_DIR
    from backend.services.youtube_service import download_youtube_audio_file, fetch_video_metadata
    from backend.utils.text import extract_video_id
    vid = extract_video_id(src)
    if not vid:
        raise FileNotFoundError(f"not a file or YouTube URL: {src}")
    meta = fetch_video_metadata(f"https://www.youtube.com/watch?v={vid}", proxy, None)
    audio = download_youtube_audio_file(vid, TEMP_DIR, proxy, None)
    if audio is None:
        raise FileNotFoundError(f"YouTube audio download failed for {vid}")
    return audio, meta.get("heatmap") or [], f"{meta.get('title', vid)} [{vid}]"


def write_snippets(src: Path, moments: list[Moment], out_dir: Path, length: float = 20.0) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for rank, m in enumerate(moments, 1):
        mm, ss = divmod(int(m.hook), 60)
        dst = out_dir / f"{rank:02d}_{m.kind}_{mm:02d}{ss:02d}.mp3"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{m.start:.2f}", "-t", f"{length:.2f}", "-i", str(src),
                        "-vn", "-c:a", "libmp3lame", "-q:a", "4", str(dst)], check=True)
        paths.append(dst)
    return paths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="local audio/video file or YouTube URL")
    ap.add_argument("--truth", type=Path, help="known drops, one timestamp per line")
    ap.add_argument("--tolerance", type=float, default=4.0, help="seconds between hook and truth to count as a hit")
    ap.add_argument("--top", type=int, default=10, help="number of moments to detect (DjConfig.max_clips)")
    ap.add_argument("--out", type=Path, help="write a 20 s mp3 snippet per moment here")
    ap.add_argument("--proxy", help="proxy for YouTube downloads")
    args = ap.parse_args(argv)

    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    try:
        src, heatmap, label = resolve_source(args.source, args.proxy)
        timings["resolve/download"] = time.perf_counter() - t0
        with tempfile.TemporaryDirectory() as tmp:
            t = time.perf_counter()
            wav = extract_audio(src, Path(tmp) / "set.wav")
            timings["decode to 22 kHz mono"] = time.perf_counter() - t
            t = time.perf_counter()
            features = compute_features(wav)
            timings["features + beat tracking"] = time.perf_counter() - t
    except (FileNotFoundError, AudioDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except NoMomentsFound as e:
        print(f"source: {args.source}\nno moments: {e}")
        return 0

    t = time.perf_counter()
    try:
        moments = pick_moments(features, DjConfig(max_clips=args.top), heatmap_bonus(features, heatmap))
    except NoMomentsFound as e:
        print(f"no moments: {e}")
        moments = []
    timings["pick moments"] = time.perf_counter() - t

    print(f"source:   {label}")
    print(f"duration: {fmt_ts(features.duration)}   bpm: {features.bpm:.1f}   bars analysed: {len(features.bars)}"
          f"   heatmap blend: {'yes' if heatmap else 'no'}")
    print(f"\n{'rank':>4}  {'kind':5}  {'hook':>8}  {'start-end':>17}  {'score':>5}  {'bpm':>5}")
    for rank, m in enumerate(moments, 1):
        print(f"{rank:>4}  {m.kind:5}  {fmt_ts(m.hook):>8}  {fmt_ts(m.start):>8}-{fmt_ts(m.end):<8}  {m.score:>5}  {m.bpm:>5.1f}")

    if args.truth:
        r = evaluate(moments, load_truth(args.truth), args.tolerance)
        print(f"\ntruth (hit = a 'drop' hook within ±{args.tolerance:g}s):")
        for truth_t, m in r.hits:
            if m:
                print(f"  HIT   {fmt_ts(truth_t):>8}  <- rank {moments.index(m) + 1} at {fmt_ts(m.hook)} ({m.hook - truth_t:+.2f}s)")
            else:
                other = r.near_non_drop.get(truth_t)
                note = f"  (found as '{other.kind}' at {fmt_ts(other.hook)})" if other else ""
                print(f"  MISS  {fmt_ts(truth_t):>8}{note}")
        shown = f"precision@{len(moments)}" + (f" (top {args.top} requested)" if len(moments) < args.top else "")
        print(f"{shown}: {r.precision:.2f}   recall: {r.recall:.2f}")
        print("false positives: " + (", ".join(f"#{moments.index(m) + 1} {m.kind} {fmt_ts(m.hook)}"
                                               for m in r.false_positives) or "none"))

    if args.out and moments:
        t = time.perf_counter()
        paths = write_snippets(src, moments, args.out)
        timings["mp3 snippets"] = time.perf_counter() - t
        print(f"\nwrote {len(paths)} snippets to {args.out}/")

    print("\ntiming: " + "  ".join(f"{k} {v:.1f}s" for k, v in timings.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
