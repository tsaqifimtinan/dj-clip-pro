"""Phase T2: POST /api/telemetry/events -> data/logs/events/YYYY-MM-DD.jsonl."""
import gzip
import json
import multiprocessing as mp
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.telemetry import run_artifacts
from backend.services.telemetry.writer import SeenIds, append_events

RUN_ID = "r_2026-12-15T06-50-41Z_2505"


def _event(type_: str = "clip_keep", **kw) -> dict:
    base = {"event_id": str(uuid.uuid4()), "ts": "2026-12-15T07:00:00Z", "session_id": "s1",
            "run_id": RUN_ID, "set_id": "upload_demo", "app_version": "0.0.0", "type": type_}
    if type_.startswith("clip_"):
        base["clip"] = {"clip_id": f"{RUN_ID}:1", "cand_id": 24, "rank": 1, "start": 37.5, "end": 67.5, "score": 81.2}
    return {**base, **kw}


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.routers import telemetry

    monkeypatch.setenv("TELEMETRY_DIR", str(tmp_path))
    monkeypatch.setenv("TELEMETRY_ENABLED", "1")
    monkeypatch.setattr(telemetry, "_seen", SeenIds())
    run_artifacts._candidate_windows.cache_clear()
    app = FastAPI()
    app.include_router(telemetry.router)
    return TestClient(app)


def _lines(root: Path) -> list[dict]:
    return [json.loads(line) for f in sorted((root / "events").glob("*.jsonl")) for line in f.read_text().splitlines()]


def _post(client, events: list) -> dict:
    r = client.post("/api/telemetry/events", json={"events": events})
    assert r.status_code == 202, r.text
    return r.json()


def test_dedupe_within_and_across_batches(client, tmp_path):
    a, b = _event(), _event("run_viewed", n_shown=10)
    assert _post(client, [a, b, a]) == {"written": 2, "dropped": 0}
    assert _post(client, [a, b]) == {"written": 0, "dropped": 0}           # retry / sendBeacon double-fire
    lines = _lines(tmp_path)
    assert [l["event_id"] for l in lines] == [a["event_id"], b["event_id"]]
    assert all("received_at" in l for l in lines)


def test_invalid_events_are_dropped_not_the_batch(client, tmp_path):
    good = [_event(), _event("clip_reject", reason="boring")]
    bad = [_event("clip_reject", reason="meh"), "not an object", _event("run_viewed"),   # missing n_shown
           _event(run_id="../../etc")]                                                 # path traversal
    assert _post(client, [bad[0], good[0], bad[1], bad[2], good[1], bad[3]]) == {"written": 2, "dropped": 4}
    assert [l["event_id"] for l in _lines(tmp_path)] == [e["event_id"] for e in good]


def test_disabled_returns_code(client, tmp_path, monkeypatch):
    monkeypatch.setenv("TELEMETRY_ENABLED", "0")
    r = client.post("/api/telemetry/events", json={"events": [_event()]})
    assert r.status_code == 403 and r.json()["code"] == "TELEMETRY_DISABLED"
    assert not (tmp_path / "events").exists()


def test_batch_over_200_is_rejected(client):
    assert client.post("/api/telemetry/events", json={"events": [_event()] * 201}).status_code == 422


def test_manual_clip_add_gets_nearest_candidate(client, tmp_path):
    run = tmp_path / "runs" / RUN_ID
    run.mkdir(parents=True)
    rows = [{"cand_id": 0, "start": 0.0, "end": 30.0, "heuristic_score": 10.0},
            {"cand_id": 1, "start": 60.0, "end": 90.0, "heuristic_score": 50.0},
            {"cand_id": 2, "start": 120.0, "end": 150.0, "heuristic_score": 90.0}]
    with gzip.open(run / "candidates.jsonl.gz", "wt") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)

    near = _event("manual_clip_add", start=62.0, end=95.0, nearest_cand_id=999, nearest_cand_rank=1)  # client values ignored
    orphan = _event("manual_clip_add", start=10.0, end=40.0, run_id="r_2026-01-01T00-00-00Z_dead")
    assert _post(client, [near, orphan])["written"] == 2
    got = {l["event_id"]: l for l in _lines(tmp_path)}
    assert (got[near["event_id"]]["nearest_cand_id"], got[near["event_id"]]["nearest_cand_rank"]) == (1, 2)
    assert (got[orphan["event_id"]]["nearest_cand_id"], got[orphan["event_id"]]["nearest_cand_rank"]) == (None, None)


def test_failed_write_is_not_marked_seen(tmp_path):
    seen, e = SeenIds(), _event()
    (tmp_path / "events").write_text("a file where the events dir should be")
    with pytest.raises(OSError):
        append_events(tmp_path, [e], seen)
    (tmp_path / "events").unlink()
    assert append_events(tmp_path, [e], seen) == 1                         # the retry still lands


def test_seen_is_bounded_lru():
    seen = SeenIds(maxlen=2)
    seen.add("a"), seen.add("b")
    assert "a" in seen                                                    # touch: b is now the oldest
    seen.add("c")
    assert "a" in seen and "c" in seen and "b" not in seen


def _writer_proc(root: str, proc: int, batches: int) -> None:
    pad = "x" * 180                                                       # ~10 KB batches: past one write()
    for b in range(batches):
        events = [_event(session_id=f"{proc}-{b}-{i}-{pad}") for i in range(25)]
        append_events(Path(root), events, SeenIds())


def test_concurrent_processes_do_not_interleave_lines(tmp_path):
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_writer_proc, args=(str(tmp_path), p, 40)) for p in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    lines = _lines(tmp_path)                                              # json.loads fails on a torn line
    assert len(lines) == 4 * 40 * 25 and len({l["event_id"] for l in lines}) == len(lines)
