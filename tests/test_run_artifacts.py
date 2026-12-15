"""Phase T1: run artifacts are written per DJ analysis and never change the detection result."""
import gzip
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.dj_audio_service import DjConfig, extract_audio
from backend.services.telemetry.run_artifacts import config_hash
from tests.test_dj_audio_service import SR, _synth_track


@pytest.fixture(scope="module")
def upload(tmp_path_factory):
    from backend.config import UPLOADS_DIR
    from backend.routers.dj_analyze import _features_path

    d = tmp_path_factory.mktemp("runlog")
    src = d / "set.wav"
    sf.write(src, _synth_track(np.random.default_rng(0)), SR)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    up = UPLOADS_DIR / "upload_7e1e3e7a01_runlog_test.wav"
    shutil.copy(extract_audio(src, d / "set_22k.wav"), up)
    yield up
    up.unlink(missing_ok=True)
    _features_path(up.stem).unlink(missing_ok=True)


def _analyze(upload: Path) -> dict:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.routers.analyze import router

    app = FastAPI()
    app.include_router(router)
    body = TestClient(app).post("/api/analyze", json={"url": upload.name, "mode": "dj"}).text
    events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
    return next(e["result"] for e in events if e.get("done"))


def _read_candidates(run: Path) -> list[dict]:
    if (run / "candidates.parquet").exists():
        import pyarrow.parquet as pq
        return pq.read_table(run / "candidates.parquet").to_pylist()
    with gzip.open(run / "candidates.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def test_logging_on_off_is_byte_identical_and_writes_run(upload, tmp_path, monkeypatch):
    monkeypatch.setenv("TELEMETRY_DIR", str(tmp_path))
    monkeypatch.setenv("TELEMETRY_ENABLED", "0")
    off = _analyze(upload)
    monkeypatch.setenv("TELEMETRY_ENABLED", "1")
    on = _analyze(upload)

    run_id = on.pop("run_id")
    assert off.pop("run_id") is None
    assert json.dumps(on, sort_keys=True).encode() == json.dumps(off, sort_keys=True).encode()

    runs = tmp_path / "runs"
    assert [p.name for p in runs.iterdir()] == [run_id]          # no leftover temp dir
    assert run_id.startswith("r_") and len(run_id.rsplit("_", 1)[1]) == 4
    run = runs / run_id
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["config_hash"] == config_hash(DjConfig(**manifest["config"]))
    assert len(manifest["audio_sha256"]) == 64
    assert manifest["run_id"] == run_id and manifest["set_id"] == on["set_id"] == f"upload_{manifest['audio_sha256'][:12]}"

    shown = json.loads((run / "shown.json").read_text())
    clips = on["clips"]
    assert [s["cand_id"] for s in shown] == [c["cand_id"] for c in clips]
    assert [s["rank"] for s in shown] == list(range(1, len(clips) + 1))

    rows = _read_candidates(run)
    assert [r["cand_id"] for r in rows] == list(range(len(rows))) and len(rows) > len(clips)
    by_id = {r["cand_id"]: r for r in rows}
    for rank, c in enumerate(clips, 1):
        r = by_id[c["cand_id"]]
        assert r["shown"] and r["rank"] == rank == c["rank"]
        assert (r["start"], r["end"], r["peak"]) == (c["start_time"], c["end_time"], c["hook_time"])
        assert round(r["heuristic_score"]) == c["virality_score"]
    assert sum(r["shown"] for r in rows) == len(clips)
    assert all(r["rank"] is None for r in rows if not r["shown"])
    assert {"f_low_db", "f_jump_db", "f_build_rise", "f_audio_score", "f_kind"} <= rows[0].keys()


def test_reupload_of_same_file_keeps_set_id(upload, tmp_path, monkeypatch):
    from backend.routers.dj_analyze import _features_path
    monkeypatch.setenv("TELEMETRY_DIR", str(tmp_path))
    monkeypatch.setenv("TELEMETRY_ENABLED", "1")
    again = upload.with_name("upload_0a0a0a0a0a_runlog_test.wav")   # same bytes, new upload prefix
    shutil.copy(upload, again)
    try:
        first, second = _analyze(upload), _analyze(again)
    finally:
        again.unlink(missing_ok=True)
        _features_path(again.stem).unlink(missing_ok=True)
    assert first["video_id"] != second["video_id"]
    assert first["set_id"] == second["set_id"] and first["set_id"].startswith("upload_")
    manifests = [json.loads((tmp_path / "runs" / r["run_id"] / "manifest.json").read_text()) for r in (first, second)]
    assert {m["set_id"] for m in manifests} == {first["set_id"]}


def test_logging_failure_never_breaks_analysis(upload, tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x")                                      # runs/ can't be created under a file
    monkeypatch.setenv("TELEMETRY_DIR", str(blocker))
    monkeypatch.setenv("TELEMETRY_ENABLED", "1")
    result = _analyze(upload)
    assert result["run_id"] is None and result["clips"]


def test_config_hash_is_stable():
    assert config_hash(DjConfig()) == config_hash(DjConfig())
    assert config_hash(DjConfig()) != config_hash(DjConfig(min_gap=31))
