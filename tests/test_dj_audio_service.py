import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.dj_audio_service import (
    AudioDecodeError, DjConfig, NoMomentsFound, analyze_set, compute_features, extract_audio,
    load_features, pick_moments, save_features,
)

SR = 44100                     # source rate; extract_audio must resample to 22050 mono
BPM = 128
BEAT = 60 / BPM
BAR = 4 * BEAT
DROP_BAR = 24                  # ground truth: drop at 45.0 s


def _synth_track(rng: np.random.Generator) -> np.ndarray:
    """16 bars quiet pad + hats, 8 bars noise riser + snare roll, 24 bars kick + bass drop."""
    n = int(48 * BAR * SR)
    t = np.arange(n) / SR
    y = 0.04 * sum(np.sin(2 * np.pi * f * t) for f in (220, 277, 330))

    def hit(at: float, sig: np.ndarray) -> None:
        i = int(at * SR)
        y[i:i + len(sig)] += sig[: n - i]

    hat = rng.standard_normal(int(0.03 * SR)) * np.exp(-np.linspace(0, 8, int(0.03 * SR))) * 0.05
    hat = np.diff(hat, prepend=0)                      # crude high-pass
    for b in range(int(48 * 4)):
        hit(b * BEAT + BEAT / 2, hat)

    riser_start, drop = 16 * BAR, DROP_BAR * BAR
    r = (t >= riser_start) & (t < drop)
    ramp = (t[r] - riser_start) / (drop - riser_start)
    y[r] += rng.standard_normal(r.sum()) * 0.25 * ramp ** 2
    snare = rng.standard_normal(int(0.05 * SR)) * np.exp(-np.linspace(0, 6, int(0.05 * SR))) * 0.15
    for bar in range(16, DROP_BAR):
        div = 1 if bar < 18 else 2 if bar < 20 else 4 if bar < 22 else 8   # roll gets denser
        for s in range(4 * div):
            hit(bar * BAR + s * BEAT / div, snare)

    kt = np.arange(int(0.35 * SR)) / SR
    kick = 0.8 * np.sin(2 * np.pi * np.cumsum(45 + 105 * np.exp(-kt / 0.03)) / SR) * np.exp(-kt / 0.15)
    bass = 0.4 * np.sin(2 * np.pi * 55 * kt[: int(BEAT / 2 * SR)])
    for b in range(DROP_BAR * 4, 48 * 4):
        hit(b * BEAT, kick)
        hit(b * BEAT + BEAT / 2, bass)
    return (y / np.abs(y).max() * 0.9).astype(np.float32)


@pytest.fixture(scope="module")
def track_wav(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("dj")
    src = d / "set.wav"
    y = _synth_track(np.random.default_rng(0))
    sf.write(src, np.stack([y, y], axis=1), SR)       # stereo 44.1k source
    return extract_audio(src, d / "set_22k.wav")


def test_extract_audio_is_mono_22050(track_wav: Path):
    info = sf.info(str(track_wav))
    assert (info.samplerate, info.channels) == (22050, 1)


def test_drop_detected_within_one_bar(track_wav: Path):
    cfg = DjConfig()
    moments = analyze_set(track_wav, cfg)
    top = moments[0]
    print(f"\nbpm={top.bpm} moments={[(m.title, m.kind, m.score, m.start, m.end) for m in moments]}")
    assert top.kind == "drop"
    assert abs(top.hook - DROP_BAR * BAR) <= BAR / 2     # spec: 1 bar; half catches off-by-one-bar
    assert top.title.startswith("Drop @ 00:4")
    assert abs(top.bpm - BPM) < 3
    for m in moments:
        assert cfg.min_len - 0.01 <= m.end - m.start <= cfg.max_len + 0.01
        assert m.start <= m.hook <= m.end
        assert 0 <= m.score <= 100
    # pre-roll keeps the build-up: clip starts ~4 bars before the drop
    assert abs((top.hook - top.start) - cfg.pre_roll_bars * BAR) <= BAR
    hooks = sorted(m.hook for m in moments)
    assert all(b - a >= cfg.min_gap for a, b in zip(hooks, hooks[1:]))


def test_quiet_intro_and_outro_yield_no_edge_moments(track_wav: Path):
    # The track opens with 16 bars of quiet pad. With the score floor off, nothing may anchor
    # in the first/last 2 detected bars (edge artifacts), and with it on, weak fallbacks are dropped.
    f = compute_features(track_wav)
    loose = pick_moments(f, DjConfig(min_score=1, max_clips=50, min_gap=5))
    assert all(f.bars[2] <= m.hook <= f.bars[-3] for m in loose), [m.title for m in loose]
    cfg = DjConfig()
    assert all(m.score >= cfg.min_score for m in pick_moments(f, cfg))


def test_features_cache_roundtrip(track_wav: Path, tmp_path: Path):
    f = compute_features(track_wav)
    save_features(f, tmp_path / "f.npz")
    g = load_features(tmp_path / "f.npz")
    assert pick_moments(f, DjConfig()) == pick_moments(g, DjConfig())


def test_silence_raises_no_moments(tmp_path: Path):
    wav = tmp_path / "silence.wav"
    sf.write(wav, np.zeros(22050 * 60, dtype=np.float32), 22050)
    with pytest.raises(NoMomentsFound):
        analyze_set(wav, DjConfig())


def test_garbage_raises_decode_error(tmp_path: Path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not audio at all" * 100)
    with pytest.raises(AudioDecodeError):
        extract_audio(bad, tmp_path / "out.wav")


def test_stale_feature_cache_is_recomputed_via_router(track_wav: Path):
    import json
    import shutil
    from dataclasses import asdict, replace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.config import UPLOADS_DIR
    from backend.routers.analyze import router
    from backend.routers.dj_analyze import _features_path
    from backend.services.dj_audio_service import FEATURES_CACHE_VERSION

    upload = UPLOADS_DIR / "upload_d1ca7e5700_cache_test.wav"
    cache = _features_path(upload.stem)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(track_wav, upload)
    stale = replace(compute_features(track_wav), bpm=1.0)          # obviously wrong value
    np.savez(cache, version=FEATURES_CACHE_VERSION - 1, **asdict(stale))
    try:
        app = FastAPI()
        app.include_router(router)
        body = TestClient(app).post("/api/analyze", json={
            "url": upload.name, "mode": "dj", "range_start": 10}).text
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        assert any("warning" in e for e in events), "range_start must surface a warning"
        result = next(e["result"] for e in events if e.get("done"))
        assert abs(result["clips"][0]["bpm"] - BPM) < 3            # recomputed, not the stale 1.0
        with np.load(cache) as z:
            assert int(z["version"]) == FEATURES_CACHE_VERSION and float(z["bpm"]) > 100
    finally:
        upload.unlink(missing_ok=True)
        cache.unlink(missing_ok=True)
