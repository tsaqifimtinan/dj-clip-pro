"""Run artifacts (docs/TELEMETRY_PLAN.md §2): what the detector saw and decided, one folder per analysis.

data/logs/runs/<run_id>/{manifest.json, candidates.parquet | candidates.jsonl.gz, shown.json}
Env: TELEMETRY_ENABLED (default on), TELEMETRY_DIR (default <repo>/data/logs).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import secrets
import shutil
import subprocess
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.config import ROOT_DIR, logger
from backend.services.dj_audio_service import (
    DETECTOR_VERSION, FEATURE_SCHEMA_VERSION, Candidates, DjConfig, Moment, SetFeatures, clip_window,
)


def enabled() -> bool:
    return os.environ.get("TELEMETRY_ENABLED", "1").strip().lower() not in ("0", "false", "off", "no")


def logs_dir() -> Path:
    return Path(os.environ.get("TELEMETRY_DIR") or ROOT_DIR / "data" / "logs")


def runs_dir() -> Path:
    return logs_dir() / "runs"


def new_run_id(now: datetime) -> str:
    return f"r_{now:%Y-%m-%dT%H-%M-%SZ}_{secrets.token_hex(2)}"


def config_hash(cfg: DjConfig) -> str:
    return hashlib.sha256(json.dumps(asdict(cfg), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@lru_cache(maxsize=1)
def git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT_DIR,
                             capture_output=True, text=True, timeout=2, check=True)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def sha256_file(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _num(x: Any) -> float | None:
    v = float(x)
    return None if math.isnan(v) or math.isinf(v) else v      # JSON has no NaN


def _write_candidates(folder: Path, rows: list[dict]) -> str:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        name = "candidates.jsonl.gz"
        with gzip.open(folder / name, "wt", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)
        return name
    name = "candidates.parquet"
    pq.write_table(pa.Table.from_pylist(rows), folder / name)
    return name


def write_run(*, set_id: str, source_kind: str, audio_sha256: str | None, features: SetFeatures,
              cfg: DjConfig, cands: Candidates, moments: list[Moment],
              timings_ms: dict[str, int | None]) -> str | None:
    """Write one run folder atomically. Returns run_id, or None when disabled or on any failure (never raises)."""
    if not enabled():
        return None
    try:
        return _write_run(set_id, source_kind, audio_sha256, features, cfg, cands, moments, timings_ms)
    except Exception:
        logger.warning("Run log not written; analysis result is unaffected", exc_info=True)
        return None


def _write_run(set_id: str, source_kind: str, audio_sha256: str | None, features: SetFeatures, cfg: DjConfig,
               cands: Candidates, moments: list[Moment], timings_ms: dict[str, int | None]) -> str:
    now = datetime.now(timezone.utc)
    run_id = new_run_id(now)
    rank = {m.cand_id: i for i, m in enumerate(moments, 1)}

    rows = []
    for k in range(len(features.bars)):
        start, end = clip_window(features, cfg, k)
        rows.append({
            "cand_id": k, "start": start, "end": end, "peak": round(float(features.bars[k]), 2),
            "heuristic_score": _num(cands.score[k]), "model_score": None,
            "rank": rank.get(k), "shown": k in rank,
            **{f"f_{name}": _num(col[k]) for name, col in cands.features.items()},
            "f_kind": cands.kinds[k],
        })
    shown = [{"rank": i, "cand_id": m.cand_id, "start": m.start, "end": m.end, "peak": m.hook,
              "score": m.score, "kind": m.kind, "title": m.title} for i, m in enumerate(moments, 1)]
    manifest = {
        "run_id": run_id,
        "set_id": set_id,
        "audio_sha256": audio_sha256,
        "duration_s": round(features.duration, 2),
        "source_kind": source_kind,
        "detector_version": DETECTOR_VERSION,
        "model_version": None,
        "config_hash": config_hash(cfg),
        "config": asdict(cfg),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "git_commit": git_commit(),
        "genre_profile": None,
        "timings_ms": timings_ms,
        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    root = runs_dir()
    root.mkdir(parents=True, exist_ok=True)
    # Built in a hidden sibling dir, then renamed: readers never see a half-written run.
    # ponytail: no fsync, so a power cut (not a process crash) can still lose the last run.
    tmp = Path(tempfile.mkdtemp(prefix=f".tmp_{run_id}_", dir=root))
    try:
        _write_candidates(tmp, rows)
        (tmp / "shown.json").write_text(json.dumps(shown, indent=2), encoding="utf-8")
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        os.rename(tmp, root / run_id)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return run_id


@lru_cache(maxsize=32)   # run folders never change after the rename
def _candidate_windows(run: Path) -> tuple[tuple[int, float, float, float | None], ...] | None:
    """(cand_id, start, end, heuristic_score) per candidate, or None if the run has no candidates file."""
    cols = ["cand_id", "start", "end", "heuristic_score"]
    if (run / "candidates.parquet").is_file():
        import pyarrow.parquet as pq
        rows = pq.read_table(run / "candidates.parquet", columns=cols).to_pylist()
    elif (run / "candidates.jsonl.gz").is_file():
        with gzip.open(run / "candidates.jsonl.gz", "rt", encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
    else:
        return None
    return tuple((int(r["cand_id"]), float(r["start"]), float(r["end"]), r["heuristic_score"]) for r in rows)


def nearest_candidate(run_id: str, start: float, end: float) -> tuple[int | None, int | None]:
    """(cand_id, score rank) of the candidate whose window is closest to [start, end] (|dstart| + |dend|).
    Rank is the 1-based position among ALL candidates by heuristic_score, so a low rank means "existed but
    ranked too low" and a far window means "never a candidate". (None, None) if the run is missing.
    run_id must already match RUN_ID_PATTERN (no path traversal)."""
    cands = _candidate_windows(runs_dir() / run_id)
    if not cands:
        return None, None
    best = min(cands, key=lambda c: abs(c[1] - start) + abs(c[2] - end))
    by_score = sorted(cands, key=lambda c: -(c[3] if c[3] is not None else -math.inf))   # stable: ties by cand_id
    return best[0], next(i for i, c in enumerate(by_score, 1) if c[0] == best[0])
