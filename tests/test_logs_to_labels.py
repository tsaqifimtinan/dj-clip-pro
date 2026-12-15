"""T4: logs_to_labels.py, iteration_report.py, model_registry.py on a synthetic event log."""
import gzip
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import iteration_report as ir  # noqa: E402
import logs_to_labels as ltl  # noqa: E402
import model_registry as reg  # noqa: E402

T0 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
RUN = "r_2026-12-14T10-00-00Z_aaaa"
SET = "set-a"


def ev(type_, t, run=RUN, set_id=SET, **kw):
    return {"event_id": str(uuid4()), "ts": (T0 + timedelta(seconds=t)).isoformat(), "session_id": "s",
            "run_id": run, "set_id": set_id, "app_version": "test", "type": type_, **kw}


def clip(cand, rank, start, end, run=RUN):
    return {"clip_id": f"{run}:{cand}", "cand_id": cand, "rank": rank, "start": start, "end": end, "score": 50.0}


def write_events(logs: Path, events, name="2026-12-14.jsonl"):
    (logs / "events").mkdir(parents=True, exist_ok=True)
    with (logs / "events" / name).open("a") as f:
        f.writelines(json.dumps(e) + "\n" for e in events)


def make_run(logs: Path, run_id, set_id, version, shown, cands=(), duration=3600.0):
    d = logs / "runs" / run_id
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"run_id": run_id, "set_id": set_id, "duration_s": duration,
                                                 "detector_version": version, "model_version": None}))
    (d / "shown.json").write_text(json.dumps([{"rank": r, "cand_id": c, "start": s, "end": e}
                                              for r, (c, s, e) in enumerate(shown, 1)]))
    with gzip.open(d / "candidates.jsonl.gz", "wt") as fh:
        fh.writelines(json.dumps({"cand_id": c, "start": s, "end": e}) + "\n" for c, s, e in cands or shown)


# One clip per rule. cand -> (events, expected subset of the label, or None for "no label")
C = {k: clip(k, k, 100.0 * k, 100.0 * k + 30) for k in range(1, 15)}
RULES = {
    1: ([ev("clip_keep", 1, clip=C[1]), ev("clip_reject", 2, clip=C[1], reason="boring"),
         ev("clip_trim", 3, clip=C[1], new_start=101.0, new_end=128.0),
         ev("clip_export", 4, clip=C[1], final_start=102.0, final_end=129.0, format="mp4")],
        {"origin": "app_export", "quality": 3, "weight": 1.0, "start": 102.0, "end": 129.0}),
    2: ([ev("clip_keep", 1, clip=C[2]), ev("clip_reject", 2, clip=C[2], reason="boring")],
        {"origin": "app_reject", "quality": 0, "reject_reason": "boring"}),
    3: ([ev("clip_reject", 1, clip=C[3], reason="duplicate"), ev("clip_keep", 2, clip=C[3])],
        {"origin": "app_keep", "quality": 2, "weight": 1.0}),
    4: ([ev("clip_caption_copy", 1, clip=C[4])], {"origin": "app_keep", "signal": "caption_copy", "quality": 1, "weight": 0.3}),
    5: ([ev("clip_delete", 1, clip=C[5])], {"origin": "app_reject", "signal": "delete", "quality": 0, "weight": 0.3}),
    6: ([ev("clip_play_end", 1, clip=C[6], watched_s=1.2, completed=False)],
        {"signal": "quick_skip", "quality": 0, "weight": 0.3}),
    7: ([ev("clip_play_end", 1, clip=C[7], watched_s=25.0, completed=True), ev("clip_impression", 0, clip=C[7])], None),
    8: ([ev("clip_trim", 1, clip=C[8], new_start=790.0, new_end=820.0),
         ev("clip_trim", 2, clip=C[8], new_start=795.0, new_end=826.0)],
        {"origin": "app_trim", "quality": None, "start": 795.0, "end": 826.0, "detector_start": 800.0}),
    9: ([ev("clip_reject", 1, clip=C[9], reason="bad_start")],
        {"origin": "app_reject", "quality": None, "bad_boundary": ["bad_start"]}),
    10: ([ev("clip_keep", 1, clip=C[10]), ev("clip_reject", 2, clip=C[10], reason="bad_end")],
         {"origin": "app_keep", "quality": 2, "bad_boundary": ["bad_end"]}),
    11: ([ev("clip_reject", 1, clip=C[11], reason="wrong_moment"), ev("clip_caption_copy", 2, clip=C[11])],
         {"origin": "app_reject", "quality": 0, "weight": 1.0}),       # explicit reject beats a weak positive
    12: ([ev("clip_export", 1, clip=C[12], final_start=1201.0, final_end=1230.0, format="mp4"),
          ev("clip_reject", 2, clip=C[12], reason="wrong_moment")],
         {"origin": "app_reject", "quality": 0, "reject_reason": "wrong_moment", "start": 1200.0}),  # latest wins
    13: ([ev("clip_caption_copy", 1, clip=C[13]), ev("clip_reject", 2, clip=C[13], reason="boring"),
          ev("clip_export", 3, clip=C[13], final_start=1300.0, final_end=1328.0, format="mp4"),
          ev("clip_delete", 4, clip=C[13])],
         {"origin": "app_export", "quality": 3, "end": 1328.0}),       # weak delete after export doesn't apply
    14: ([ev("clip_keep", 1, clip=C[14]), ev("clip_play_end", 2, clip=C[14], watched_s=0.5, completed=False)],
         {"origin": "app_keep", "quality": 2, "weight": 1.0}),         # quick skip doesn't undo a keep
}
MANUAL_ADD = ev("manual_clip_add", 5, start=2000.0, end=2030.0, nearest_cand_id=None, nearest_cand_rank=None)


@pytest.fixture
def logs(tmp_path):
    logs = tmp_path / "logs"
    events = [e for evs, _ in RULES.values() for e in evs] + [MANUAL_ADD]
    write_events(logs, events)
    write_events(logs, [RULES[2][0][1]], "2026-12-15.jsonl")     # sendBeacon double-fire, next day's file
    return logs


def labels_by_id(path):
    return {lab["id"]: lab for lab in json.loads(path.read_text())["labels"]}


def test_load_events_dedupes_by_event_id_and_sorts(logs):
    events, bad = ltl.load_events(logs)
    assert bad == 0
    assert len(events) == sum(len(e) for e, _ in RULES.values()) + 1
    assert [e["_ts"] for e in events] == sorted(e["_ts"] for e in events)


@pytest.mark.parametrize("cand", sorted(RULES))
def test_each_rule(logs, tmp_path, cand):
    ltl.run(logs, tmp_path / "labels")
    got = labels_by_id(tmp_path / "labels" / f"{SET}.json").get(f"{RUN}:{cand}")
    expected = RULES[cand][1]
    if expected is None:
        assert got is None
    else:
        assert got is not None and {k: got.get(k) for k in expected} == expected


def test_manual_add_is_a_missed_positive(logs, tmp_path):
    ltl.run(logs, tmp_path / "labels")
    lab = labels_by_id(tmp_path / "labels" / f"{SET}.json")[f"manual_add:{MANUAL_ADD['event_id']}"]
    assert (lab["origin"], lab["quality"], lab["start"], lab["end"]) == ("app_manual", 3, 2000.0, 2030.0)


def test_manual_labels_untouched_and_conflicts_flagged(logs, tmp_path):
    labels = tmp_path / "labels"
    labels.mkdir()
    protected = [
        {"id": "m1", "origin": "manual", "start": 200.0, "end": 230.0, "quality": 3, "note": "real drop"},  # vs reject (cand 2)
        {"origin": "posted_clip", "start": 300.0, "end": 330.0, "quality": 3, "url": "https://x/1"},      # agrees with keep
        {"id": "m3", "origin": "manual", "start": 5000.0, "end": 5030.0, "quality": 0},                   # nothing near it
        {"id": "x1", "origin": "app_imported", "start": 6000.0, "end": 6030.0, "quality": 3},             # unknown app_*
        {"id": "x2", "start": 7000.0, "end": 7030.0, "quality": 3},                                       # no origin
    ]
    stale_app = {"id": f"{RUN}:2", "origin": "app_keep", "quality": 2, "start": 200.0, "end": 230.0}
    path = labels / f"{SET}.json"
    path.write_text(json.dumps({"set_id": SET, "notes": "hand-made", "labels": protected + [stale_app]}))

    ltl.run(logs, labels)
    doc = json.loads(path.read_text())
    assert doc["labels"][:5] == protected                       # same objects, same order, nothing added to them
    assert doc["notes"] == "hand-made"
    byid = {lab.get("id"): lab for lab in doc["labels"]}
    assert byid[f"{RUN}:2"]["origin"] == "app_reject"           # stale app label rebuilt from events
    assert byid[f"{RUN}:2"]["conflicts_with"] == ["m1"]         # both kept, flagged
    assert "conflicts_with" not in byid[f"{RUN}:3"]
    assert doc["conflicts"] == [{"label": f"{RUN}:2", "origin": "app_reject", "conflicts_with": ["m1"]}]


def test_only_app_origins_are_app_owned():
    assert all(ltl.is_app({"origin": o}) for o in ltl.APP_ORIGINS)
    assert not any(ltl.is_app(lab) for lab in ({"origin": "manual"}, {"origin": "posted_clip"}, {},
                                               {"origin": "app_imported"}, {"origin": None}))


def test_idempotent(logs, tmp_path):
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / f"{SET}.json").write_text(json.dumps({"labels": [{"id": "m1", "origin": "manual", "start": 200.0,
                                                                "end": 230.0, "quality": 3}]}))
    ltl.run(logs, labels)
    first = (labels / f"{SET}.json").read_bytes()
    ltl.run(logs, labels)
    assert (labels / f"{SET}.json").read_bytes() == first


def test_unreadable_label_file_is_not_overwritten(logs, tmp_path):
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / f"{SET}.json").write_text("{not json")
    assert ltl.run(logs, labels) == 1
    assert (labels / f"{SET}.json").read_text() == "{not json"


def test_dry_run_and_since(logs, tmp_path):
    assert ltl.run(logs, tmp_path / "labels", dry_run=True) == 0
    assert not (tmp_path / "labels").exists()
    events, _ = ltl.load_events(logs, since=date(2026, 12, 15))
    assert events == []


# ---- iteration report ----

def _session(logs, run, set_id, n_export, n_reject, t0=0):
    """10 shown clips; the first n_export get exported, the next n_reject rejected."""
    shown = [(k, 100.0 * k, 100.0 * k + 30) for k in range(1, 11)]
    events = [ev("run_viewed", t0, run=run, set_id=set_id, n_shown=10)]
    for k, s, e in shown:
        c = clip(k, k, s, e, run=run)
        events.append(ev("clip_impression", t0 + k, run=run, set_id=set_id, clip=c))
        if k <= n_export:
            events.append(ev("clip_export", t0 + 60 + k, run=run, set_id=set_id, clip=c, final_start=s + 2,
                             final_end=e, format="mp4"))
        elif k <= n_export + n_reject:
            events.append(ev("clip_reject", t0 + 60 + k, run=run, set_id=set_id, clip=c, reason="boring"))
    return shown, events


@pytest.fixture
def two_versions(tmp_path):
    logs = tmp_path / "logs"
    events = []
    for i, set_id in enumerate(["s1", "s2", "s3", "s4"]):
        for version, n_exp, n_rej, tag in (("old-1", 1, 4, "a"), ("new-1", 4, 1, "b")):
            run = f"r_2026-12-14T10-0{i}-00Z_{tag}{i:03d}"
            shown, evs = _session(logs, run, set_id, n_exp, n_rej, t0=100 * i)
            make_run(logs, run, set_id, version, shown,
                     cands=shown + [(99, 5000.0, 5020.0)])
            events += evs
    # ranker miss: 30 s add covering 20 s candidate 99 (IoU 0.67) and one only half-covering it (12/20 of the
    # shorter clip, IoU 0.32), its nearest candidate pointing elsewhere; generator miss: overlap below half (8/20)
    b0 = "r_2026-12-14T10-00-00Z_b000"
    events += [ev("manual_clip_add", 1, run=b0, set_id="s1", start=4995.0, end=5025.0, nearest_cand_id=99, nearest_cand_rank=40),
               ev("manual_clip_add", 2, run=b0, set_id="s1", start=5008.0, end=5038.0, nearest_cand_id=1, nearest_cand_rank=1),
               ev("manual_clip_add", 3, run=b0, set_id="s1", start=5012.0, end=5042.0, nearest_cand_id=99, nearest_cand_rank=40),
               ev("manual_clip_add", 4, run=b0, set_id="s1", start=7000.0, end=7030.0, nearest_cand_id=99, nearest_cand_rank=40)]
    write_events(logs, events)
    return logs


def test_run_stats_metrics(two_versions):
    events, _ = ltl.load_events(two_versions)
    recs, missing = ir.load_runs(two_versions, events)
    assert missing == 0 and len(recs["old-1"]) == len(recs["new-1"]) == 4
    old, new = ir.summarize(recs["old-1"], 0), ir.summarize(recs["new-1"], 1)
    assert old["export_rate"]["value"] == pytest.approx(0.1) and new["export_rate"]["value"] == pytest.approx(0.4)
    assert new["keep_rate"]["value"] == pytest.approx(0.8) and old["reject_rate"]["value"] == pytest.approx(0.8)
    assert new["misses_per_hour"]["value"] == pytest.approx(1.0)            # 4 adds / 4 set-hours
    assert new["generator_miss"]["value"] == pytest.approx(0.5)             # 2 ranker, 2 generator
    assert new["trim_distance"]["value"] == pytest.approx(2.0)
    assert new["first_export_rank"]["value"] == 1
    assert new["ttfe"]["value"] == pytest.approx(61.0)
    assert new["export_rate"]["n_sets"] == 4 and new["export_rate"]["n_events"] == 16
    lo, hi = new["export_rate"]["ci"]
    assert lo <= 0.4 <= hi
    cmp = ir.compare(old, new)
    assert cmp["export_rate"]["verdict"] == "better" and cmp["reject_rate"]["verdict"] == "better"


def test_miss_overlap_uses_shorter_clip():
    assert ir._overlaps((100.0, 120.0), (95.0, 125.0))           # candidate inside the add
    assert ir._overlaps((100.0, 120.0), (110.0, 140.0))          # exactly half of the shorter clip
    assert not ir._overlaps((100.0, 120.0), (111.0, 141.0))
    assert not ir._overlaps((100.0, 120.0), (120.0, 150.0))      # touching edges


def test_bootstrap_resamples_sets_not_events(two_versions):
    events, _ = ltl.load_events(two_versions)
    recs, _ = ir.load_runs(two_versions, events)
    one_set = [r for r in recs["new-1"] if r["set_id"] == "s1"]
    assert ir.bootstrap(one_set, ir.METRICS[0][3], 0) is None     # 1 set: no interval, however many events


def test_report_and_promotion(two_versions, tmp_path):
    registry = tmp_path / "registry.json"
    base = {"created_at": "2026-12-14", "git_commit": "abc", "train_set_ids": [], "feature_schema_version": 1, "notes": ""}
    reg.append({**base, "version": "old-1", "offline_metrics": {"recall": 0.6, "precision": 0.5}}, registry)
    reg.promote("old-1", not_worse_online=True, path=registry)                 # nothing active yet
    reg.append({**base, "version": "new-1", "offline_metrics": {"recall": 0.7, "precision": 0.5}}, registry)
    with pytest.raises(ValueError):
        reg.append({**base, "version": "new-1", "offline_metrics": {}}, registry)

    out = tmp_path / "reports"
    code = ir.main(["--compare", "old-1", "new-1", "--logs", str(two_versions), "--registry", str(registry),
                    "--out", str(out), "--promote"])
    md = (out / "iteration_new-1.md").read_text()
    assert code == 0 and reg.active(reg.load(registry))["version"] == "new-1"
    assert "4 sets · 16 ev" in md and "| 1 | 4 | 100 % |" in md and "| recall | 0.6 | 0.7 |" in md
    assert "Eligible to become active: **yes**" in md


def test_promotion_rule(tmp_path):
    registry = tmp_path / "registry.json"
    base = {"created_at": "x", "git_commit": None, "train_set_ids": [], "feature_schema_version": 1, "notes": ""}
    reg.append({**base, "version": "a", "offline_metrics": {"recall": 0.6}}, registry)
    reg.promote("a", not_worse_online=False, path=registry)          # first version: nothing to compare against
    reg.append({**base, "version": "b", "offline_metrics": {"recall": 0.6}}, registry)
    reg.append({**base, "version": "c", "offline_metrics": {"recall": 0.7}}, registry)
    with pytest.raises(reg.PromotionRefused, match="on the test sets"):
        reg.promote("b", not_worse_online=True, path=registry)       # ties on test
    with pytest.raises(reg.PromotionRefused, match="online"):
        reg.promote("c", not_worse_online=False, path=registry)      # better on test, worse online
    assert reg.active(reg.load(registry))["version"] == "a"
    reg.promote("c", not_worse_online=True, path=registry)
    assert [e["version"] for e in reg.load(registry) if e["active"]] == ["c"]


# ---- set_id migration ----

def test_migrate_set_ids_merges_upload_pair(tmp_path):
    import migrate_set_ids as mig
    logs, labels, sha = tmp_path / "logs", tmp_path / "labels", "ab" * 32
    new = f"upload_{sha[:12]}"
    for run, old in ((RUN, "upload_1111_set"), ("r_2026-12-14T11-00-00Z_bbbb", "upload_2222_set")):
        make_run(logs, run, old, "v", [(1, 10.0, 30.0)])
        mf = logs / "runs" / run / "manifest.json"
        mf.write_text(json.dumps({**json.loads(mf.read_text()), "source_kind": "upload", "audio_sha256": sha}))
        write_events(logs, [ev("clip_keep", 1, run=run, set_id=old, clip=clip(1, 1, 10.0, 30.0, run=run))])
    write_events(logs, [ev("run_viewed", 2, set_id="other", n_shown=1)])
    labels.mkdir()
    manual = {"origin": "manual", "start": 10.0, "end": 30.0, "quality": 3, "note": "hand"}
    posted = {"id": "p1", "origin": "posted_clip", "start": 50.0, "end": 70.0, "quality": 3, "url": "https://x/1"}
    (labels / "upload_1111_set.json").write_text(json.dumps({"set_id": "upload_1111_set", "labels": [
        manual, {"id": f"{RUN}:1", "origin": "app_reject", "quality": 0, "start": 10.0, "end": 30.0}]}))
    (labels / "upload_2222_set.json").write_text(json.dumps({"set_id": "upload_2222_set", "labels": [manual, posted]}))

    mig.migrate(logs, labels, dry_run=True)
    assert len(list(labels.iterdir())) == 2                                   # dry run writes nothing
    assert mig.migrate(logs, labels, dry_run=False) == {"upload_1111_set": new, "upload_2222_set": new}
    assert [p.name for p in labels.iterdir()] == [f"{new}.json"]
    doc = json.loads((labels / f"{new}.json").read_text())
    assert doc["set_id"] == new and doc["labels"][:2] == [manual, posted]    # protected: verbatim, once
    assert doc["conflicts"][0]["conflicts_with"] == ["manual@10.0-30.0"]     # app reject vs manual good
    events, _ = ltl.load_events(logs)
    assert sorted(e["set_id"] for e in events) == ["other", new, new]
    assert {json.loads(p.read_text())["set_id"] for p in (logs / "runs").glob("*/manifest.json")} == {new}
    assert mig.migrate(logs, labels, dry_run=False) == {}                     # second run: nothing to do
