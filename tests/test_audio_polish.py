"""Render audio polish (fades + loudnorm): pure chain builder, two-pass contrast, real renders at an offset."""
import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.video_engine import _measure_loudness, build_audio_polish_chain
from test_dj_audio_service import SR as SYN_SR, _synth_track

PCM_SR = 48000
MEASURED = {"input_i": "-12.31", "input_tp": "-0.17", "input_lra": "13.30",
            "input_thresh": "-22.50", "target_offset": "-0.40"}


def _db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12))


def _pcm(path: Path, af: str | None = None, graph: str | None = None) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-i", str(path)]
    cmd += ["-filter_complex", graph, "-map", "[a_polished]"] if graph else (["-af", af] if af else [])
    cmd += ["-ac", "1", "-ar", str(PCM_SR), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32)


# ---- pure builder (no ffmpeg) ----------------------------------------------------------------------------

def test_both_off_returns_none():
    assert build_audio_polish_chain("[a]", 0.0, False, 20.0) is None


def test_fade_clamped_and_trim_under_stream_end():
    chain, label = build_audio_polish_chain("[a]", 5.0, False, 8.0)
    assert label == "[a_polished]" and chain.startswith("[a]")
    assert "atrim=end=7.950" in chain                       # 0.05 s under stream_end
    assert "afade=t=in:st=0:d=2.000" in chain               # 5.0 clamped to stream_end / 4
    assert "afade=t=out:st=5.950:d=2.000" in chain          # fade ends exactly at the trim
    assert "loudnorm" not in chain


def test_no_probe_result_skips_fade_keeps_loudnorm():
    chain, _ = build_audio_polish_chain("[a]", 0.3, True, None)
    assert "afade" not in chain and "atrim" not in chain
    assert "loudnorm=I=-14:TP=-1.5:LRA=11" in chain and "aresample=48000" in chain


def test_fade_only_without_probe_is_none():
    assert build_audio_polish_chain("[a]", 0.3, False, None) is None


def test_two_pass_is_one_constant_gain():
    chain, _ = build_audio_polish_chain("[a]", 0.0, True, None, MEASURED)
    assert chain == "[a]volume=-1.69dB[a_polished]"          # -14 - (-12.31); TP headroom (-1.5 dBTP) allows it


def test_two_pass_gain_capped_by_true_peak():
    hot = {**MEASURED, "input_i": "-15.31", "input_tp": "-0.20"}  # wants +1.31 dB, peaks allow only -1.30
    chain, _ = build_audio_polish_chain("[a]", 0.0, True, None, hot)
    assert "volume=-1.30dB" in chain


def test_two_pass_boost_capped_at_12db():
    quiet = {**MEASURED, "input_i": "-40.0", "input_tp": "-25.0"}  # wants +26 dB, peaks allow +23.5
    chain, _ = build_audio_polish_chain("[a]", 0.0, True, None, quiet)
    assert "volume=12.00dB" in chain


@pytest.mark.parametrize("bad_i", ["-inf", "nan", "inf", "garbage"])
def test_non_finite_measurement_skips_gain(bad_i, caplog):
    silent = {**MEASURED, "input_i": bad_i}
    assert build_audio_polish_chain("[a]", 0.0, True, None, silent) is None
    chain, _ = build_audio_polish_chain("[a]", 0.3, True, 10.0, silent)   # fades still apply
    assert "volume" not in chain and "nan" not in chain and "afade" in chain
    assert "Skipping loudness gain" in caplog.text


# ---- ffmpeg-backed ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def synth(tmp_path_factory) -> np.ndarray:
    return _synth_track(np.random.default_rng(0))


def test_two_pass_preserves_build_to_drop_contrast(synth, tmp_path):
    # Quiet pad straight into the drop: the worst case for dynamic loudnorm.
    drop_at = 8.0
    y = np.concatenate([synth[: int(drop_at * SYN_SR)], synth[int(44.98 * SYN_SR): int(57 * SYN_SR)]])
    wav = tmp_path / "pad_drop.wav"
    sf.write(wav, y, SYN_SR)
    d, w = int(drop_at * PCM_SR), 2 * PCM_SR
    contrast = lambda a: _db(a[d:d + w]) - _db(a[d - w:d])

    off = contrast(_pcm(wav))
    measured = _measure_loudness(["-i", str(wav)], [], "[0:a:0]", timeout=60)
    assert measured is not None
    two_pass = contrast(_pcm(wav, graph=build_audio_polish_chain("[0:a:0]", 0.0, True, None, measured)[0]))
    single = contrast(_pcm(wav, graph=build_audio_polish_chain("[0:a:0]", 0.0, True, None, None)[0]))
    print(f"\ncontrast dB: off={off:.1f} single-pass={single:.1f} two-pass={two_pass:.1f}")
    assert abs(two_pass - off) < 0.2      # one constant gain: contrast untouched
    assert off - single > 3.0          # documents why two-pass exists


@pytest.fixture(scope="module")
def long_upload(synth, tmp_path_factory):
    """90 s synthetic set as an uploaded MP4 (small video track to keep renders quick)."""
    from backend.config import UPLOADS_DIR
    d = tmp_path_factory.mktemp("render")
    sf.write(d / "a.wav", synth, SYN_SR)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dst = UPLOADS_DIR / "upload_a0d10f0115_polish_test.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25",
                    "-i", str(d / "a.wav"), "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", str(dst)], check=True)
    yield dst
    dst.unlink(missing_ok=True)


def _assert_faded(out: Path, expect_len: float):
    a = _pcm(out)
    n10, n50 = int(0.01 * PCM_SR), int(0.05 * PCM_SR)
    assert abs(len(a) / PCM_SR - expect_len) < 0.5, f"len {len(a)/PCM_SR:.2f}s, expected ~{expect_len}s"
    body = _db(a[-PCM_SR:-PCM_SR // 2])
    print(f"\n{out.name}: len={len(a)/PCM_SR:.2f}s first10ms={_db(a[:n10]):.1f} "
          f"body={body:.1f} last50ms={_db(a[-n50:]):.1f} last10ms={_db(a[-n10:]):.1f} dB")
    n1 = int(0.001 * PCM_SR)
    # A linear 0.3 s fade puts the final 10 ms ~35-45 dB under the body depending on content; the final 1 ms
    # must be essentially silent. Both prove the ramp lands on the clip's end, not the set's end.
    assert _db(a[:n10]) < body - 25          # fade-in at the clip start
    assert _db(a[-n10:]) < body - 30
    assert _db(a[-n1:]) < -70


def test_offset_clip_fades_at_clip_end(long_upload, tmp_path):
    from backend.video_engine import download_clip_segment, render_clip_to_mp4
    raw = download_clip_segment(f"/api/video/{long_upload.name}", 37.5, 58.1, "polish_test_raw.mp4")
    out = tmp_path / "offset.mp4"
    try:
        render_clip_to_mp4(raw, str(out), aspect_ratio="16:9", background_style="blurred",
                           enable_face_tracking=False, title_position="none", clip_duration=20.6,
                           hardware_accel="cpu", audio_fade_sec=0.3, loudnorm=True)
    finally:
        Path(raw).unlink(missing_ok=True)
    _assert_faded(out, 20.6)


def test_merged_render_fades_once_on_final_audio(long_upload):
    from backend.schemas.render import RenderSettingsModel
    from backend.services.render_service import RENDER_BATCHES, render_merged_batch_clips
    bid = "batch_polish_test"
    RENDER_BATCHES[bid] = {"batch_id": bid, "clips": [{"clip_index": 0, "status": "pending", "progress_percent": 0}]}
    settings = RenderSettingsModel(aspect_ratio="16:9", background_style="blurred", enable_face_tracking=False,
                                   subtitles_enabled=False, caption_style="none", title_position="none",
                                   hardware_accel="cpu", render_mode="merged", audio_fade_sec=0.3, loudnorm=True)
    clips = [{"start_time": 10.0, "end_time": 25.0, "title": "a"}, {"start_time": 50.0, "end_time": 65.0, "title": "b"}]
    try:
        asyncio.run(render_merged_batch_clips(bid, clips, settings, f"/api/video/{long_upload.name}"))
        status = RENDER_BATCHES[bid]["clips"][0]
        assert status["status"] == "completed", status
        out = Path(status["output_path"])
        _assert_faded(out, 30.0)
    finally:
        RENDER_BATCHES.pop(bid, None)
        if "out" in locals():
            out.unlink(missing_ok=True)


def test_probe_failures_fall_back_then_skip(monkeypatch):
    import backend.video_engine as ve

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("ffprobe", 10)

    def no_meta(*a, **k):
        raise FileNotFoundError("gone")

    monkeypatch.setattr(ve.subprocess, "run", boom)
    monkeypatch.setattr(ve, "get_video_file_metadata", no_meta)
    assert ve._probe_stream_end("/nope.mp4", 20.6) == 20.6       # last fallback: clip duration
    assert ve._probe_stream_end("/nope.mp4", 0.0) is None        # nothing left -> caller skips the fade
    assert ve.build_audio_polish_chain("[a]", 0.3, False, None) is None
