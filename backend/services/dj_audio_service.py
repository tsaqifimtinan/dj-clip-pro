"""DJ set moment detector: finds drops, build-ups and energy peaks from audio alone (no transcript, no LLM)."""
from __future__ import annotations

import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import librosa
import numpy as np
import soundfile as sf

from backend.utils.heatmap import get_average_heatmap_value

FEATURES_CACHE_VERSION = 1             # bump whenever compute_features output changes; stale caches are recomputed
DETECTOR_VERSION = "heuristic-1.0.0"   # bump when scoring/picking changes; recorded in every run log
FEATURE_SCHEMA_VERSION = 1             # bump when the logged f_* candidate columns change (score_bars features)
SR = 22050
N_FFT = 2048
HOP = 512
BLOCK = HOP * 2048                     # ~47.5 s of audio per streamed block
LOW_BAND = (20.0, 150.0)               # kick + sub-bass
# Calibration knobs: the raw value that maps to a full 1.0 component score.
JUMP_DB_FULL = 12.0                    # low-band jump at the drop
BREAKDOWN_DB_FULL = 12.0               # low-band dip during a breakdown
BUILD_Z_FULL = 6.0                     # summed z-score rise of rms + centroid + onset over the build
SILENCE_DB = -60.0
EDGE_BARS = 2

Kind = Literal["drop", "build", "peak"]


class AudioDecodeError(Exception):
    """ffmpeg/libsndfile could not decode the source."""


class NoMomentsFound(Exception):
    """Audio decoded, but nothing clip-worthy (silence, no beat grid, too short)."""


@dataclass(frozen=True)
class DjConfig:
    min_len: float = 20.0
    max_len: float = 45.0
    max_clips: int = 10
    min_gap: float = 30.0          # seconds between clip starts
    snap_to_bar: bool = True
    pre_roll_bars: int = 4         # include build-up before the drop
    post_roll_bars: int = 4
    w_drop: float = 0.45
    w_breakdown: float = 0.20
    w_build: float = 0.15
    w_peak: float = 0.20
    min_score: int = 25            # weaker moments are not returned as clips
    w_heatmap: float = 0.2         # YouTube "most replayed" blend, when available


@dataclass(frozen=True)
class SetFeatures:
    """Bar-level features. Small (a few KB per hour), so cache this and re-run pick_moments when options change."""
    duration: float
    bpm: float
    bars: np.ndarray               # bar start times (s)
    low_db: np.ndarray             # per bar
    rms_db: np.ndarray
    centroid: np.ndarray
    onset: np.ndarray


@dataclass(frozen=True)
class Moment:
    start: float
    end: float
    hook: float                    # the drop / peak bar itself
    score: int                     # 0-100
    kind: Kind
    bpm: float
    title: str
    cand_id: int | None = None     # bar index = candidate id in the run log


@dataclass(frozen=True)
class Candidates:
    """Every bar is a candidate; pick_moments keeps the best ones. Logged in full as training data."""
    score: np.ndarray              # ranking score 0-100 per bar (heatmap-blended when a heatmap is given)
    kinds: list[Kind]
    features: dict[str, np.ndarray]   # per-bar raw features, logged as f_<name>


def extract_audio(src: Path, out_wav: Path) -> Path:
    """Decode any ffmpeg-readable audio/video to mono 22050 Hz 16-bit wav."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src),
           "-vn", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out_wav)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except FileNotFoundError as e:
        raise AudioDecodeError("ffmpeg not found on PATH") from e
    except subprocess.CalledProcessError as e:
        last = (e.stderr.strip().splitlines() or ["unknown error"])[-1]
        raise AudioDecodeError(f"ffmpeg failed to decode {src.name}: {last}") from e
    return out_wav


def analyze_set(wav: Path, cfg: DjConfig) -> list[Moment]:
    return pick_moments(compute_features(wav), cfg)


def compute_features(wav: Path) -> SetFeatures:
    """Stream the wav in ~47 s blocks; only per-frame feature vectors (~4 floats / 23 ms) are kept in memory."""
    freqs = librosa.fft_frequencies(sr=SR, n_fft=N_FFT)
    lo_bins = (freqs >= LOW_BAND[0]) & (freqs <= LOW_BAND[1])
    mel_fb = librosa.filters.mel(sr=SR, n_fft=N_FFT, n_mels=64)
    tail = np.zeros(N_FFT - HOP, dtype=np.float32)   # carries STFT context across blocks
    prev_mel: np.ndarray | None = None
    low, rms, cent, onset = [], [], [], []
    n_samples = 0
    try:
        for block in sf.blocks(str(wav), blocksize=BLOCK, dtype="float32"):
            if block.ndim > 1:
                block = block.mean(axis=1)
            n_samples += len(block)
            y = np.concatenate([tail, block])
            tail = y[-(N_FFT - HOP):]
            if len(y) < N_FFT:
                continue
            S = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP, center=False))
            P = S ** 2
            low.append(P[lo_bins].sum(axis=0))
            rms.append(librosa.feature.rms(S=S, frame_length=N_FFT)[0])
            cent.append(librosa.feature.spectral_centroid(S=S, sr=SR)[0])
            mel = librosa.power_to_db(mel_fb @ P, top_db=None)
            prev = mel[:, :1] if prev_mel is None else prev_mel
            onset.append(np.maximum(0.0, np.diff(mel, axis=1, prepend=prev)).mean(axis=0))
            prev_mel = mel[:, -1:]
    except sf.LibsndfileError as e:
        raise AudioDecodeError(f"cannot read {wav.name}: {e}") from e

    duration = n_samples / SR
    if not rms:
        raise NoMomentsFound("audio is empty")
    low_f, rms_f, cent_f, onset_f = (np.concatenate(a) for a in (low, rms, cent, onset))
    rms_db_f = 20 * np.log10(rms_f + 1e-9)
    if np.percentile(rms_db_f, 95) < SILENCE_DB:
        raise NoMomentsFound("audio is silent")

    # Frame i's window is centred on sample i*HOP - (N_FFT/2 - HOP) because the first block is left-padded.
    shift = (N_FFT // 2 - HOP) / SR
    frame_t = np.arange(len(rms_f)) * HOP / SR - shift
    # beat_track's own tempo estimate builds a whole-set tempogram (4 GB for 1 h), so estimate per ~60 s window
    # and hand it the median. ponytail: one tempo for the whole set; big tempo changes need per-section beat tracks.
    win = int(60 * SR / HOP)
    tempos = [librosa.feature.tempo(onset_envelope=onset_f[i:i + win], sr=SR, hop_length=HOP)[0]
              for i in range(0, max(len(onset_f) - win, 0) + 1, win)]
    tempo = float(np.median(tempos))
    _, beats = librosa.beat.beat_track(onset_envelope=onset_f, sr=SR, hop_length=HOP, bpm=tempo, units="time")
    beats = beats - shift
    if len(beats) < 16:
        raise NoMomentsFound("no stable beat grid (needs a steady 4/4 kick)")

    low_db_f = 10 * np.log10(low_f + 1e-10)
    beat_idx = np.clip(np.searchsorted(frame_t, beats), 1, len(frame_t) - 1)
    beat_jump = low_db_f[beat_idx] - low_db_f[beat_idx - 1]
    # Downbeat phase: drops land on bar 1, so pick the phase with the strongest low-band jumps.
    phase = int(np.argmax([np.maximum(beat_jump[p::4], 0).sum() for p in range(4)]))
    bars = beats[phase::4]

    edges = np.clip(np.searchsorted(frame_t, bars), 0, len(frame_t) - 1)
    def per_bar(x: np.ndarray) -> np.ndarray:
        sums = np.add.reduceat(x, edges)
        counts = np.diff(np.append(edges, len(x)))
        return sums / np.maximum(counts, 1)

    return SetFeatures(
        duration=duration,
        bpm=tempo,
        bars=bars,
        low_db=10 * np.log10(per_bar(low_f) + 1e-10),
        rms_db=per_bar(rms_db_f),
        centroid=per_bar(cent_f),
        onset=per_bar(onset_f),
    )


def save_features(f: SetFeatures, path: Path) -> None:
    np.savez(path, version=FEATURES_CACHE_VERSION, **asdict(f))


def load_features(path: Path) -> SetFeatures | None:
    """None when the cache is missing, unreadable, or from another FEATURES_CACHE_VERSION (caller recomputes)."""
    try:
        with np.load(path) as z:
            if "version" not in z.files or int(z["version"]) != FEATURES_CACHE_VERSION:
                return None
            return SetFeatures(**{k: (float(z[k]) if z[k].ndim == 0 else z[k]) for k in z.files if k != "version"})
    except (OSError, ValueError, KeyError, TypeError):
        return None


def energy_curve(f: SetFeatures, points: int = 100) -> list[dict]:
    """Bar loudness resampled to `points` buckets, 0-1, in the HeatmapPoint shape."""
    edges = np.linspace(0, f.duration, points + 1)
    level = np.interp((edges[:-1] + edges[1:]) / 2, f.bars, f.rms_db)
    lo, hi = np.percentile(f.rms_db, 5), f.rms_db.max()
    value = np.clip((level - lo) / (hi - lo + 1e-9), 0, 1)
    return [{"start_time": round(float(a), 2), "end_time": round(float(b), 2), "value": round(float(v), 3)}
            for a, b, v in zip(edges[:-1], edges[1:], value)]


def heatmap_bonus(f: SetFeatures, heatmap: list[dict]) -> np.ndarray | None:
    """Per-bar 0-1 YouTube "most replayed" value for pick_moments' bar_bonus, or None without a heatmap."""
    if not heatmap:
        return None
    bar_len = 240.0 / f.bpm
    return np.array([get_average_heatmap_value(float(t), float(t) + bar_len, heatmap) for t in f.bars])


def _robust_z(x: np.ndarray) -> np.ndarray:
    mad = np.median(np.abs(x - np.median(x))) * 1.4826
    return (x - np.median(x)) / (mad + 1e-9)


def _mean(x: np.ndarray, a: int, b: int) -> float:
    seg = x[max(a, 0):max(min(b, len(x)), 0)]
    return float(seg.mean()) if len(seg) else float("nan")


def bar_scores(f: SetFeatures, cfg: DjConfig) -> tuple[np.ndarray, list[Kind], dict[str, np.ndarray]]:
    """Score every bar 0-100, label it with its dominant component, and return the raw (uncapped) components."""
    n = len(f.bars)
    energy = _robust_z(f.rms_db) + _robust_z(f.centroid) + _robust_z(f.onset)
    # Edge-pad: rms_db is negative, so zero-padding made the first/last bars look loud.
    smooth = np.convolve(np.pad(f.rms_db, 4, mode="edge"), np.ones(8) / 8, mode="same")[4:-4]
    peak = np.argsort(np.argsort(smooth)) / max(n - 1, 1)          # percentile rank 0-1
    peak[:EDGE_BARS] = peak[-EDGE_BARS:] = 0.0                      # no fallback peaks on the fade-in / fade-out

    scores = np.zeros(n)
    jumps, rises, dips = np.zeros(n), np.zeros(n), np.zeros(n)
    kinds: list[Kind] = []
    idx = np.arange(16)
    for k in range(n):
        # Sharp + sustained: both bars after the line beat both bars before it. Averages smear across bar k±1.
        jump = f.low_db[k:k + 2].min() - f.low_db[k - 2:k].max() if 2 <= k < n - 1 else 0.0
        J = np.clip(jump / JUMP_DB_FULL, 0, 1)

        rise = 0.0
        for w in (8, 16):                                           # build over the 8-16 bars before
            if k >= w:
                rise = max(rise, np.polyfit(idx[:w], energy[k - w:k], 1)[0] * w)
        B = np.clip(rise / BUILD_Z_FULL, 0, 1)

        dip = min(_mean(f.low_db, k - 24, k - 8), _mean(f.low_db, k, k + 8)) - _mean(f.low_db, k - 8, k)
        BRK = np.clip(np.nan_to_num(dip) / BREAKDOWN_DB_FULL, 0, 1)
        jumps[k], rises[k], dips[k] = jump, rise, dip

        parts = {
            "drop": cfg.w_drop * J * (0.5 + 0.5 * B) + cfg.w_breakdown * BRK,
            "build": cfg.w_build * B,
            "peak": cfg.w_peak * peak[k],
        }
        total_w = cfg.w_drop + cfg.w_breakdown + cfg.w_build + cfg.w_peak
        scores[k] = 100 * sum(parts.values()) / total_w
        kinds.append(max(parts, key=parts.get))  # type: ignore[arg-type]
    return scores, kinds, {"jump_db": jumps, "build_rise": rises, "breakdown_dip_db": dips, "peak_rank": peak}


def score_bars(f: SetFeatures, cfg: DjConfig, bar_bonus: np.ndarray | None = None) -> Candidates:
    """bar_bonus: optional 0-1 per bar (e.g. YouTube most-replayed), blended in at cfg.w_heatmap."""
    if f.duration < cfg.min_len:
        raise NoMomentsFound(f"set is shorter than min_len ({f.duration:.0f}s < {cfg.min_len:.0f}s)")
    audio, kinds, parts = bar_scores(f, cfg)
    scores = audio
    if bar_bonus is not None:
        scores = (1 - cfg.w_heatmap) * scores + cfg.w_heatmap * 100 * np.clip(bar_bonus, 0, 1)
    heat = np.full(len(f.bars), np.nan) if bar_bonus is None else np.asarray(bar_bonus, dtype=float)
    features = {"low_db": f.low_db, "rms_db": f.rms_db, "centroid": f.centroid, "onset": f.onset,
                **parts, "audio_score": audio, "heatmap": heat}
    return Candidates(score=scores, kinds=kinds, features=features)


def clip_window(f: SetFeatures, cfg: DjConfig, k: int) -> tuple[float, float]:
    """(start, end) of the clip bar k would become if picked."""
    t = float(f.bars[k])
    bar_len = 240.0 / f.bpm

    def bar_at(i: int) -> float:
        if cfg.snap_to_bar and 0 <= i < len(f.bars):
            return float(f.bars[i])
        return t + (i - k) * bar_len

    start = max(0.0, bar_at(k - cfg.pre_roll_bars))
    end_i = k + cfg.post_roll_bars
    while bar_at(end_i) - start < cfg.min_len:
        end_i += 1
    end = min(bar_at(end_i), start + cfg.max_len, f.duration)
    start = max(0.0, min(start, end - cfg.min_len))
    return round(start, 2), round(end, 2)


def pick_moments(f: SetFeatures, cfg: DjConfig, bar_bonus: np.ndarray | None = None,
                 cands: Candidates | None = None) -> list[Moment]:
    """Best bars, at least min_gap apart. Pass cands (from score_bars) to reuse a scoring pass."""
    if cands is None:
        cands = score_bars(f, cfg, bar_bonus)
    scores, kinds = cands.score, cands.kinds
    labels = {"drop": "Drop", "build": "Build-up", "peak": "Peak"}

    picked: list[Moment] = []
    for k in np.argsort(-scores, kind="stable"):
        if len(picked) >= cfg.max_clips or scores[k] < cfg.min_score:
            break
        t = float(f.bars[k])
        if any(abs(t - m.hook) < cfg.min_gap for m in picked):
            continue
        start, end = clip_window(f, cfg, int(k))
        mm, ss = divmod(int(t), 60)
        picked.append(Moment(
            start=start, end=end, hook=round(t, 2),
            score=int(round(scores[k])), kind=kinds[k], bpm=round(f.bpm, 1),
            title=f"{labels[kinds[k]]} @ {mm:02d}:{ss:02d}", cand_id=int(k),
        ))
    if not picked:
        raise NoMomentsFound("no bar scored above min_score")
    return picked
