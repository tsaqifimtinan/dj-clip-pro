"""POST /api/dj/measure-gain hardening + analysis-time gain_db for YouTube (native audio) vs uploads (None)."""
import asyncio
import io
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.config import TEMP_DIR
from backend.routers.media import router
from backend.video_engine import LOUDNORM_TP, measure_clip_gain
from test_dj_audio_service import SR as SYN_SR, _synth_track

client = TestClient(FastAPI(routes=router.routes))


def _wav(y: np.ndarray, sr: int = 48000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _post(data: bytes):
    before = set(TEMP_DIR.glob("measure_*"))
    r = client.post("/api/dj/measure-gain", files={"file": ("clip.wav", data, "audio/wav")})
    assert set(TEMP_DIR.glob("measure_*")) == before, "temp file must be deleted"
    return r


@pytest.fixture(scope="module")
def stereo_clip() -> np.ndarray:
    y = _synth_track(np.random.default_rng(0))[int(40 * SYN_SR):int(70 * SYN_SR)]
    return np.stack([y, y * 0.8], axis=1)


def test_loud_clip_matches_server_measurement_and_respects_tp(stereo_clip, tmp_path):
    data = _wav(stereo_clip, SYN_SR)
    r = _post(data)
    assert r.status_code == 200, r.text
    body = r.json()
    (tmp_path / "c.wav").write_bytes(data)
    assert body == measure_clip_gain(tmp_path / "c.wav")             # same function as the render/analysis path
    assert body["true_peak"] + body["gain_db"] <= LOUDNORM_TP + 0.01


def test_silent_input_returns_null_gain():
    r = _post(_wav(np.zeros((48000 * 5, 2), dtype=np.float32)))
    assert r.status_code == 200, r.text
    assert r.json()["gain_db"] is None


def test_oversize_rejected():
    assert _post(b"\0" * (30 * 1024 * 1024 + 1)).status_code == 413


def test_non_audio_rejected():
    assert _post(b"#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n").status_code == 422
    assert _post(b"RIFF\x00\x00\x00\x00WAVEjunk").status_code == 422


def test_too_long_rejected():
    assert _post(_wav(np.zeros(8000 * 121, dtype=np.float32), 8000)).status_code == 422


def _run_dj(url: str) -> dict:
    from backend.routers.dj_analyze import dj_analyze_stream
    from backend.schemas.analyze import AnalyzeRequest

    async def collect():
        return [e async for e in dj_analyze_stream(AnalyzeRequest(url=url, mode="dj"))]
    events = [json.loads(e[6:]) for e in asyncio.run(collect())]
    return next(e["result"] for e in events if e.get("done"))


def test_analysis_gain_youtube_native_vs_upload(tmp_path, monkeypatch):
    from backend.config import UPLOADS_DIR
    import backend.routers.dj_analyze as dj
    from backend.services.dj_audio_service import compute_features, extract_audio, save_features

    y = _synth_track(np.random.default_rng(0))
    src = tmp_path / "set.wav"
    sf.write(src, np.stack([y, y], axis=1), SYN_SR)
    feats = compute_features(extract_audio(src, tmp_path / "an.wav"))

    yt_id = "dJgAinTst01"
    yt_audio = TEMP_DIR / f"yt_audio_{yt_id}.wav"
    upload = UPLOADS_DIR / "upload_9a1e0b5f00_gain_test.wav"
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, yt_audio)
    shutil.copy(src, upload)
    save_features(feats, dj._features_path(yt_id))
    save_features(feats, dj._features_path(upload.stem))
    monkeypatch.setattr(dj, "fetch_video_metadata", lambda *a, **k: {"title": "t", "channel": "c", "heatmap": []})
    try:
        yt = _run_dj(f"https://www.youtube.com/watch?v={yt_id}")
        clip = yt["clips"][0]
        expect = measure_clip_gain(src, clip["start_time"], clip["end_time"] - clip["start_time"])
        assert clip["gain_db"] == expect["gain_db"] and clip["gain_db"] is not None
        assert all(c["gain_db"] is None for c in _run_dj(upload.name)["clips"])   # measured at render time
    finally:
        for p in (yt_audio, upload, dj._features_path(yt_id), dj._features_path(upload.stem)):
            p.unlink(missing_ok=True)


def test_one_clip_length_limit_everywhere():
    import re
    from pydantic import ValidationError
    from backend.schemas.analyze import MAX_CLIP_LEN_SEC, DjOptions
    assert MAX_CLIP_LEN_SEC == 120
    ts = (Path(__file__).resolve().parent.parent / "src/utils/djOptions.ts").read_text()
    assert int(re.search(r"MAX_CLIP_LEN_SEC = (\d+)", ts).group(1)) == MAX_CLIP_LEN_SEC   # UI clamp
    with pytest.raises(ValidationError):
        DjOptions(max_len=180)                                                            # analysis
    assert DjOptions(max_len=120).max_len == 120


def test_max_length_stereo_48k_clip_accepted():
    y = (np.random.default_rng(1).standard_normal((48000 * 120, 2)) * 0.1).astype(np.float32)
    data = _wav(y)
    assert 23.0e6 < len(data) < 23.1e6 < 30 * 2**20                   # ~23 MB, under the 30 MB cap
    r = _post(data)
    assert r.status_code == 200, r.text
    assert _post(_wav(np.zeros((48000 * 121, 2), dtype=np.float32))).status_code == 422
