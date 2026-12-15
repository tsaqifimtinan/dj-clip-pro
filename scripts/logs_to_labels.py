#!/usr/bin/env python3
"""Usage events -> training labels (docs/TELEMETRY_PLAN.md §4).

usage: python scripts/logs_to_labels.py [--since YYYY-MM-DD] [--dry-run] [--logs data/logs] [--labels data/labels]

Reads <logs>/events/*.jsonl, dedupes by event_id, resolves each (set_id, clip_id) to one label and merges it into
<labels>/<set_id>.json. Only labels whose origin is one this script writes (APP_ORIGINS) are rebuilt; every other
label (manual, posted_clip, no origin, anything unknown) is never changed: an app label that disagrees with one is
written next to it with `conflicts_with` and listed under `conflicts`. App labels are
rebuilt from the events on every run, so running twice gives the same file.

Label: {id, origin, signal, quality (0-3, null = boundary-only), weight, start, end, detector_start, detector_end,
        run_id, cand_id, rank, [reject_reason], [bad_boundary], [nearest_cand_id, nearest_cand_rank]}
Protected labels are matched on start/end/quality when they have them.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
WEAK = 0.3                  # weight for caption copy, delete and quick skip
QUICK_SKIP_S = 3.0          # a preview stopped before this many seconds is a weak negative
BOUNDARY_REASONS = {"bad_start", "bad_end"}     # right moment, wrong edges: boundary label, not a ranking negative
CONFLICT_IOU = 0.5          # app and protected labels overlapping this much describe the same moment
BOUNDARY_TOL_S = 2.0        # boundary-only labels conflict when the edges differ by more (|ds| + |de|)
# Exactly the origins resolve_clip/derive_labels write (docs/TELEMETRY_PLAN.md §4). An allowlist, not a prefix:
# a label this script didn't write is never rebuilt or dropped, whatever its origin says.
APP_ORIGINS = frozenset({"app_export", "app_keep", "app_reject", "app_trim", "app_manual"})

Label = dict[str, Any]


def default_logs() -> Path:
    return Path(os.environ.get("TELEMETRY_DIR") or ROOT / "data" / "logs")


def _parse_ts(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def load_events(logs: Path, since: date | None = None) -> tuple[list[dict], int]:
    """(events deduped by event_id and sorted by ts, number of unreadable lines skipped)."""
    by_id: dict[str, dict] = {}
    bad = 0
    for path in sorted((logs / "events").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                e = json.loads(line)
                e["_ts"] = _parse_ts(e["ts"])
                eid, _ = str(e["event_id"]), e["type"]
            except (ValueError, KeyError, TypeError, AttributeError):
                bad += 1
                continue
            if since is None or e["_ts"].date() >= since:
                by_id.setdefault(eid, e)
    return sorted(by_id.values(), key=lambda e: (e["_ts"], str(e["event_id"]))), bad


def resolve_clip(evs: list[dict]) -> Label | None:
    """One label from one clip's events (sorted by ts), or None when nothing in them is a signal."""
    by: dict[str, list[dict]] = defaultdict(list)
    for e in evs:
        by[e["type"]].append(e)
    clip = evs[0]["clip"]
    decisions = by["clip_keep"] + by["clip_export"] + [e for e in by["clip_reject"] if e["reason"] not in BOUNDARY_REASONS]
    decisions.sort(key=lambda e: (e["_ts"], str(e["event_id"])))
    last = decisions[-1] if decisions else None
    bad_boundary = sorted({e["reason"] for e in by["clip_reject"] if e["reason"] in BOUNDARY_REASONS})
    quick_skip = any(not e["completed"] and e["watched_s"] < QUICK_SKIP_S for e in by["clip_play_end"])

    extra: Label = {}
    # ponytail: the latest explicit decision (keep/reject/export) wins, so "exported, then rejected" is a reject.
    # §4's order (export > keep > caption_copy > reject > weak) only ranks the weak signals: caption_copy and
    # delete/quick-skip apply only when there is no explicit decision; a weak positive never overrides a "no".
    if last is not None and last["type"] == "clip_export":
        origin, signal, quality, weight = "app_export", "export", 3, 1.0
    elif last is not None and last["type"] == "clip_keep":
        origin, signal, quality, weight = "app_keep", "keep", 2, 1.0
    elif last is not None:
        origin, signal, quality, weight = "app_reject", "reject", 0, 1.0
        extra["reject_reason"] = last["reason"]
    elif by["clip_caption_copy"]:
        origin, signal, quality, weight = "app_keep", "caption_copy", 1, WEAK
    elif by["clip_delete"] or quick_skip:
        origin, signal, quality, weight = "app_reject", "delete" if by["clip_delete"] else "quick_skip", 0, WEAK
    elif by["clip_trim"]:
        origin, signal, quality, weight = "app_trim", "trim", None, 1.0
    elif bad_boundary:
        origin, signal, quality, weight = "app_reject", "bad_boundary", None, 1.0
    else:
        return None

    if signal == "export":
        start, end = last["final_start"], last["final_end"]
    elif by["clip_trim"]:
        start, end = by["clip_trim"][-1]["new_start"], by["clip_trim"][-1]["new_end"]
    else:
        start, end = clip["start"], clip["end"]
    if bad_boundary:
        extra["bad_boundary"] = bad_boundary
    return {"id": clip["clip_id"], "origin": origin, "signal": signal, "quality": quality, "weight": weight,
            "start": start, "end": end, "detector_start": clip["start"], "detector_end": clip["end"],
            "run_id": evs[0]["run_id"], "cand_id": clip["cand_id"], "rank": clip["rank"], **extra}


def derive_labels(events: list[dict]) -> dict[str, list[Label]]:
    """set_id -> app labels: one per clip with a signal, one per manual add (a missed positive)."""
    clips: dict[tuple[str, str], list[dict]] = defaultdict(list)
    out: dict[str, list[Label]] = defaultdict(list)
    for e in events:
        if e["type"] == "manual_clip_add":
            out[e["set_id"]].append({
                "id": f"manual_add:{e['event_id']}", "origin": "app_manual", "signal": "manual_add", "quality": 3,
                "weight": 1.0, "start": e["start"], "end": e["end"], "run_id": e["run_id"],
                "nearest_cand_id": e.get("nearest_cand_id"), "nearest_cand_rank": e.get("nearest_cand_rank")})
        elif isinstance(e.get("clip"), dict):
            clips[(e["set_id"], e["clip"]["clip_id"])].append(e)
    for (set_id, _), evs in clips.items():
        if (label := resolve_clip(evs)) is not None:
            out[set_id].append(label)
    return dict(out)


def is_app(label: Label) -> bool:
    return label.get("origin") in APP_ORIGINS


def _ref(p: Label) -> str:
    return str(p.get("id") or f"{p.get('origin')}@{p.get('start')}-{p.get('end')}")


def _conflicts(a: Label, p: Label) -> bool:
    try:
        a0, a1, p0, p1 = float(a["start"]), float(a["end"]), float(p["start"]), float(p["end"])
    except (KeyError, TypeError, ValueError):
        return False                                    # a protected label without times can't be matched
    inter = max(0.0, min(a1, p1) - max(a0, p0))
    union = max(a1, p1) - min(a0, p0)
    if union <= 0 or inter / union < CONFLICT_IOU:
        return False
    qa, qp = a.get("quality"), p.get("quality")
    if qa is not None and qp is not None:
        return (qa >= 2) != (qp >= 2)                   # one says good, the other says bad
    return abs(a0 - p0) + abs(a1 - p1) > BOUNDARY_TOL_S


def merge(existing: dict | None, set_id: str, fresh: list[Label]) -> dict:
    """New file content: protected labels untouched, app labels for these clips replaced, conflicts flagged."""
    old = list((existing or {}).get("labels", []))
    fresh_ids = {lab["id"] for lab in fresh}
    protected = [lab for lab in old if not is_app(lab)]
    app = [{k: v for k, v in lab.items() if k != "conflicts_with"}
           for lab in old if is_app(lab) and lab.get("id") not in fresh_ids] + [dict(lab) for lab in fresh]
    app.sort(key=lambda lab: (lab["start"], lab["id"]))
    conflicts = []
    for a in app:
        hits = [_ref(p) for p in protected if _conflicts(a, p)]
        if hits:
            a["conflicts_with"] = hits
            conflicts.append({"label": a["id"], "origin": a["origin"], "conflicts_with": hits})
    return {**(existing or {}), "set_id": set_id, "labels": protected + app, "conflicts": conflicts}


def write_json_atomic(path: Path, doc: Any) -> None:
    """These files hold hand-made labels: never leave a half-written one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run(logs: Path, labels_dir: Path, since: date | None = None, dry_run: bool = False) -> int:
    events, bad = load_events(logs, since)
    derived = derive_labels(events)
    print(f"{len(events)} events (deduped){f', {bad} unreadable lines skipped' if bad else ''}; "
          f"{sum(map(len, derived.values()))} app labels across {len(derived)} sets")
    status = 0
    for set_id, fresh in sorted(derived.items()):
        if "/" in set_id or "\\" in set_id or set_id in ("", ".", ".."):
            print(f"  skip set {set_id!r}: not a safe file name", file=sys.stderr)
            status = 1
            continue
        path = labels_dir / f"{set_id}.json"
        try:
            existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        except (OSError, ValueError) as err:            # don't replace a file we can't read: it may hold manual labels
            print(f"  skip {path}: unreadable ({err})", file=sys.stderr)
            status = 1
            continue
        doc = merge(existing, set_id, fresh)
        counts = defaultdict(int)
        for lab in doc["labels"]:
            counts[lab.get("origin", "?")] += 1
        print(f"  {path}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        for c in doc["conflicts"]:
            print(f"    CONFLICT {c['label']} ({c['origin']}) vs protected {', '.join(c['conflicts_with'])}")
        if not dry_run:
            write_json_atomic(path, doc)
    if dry_run:
        print("dry run: nothing written")
    return status


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", type=date.fromisoformat, help="only events with ts on/after this date (YYYY-MM-DD)")
    ap.add_argument("--dry-run", action="store_true", help="print what would change, write nothing")
    ap.add_argument("--logs", type=Path, default=default_logs(), help="telemetry dir with events/ (default data/logs)")
    ap.add_argument("--labels", type=Path, default=ROOT / "data" / "labels")
    args = ap.parse_args(argv)
    return run(args.logs, args.labels, args.since, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
