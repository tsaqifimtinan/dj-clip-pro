"""DJ mode for /api/analyze: audio-only moment detection streamed as the same SSE events + AnalyzeResponse."""
from __future__ import annotations

import asyncio
import re
import time
from collections import Counter
from pathlib import Path
from typing import AsyncIterator

from backend.config import TEMP_DIR, logger
from backend.schemas.analyze import AnalyzeRequest, AnalyzeResponse, DjOptions, HeatmapPoint, ViralClip
from backend.services.dj_audio_service import (
    AudioDecodeError, DjConfig, Moment, NoMomentsFound, compute_features, energy_curve, extract_audio,
    heatmap_bonus, load_features, pick_moments, save_features, score_bars,
)
from backend.services.telemetry.run_artifacts import sha256_file, write_run
from backend.services.gdrive_service import download_google_drive_video, is_google_drive_url
from backend.services.youtube_service import download_youtube_audio_file, fetch_video_metadata
from backend.utils.sse import _sse
from backend.utils.local_source import register_local_source, video_dims
from backend.utils.text import extract_video_id
from backend.video_engine import measure_clip_gain

ENGINE = "dj-audio-v1"


class SourceError(Exception):
    """Source could not be resolved or downloaded."""


def _progress(step: int, pct: int, overall: int, stage: str, detail: str) -> str:
    return _sse({"step": step, "step_progress": pct, "overall_progress": overall,
                 "stage": stage, "detail": detail, "message": detail, "model": ENGINE})


def _error(msg: str, status: int, code: str) -> str:
    return _sse({"error": msg, "status": status, "code": code})


def _features_path(video_id: str) -> Path:
    return TEMP_DIR / f"dj_features_{re.sub(r'[^A-Za-z0-9_-]', '_', video_id)}.npz"


def _to_clip(m: Moment, gain_db: float | None = None, rank: int | None = None) -> ViralClip:
    return ViralClip(
        title=m.title, start_time=m.start, end_time=m.end, hook_time=m.hook, virality_score=m.score,
        key_quotes=[], transcript="", title_suggestion=m.title, caption_suggestion="",
        hashtag_suggestion="#djset #dj", bpm=m.bpm, kind=m.kind, gain_db=gain_db, cand_id=m.cand_id, rank=rank,
    )


def _summary(moments: list[Moment]) -> str:
    n = Counter(m.kind for m in moments)
    return (f"{moments[0].bpm:.0f} BPM set: {n['drop']} drops, {n['build']} build-ups, {n['peak']} peaks "
            f"(audio-only detection). #djset #dj")


def _mock_result(request: AnalyzeRequest) -> AnalyzeResponse:
    moments = [
        Moment(52.5, 82.5, 60.0, 92, "drop", 128.0, "Drop @ 01:00"),
        Moment(172.5, 202.5, 180.0, 74, "build", 128.0, "Build-up @ 03:00"),
        Moment(292.5, 322.5, 300.0, 55, "peak", 128.0, "Peak @ 05:00"),
    ]
    heat = [HeatmapPoint(start_time=i * 30.0, end_time=(i + 1) * 30.0, value=v)
            for i, v in enumerate([.2, .9, .5, .4, .4, .8, .7, .6, .9, .3, .2, .1])]
    return AnalyzeResponse(
        video_id=extract_video_id(request.url) or "dj_mock", title="Mock DJ Set", channel="DJ Clip Pro",
        duration=360.0, heatmap=heat, summary=_summary(moments), clips=[_to_clip(m) for m in moments],
        transcript=[], model=ENGINE, video_url=None, source_type="youtube",
    )


async def dj_analyze_stream(request: AnalyzeRequest) -> AsyncIterator[str]:
    if (request.api_key or "").strip().lower() == "mock":
        yield _progress(4, 100, 98, "Mock DJ Analysis", "Returning 3 fixed moments (no download).")
        yield _sse({"done": True, "result": _mock_result(request).model_dump()})
        return
    try:
        async for event in _run(request):
            yield event
    except AudioDecodeError as e:
        yield _error(f"Could not decode the audio: {e}", 422, "decode_error")
    except NoMomentsFound as e:
        yield _error(f"No clip-worthy moments found: {e}", 422, "no_moments")
    except SourceError as e:
        yield _error(str(e), 400, "source_error")
    except Exception as e:  # unexpected: log with traceback, report 500 in-stream
        logger.exception("DJ analysis failed")
        yield _error(f"DJ analysis failed: {e}", 500, "internal")


async def _run(request: AnalyzeRequest) -> AsyncIterator[str]:
    from backend.routers.media import _find_video_file_on_disk   # lazy, same as analyze.py (import cycle)

    url = request.url.strip()
    heatmap: list[dict] = []
    src: Path | None = None
    yield _progress(1, 10, 5, "Resolving Source", "Resolving DJ set source...")
    if request.range_start is not None or request.range_end is not None:
        msg = "Search range is not supported in DJ mode yet; analyzing the whole set."
        logger.warning(f"DJ mode: ignoring range_start={request.range_start} range_end={request.range_end}")
        yield _sse({"warning": msg, "step": 1, "stage": "Range Ignored", "detail": msg, "message": msg})

    width = height = None
    if request.source_path:   # validated + resolved by the router (localhost, local install only)
        src = Path(request.source_path)
        video_id = register_local_source(src)   # from here on clients refer to it by id; the server owns the path
        title, channel, source_type, video_url = src.stem, "Local File", "local", f"/api/local-media/{video_id}"
        width, height = await asyncio.to_thread(video_dims, src)
    elif is_google_drive_url(url):
        src = await asyncio.to_thread(download_google_drive_video, url, None)
        video_id, title, channel, source_type = src.stem, src.stem, "Google Drive", "gdrive"
        video_url: str | None = f"/api/video/{src.name}"
    elif yt_id := extract_video_id(url):   # upload names (upload_*.ext) never match the YouTube id patterns
        meta = await asyncio.to_thread(fetch_video_metadata, f"https://www.youtube.com/watch?v={yt_id}",
                                       request.proxy, request.cookies)
        video_id, title, channel, source_type, video_url = yt_id, meta["title"], meta.get("channel", ""), "youtube", None
        heatmap = meta.get("heatmap") or []
    else:
        # Only files inside the app's upload/temp/export dirs; arbitrary server paths are not accepted.
        src = _find_video_file_on_disk(url)
        if not src:
            raise SourceError("DJ mode needs a YouTube URL, Google Drive link, or an uploaded file. File not found.")
        title = re.sub(r"^upload_[0-9a-f]+_", "", src.stem)   # strip the upload endpoint's unique prefix
        video_id, channel, source_type = src.stem, "Local Upload", "upload"
        video_url = f"/api/video/{src.name}"
    yield _progress(1, 100, 20, "Source Ready", f"Loaded \"{title[:45]}\"")

    cache = _features_path(video_id)
    features = await asyncio.to_thread(load_features, cache)
    timings_ms: dict[str, int | None] = {"decode": None, "features": None, "rank": None}   # None = cached
    if features is not None:
        yield _progress(3, 100, 75, "Cached Analysis", "Reusing cached audio features for this set.")
    else:
        if src is None:
            yield _progress(2, 30, 30, "Downloading Audio", "Downloading audio track from YouTube...")
            src = await asyncio.to_thread(download_youtube_audio_file, video_id, TEMP_DIR, request.proxy, request.cookies)
            if src is None:
                raise SourceError("Failed to download the YouTube audio track.")
        yield _progress(3, 20, 50, "Decoding Audio", "Decoding to mono 22 kHz...")
        wav = TEMP_DIR / f"{cache.stem}.wav"
        try:
            t0 = time.perf_counter()
            await asyncio.to_thread(extract_audio, src, wav)
            timings_ms["decode"] = round((time.perf_counter() - t0) * 1000)
            yield _progress(3, 60, 65, "Analyzing Set", "Beat tracking and scoring drops, build-ups and peaks...")
            t0 = time.perf_counter()
            features = await asyncio.to_thread(compute_features, wav)
            timings_ms["features"] = round((time.perf_counter() - t0) * 1000)
        finally:
            wav.unlink(missing_ok=True)   # ponytail: features (KBs) are the cache; the wav (~160 MB/h) is not kept
        await asyncio.to_thread(save_features, features, cache)

    cfg = DjConfig(**(request.dj or DjOptions()).model_dump())
    t0 = time.perf_counter()
    bonus = heatmap_bonus(features, heatmap)
    cands = score_bars(features, cfg, bonus)
    moments = pick_moments(features, cfg, cands=cands)
    timings_ms["rank"] = round((time.perf_counter() - t0) * 1000)
    yield _progress(4, 80, 92, "Moments Picked", f"Found {len(moments)} moments at {features.bpm:.0f} BPM.")

    # Loudness gain per clip, from native-rate audio only. Uploads are a 22 kHz mono analysis copy, so their
    # gain is measured at render time from the clip itself (POST /api/dj/measure-gain).
    audio_src = src or next(TEMP_DIR.glob(f"yt_audio_{video_id}.*"), None)
    native = None if source_type == "upload" else audio_src
    gains: list[float | None] = [None] * len(moments)
    if native is not None:
        yield _progress(4, 90, 96, "Measuring Loudness", "Measuring clip loudness (EBU R128)...")
        results = await asyncio.to_thread(
            lambda: [measure_clip_gain(native, m.start, m.end - m.start) for m in moments])
        gains = [r["gain_db"] if r else None for r in results]

    sha = await asyncio.to_thread(sha256_file, audio_src)
    # Every upload gets a fresh upload_<random>_ name; the audio hash gives one set_id per file across uploads.
    set_id = f"upload_{sha[:12]}" if source_type == "upload" and sha else video_id
    run_id = await asyncio.to_thread(
        write_run, set_id=set_id, source_kind=source_type, audio_sha256=sha, features=features,
        cfg=cfg, cands=cands, moments=moments, timings_ms=timings_ms)

    result = AnalyzeResponse(
        video_id=video_id, title=title, channel=channel, duration=round(features.duration, 2),
        heatmap=[HeatmapPoint(**p) for p in energy_curve(features)],
        summary=_summary(moments), clips=[_to_clip(m, g, i) for i, (m, g) in enumerate(zip(moments, gains), 1)], transcript=[],
        model=ENGINE, video_url=video_url, source_type=source_type,
        source_width=width, source_height=height, run_id=run_id, set_id=set_id,
    )
    logger.info(f"DJ analysis: {video_id} bpm={features.bpm:.1f} moments={len(moments)} heat_blend={bonus is not None}")
    yield _sse({"done": True, "result": result.model_dump()})
