#!/usr/bin/env python3
"""Did the new version improve? Online metrics from usage logs, offline metrics from the registry (§5.1-5.2).

usage: python scripts/iteration_report.py --compare <old> <new> [--since YYYY-MM-DD] [--logs data/logs]
       [--registry models/registry.json] [--out reports] [--promote]

A run's version is manifest.model_version, else manifest.detector_version. Intervals are 90 % bootstrap
intervals that resample whole sets (every run and event of a set together), never single events.
--promote makes <new> active in the registry when the promotion rule allows it.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_registry  # noqa: E402
from logs_to_labels import ROOT, default_logs, load_events  # noqa: E402

TOP = 10
DRAWS = 2000
MIN_SETS = 3        # below this per version there is no online verdict, only numbers
MISS_IOU = 0.5      # manual add overlapping its nearest candidate less than this = generator miss (else ranker miss)

Rec = dict[str, Any]


def _candidate_windows(run: Path) -> dict[int, tuple[float, float]]:
    if (run / "candidates.parquet").is_file():
        import pyarrow.parquet as pq
        rows = pq.read_table(run / "candidates.parquet", columns=["cand_id", "start", "end"]).to_pylist()
    elif (run / "candidates.jsonl.gz").is_file():
        with gzip.open(run / "candidates.jsonl.gz", "rt", encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
    else:
        return {}
    return {int(r["cand_id"]): (float(r["start"]), float(r["end"])) for r in rows}


def run_stats(run: Path, manifest: dict, evs: list[dict]) -> Rec:
    """Per-run numerators/denominators; metrics pool these over runs, so a bootstrap can resample sets."""
    shown = json.loads((run / "shown.json").read_text(encoding="utf-8"))
    window = {s["cand_id"]: (s["start"], s["end"]) for s in shown}     # detector's edges, before any trim
    per_rank: dict[int, Counter] = {s["rank"]: Counter(shown=1) for s in shown if s["rank"] <= TOP}
    r: Rec = {"set_id": manifest["set_id"], "hours": float(manifest.get("duration_s") or 0) / 3600,
              "n_shown10": len(per_rank), "exported10": 0, "decided": 0, "kept": 0, "rejected": 0,
              "reasons": Counter(), "manual": 0, "gen_miss": 0, "trims": [], "first_rank": None, "ttfe": None,
              "per_rank": per_rank, "counts": Counter(e["type"] for e in evs)}

    clips: dict[str, list[dict]] = defaultdict(list)
    for e in evs:
        if isinstance(e.get("clip"), dict):
            clips[e["clip"]["clip_id"]].append(e)
    for ce in clips.values():
        clip = ce[0]["clip"]
        rank = clip["rank"]
        ex = [e for e in ce if e["type"] == "clip_export"]
        dec = [e for e in ce if e["type"] in ("clip_keep", "clip_reject")]
        trim = [e for e in ce if e["type"] == "clip_trim"]
        outcome = None
        if ex:
            outcome = "export"
        elif dec:
            outcome = "keep" if dec[-1]["type"] == "clip_keep" else "reject"
        if outcome:
            r["decided"] += 1
            r["kept" if outcome != "reject" else "rejected"] += 1
            if outcome == "reject":
                r["reasons"][dec[-1]["reason"]] += 1
        if ex and rank <= TOP:
            r["exported10"] += 1
        final = (ex[-1]["final_start"], ex[-1]["final_end"]) if ex else \
                (trim[-1]["new_start"], trim[-1]["new_end"]) if trim else None
        if final:
            s0, e0 = window.get(clip["cand_id"], (clip["start"], clip["end"]))
            r["trims"].append(abs(final[0] - s0) + abs(final[1] - e0))
        if rank in per_rank:
            types = {e["type"] for e in ce}
            per_rank[rank].update(impression="clip_impression" in types, play="clip_play" in types,
                                  export=outcome == "export", reject=outcome == "reject")

    exports = [e for e in evs if e["type"] == "clip_export"]
    if exports:
        r["first_rank"] = exports[0]["clip"]["rank"]
        viewed = [e for e in evs if e["type"] == "run_viewed" and e["_ts"] <= exports[0]["_ts"]]
        if viewed:
            r["ttfe"] = (exports[0]["_ts"] - viewed[0]["_ts"]).total_seconds()

    adds = [e for e in evs if e["type"] == "manual_clip_add"]
    if adds:
        cands = _candidate_windows(run)
        for e in adds:
            w = cands.get(e.get("nearest_cand_id"))  # type: ignore[arg-type]
            r["manual"] += 1
            # IoU, not edge distance: manual adds are a fixed 30 s, candidate windows ~20 s
            inter = 0.0 if w is None else max(0.0, min(w[1], e["end"]) - max(w[0], e["start"]))
            union = 1.0 if w is None else max(w[1], e["end"]) - min(w[0], e["start"])
            r["gen_miss"] += w is None or inter / union < MISS_IOU
    return r


def _ratio(num: str, den: str) -> Callable[[list[Rec]], float | None]:
    def f(recs: list[Rec]) -> float | None:
        d = sum(r[den] for r in recs)
        return sum(r[num] for r in recs) / d if d else None
    return f


def _median(key: str) -> Callable[[list[Rec]], float | None]:
    def f(recs: list[Rec]) -> float | None:
        v = [r[key] for r in recs if r[key] is not None]
        return float(np.median(v)) if v else None
    return f


def _mean_trim(recs: list[Rec]) -> float | None:
    v = [t for r in recs for t in r["trims"]]
    return float(np.mean(v)) if v else None


# key, label, direction (+1 higher is better, -1 lower, 0 diagnostic), value, percent?, event types behind it
METRICS: list[tuple[str, str, int, Callable[[list[Rec]], float | None], bool, tuple[str, ...]]] = [
    ("export_rate", "Export rate @10", +1, _ratio("exported10", "n_shown10"), True, ("clip_export",)),
    ("keep_rate", "Keep rate", +1, _ratio("kept", "decided"), True, ("clip_keep", "clip_reject", "clip_export")),
    ("reject_rate", "Reject rate", -1, _ratio("rejected", "decided"), True, ("clip_keep", "clip_reject", "clip_export")),
    ("misses_per_hour", "Misses per hour", -1, _ratio("manual", "hours"), False, ("manual_clip_add",)),
    ("generator_miss", "Miss type: generator share", 0, _ratio("gen_miss", "manual"), True, ("manual_clip_add",)),
    ("trim_distance", "Mean trim distance (s)", -1, _mean_trim, False, ("clip_trim", "clip_export")),
    ("first_export_rank", "Rank of first export (median)", -1, _median("first_rank"), False, ("clip_export",)),
    ("ttfe", "Time to first export (median s)", -1, _median("ttfe"), False, ("run_viewed", "clip_export")),
]


def by_set(recs: list[Rec]) -> dict[str, list[Rec]]:
    out: dict[str, list[Rec]] = defaultdict(list)
    for r in recs:
        out[r["set_id"]].append(r)
    return dict(out)


def bootstrap(recs: list[Rec], fn: Callable[[list[Rec]], float | None], seed: int) -> np.ndarray | None:
    """DRAWS metric values over set-level resamples (NaN where undefined), or None with fewer than 2 sets."""
    groups = list(by_set(recs).values())
    if len(groups) < 2:
        return None
    rng = np.random.default_rng(seed)
    out = np.full(DRAWS, np.nan)
    for i in range(DRAWS):
        v = fn([r for g in rng.integers(0, len(groups), len(groups)) for r in groups[g]])
        if v is not None:
            out[i] = v
    return out


def _ci(samples: np.ndarray | None) -> tuple[float, float] | None:
    if samples is None or np.isnan(samples).all():
        return None
    lo, hi = np.nanpercentile(samples, [5, 95])
    return float(lo), float(hi)


def summarize(recs: list[Rec], seed: int) -> dict[str, dict[str, Any]]:
    sets = by_set(recs)
    out = {}
    for i, (key, _, _, fn, _, types) in enumerate(METRICS):
        contributing = [s for s, g in sets.items() if fn(g) is not None]
        samples = bootstrap(recs, fn, seed + i)
        out[key] = {"value": fn(recs), "samples": samples, "ci": _ci(samples), "n_sets": len(contributing),
                    "n_events": sum(r["counts"][t] for s in contributing for r in sets[s] for t in types)}
    return out


def _fmt(v: float | None, pct: bool) -> str:
    if v is None:
        return "—"
    return f"{v * 100:.1f} %" if pct else f"{v:.2f}"


def _cell(m: dict[str, Any], pct: bool) -> str:
    ci = f" [{_fmt(m['ci'][0], pct)}, {_fmt(m['ci'][1], pct)}]" if m["ci"] else ""
    return f"{_fmt(m['value'], pct)}{ci}<br>{m['n_sets']} sets · {m['n_events']} ev"


def compare(old: dict, new: dict) -> dict[str, dict[str, Any]]:
    """Per metric: delta, its 90 % interval, and 'better' / 'worse' / 'same' / None (can't tell)."""
    out = {}
    for key, _, direction, *_ in METRICS:
        o, n = old[key], new[key]
        delta = None if o["value"] is None or n["value"] is None else n["value"] - o["value"]
        ci = None
        if o["samples"] is not None and n["samples"] is not None:
            ci = _ci(n["samples"] - o["samples"])
        verdict = None
        if ci and direction:
            lo, hi = ci[0] * direction, ci[1] * direction
            verdict = "worse" if max(lo, hi) < 0 else "better" if min(lo, hi) > 0 else "same"
        out[key] = {"delta": delta, "ci": ci, "verdict": verdict}
    return out


def load_runs(logs: Path, events: list[dict]) -> tuple[dict[str, list[Rec]], int]:
    """version -> per-run stats for runs with events, and how many event run_ids had no readable run folder."""
    per_run: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        per_run[str(e.get("run_id"))].append(e)
    out: dict[str, list[Rec]] = defaultdict(list)
    missing = 0
    for run_id, evs in sorted(per_run.items()):
        run = logs / "runs" / run_id
        try:
            manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
            rec = run_stats(run, manifest, evs)
        except (OSError, ValueError, KeyError):
            missing += 1
            continue
        out[manifest.get("model_version") or manifest["detector_version"]].append(rec)
    return dict(out), missing


def render(old_v: str, new_v: str, recs: dict[str, list[Rec]], meta: dict[str, Any],
           registry: list[dict]) -> tuple[str, bool, bool]:
    """(markdown, better on test, not worse online)."""
    o_recs, n_recs = recs.get(old_v, []), recs.get(new_v, [])
    o, n = summarize(o_recs, 0), summarize(n_recs, 10_000)
    cmp = compare(o, n)
    L = [f"# Iteration report: `{old_v}` → `{new_v}`", "",
         f"Generated {meta['generated']} from `{meta['logs']}`, events {meta['since']}. "
         f"{meta['n_events']} events after dedupe; {meta['missing']} run ids without a readable run folder skipped; "
         f"{meta['bad']} unreadable lines.", "",
         f"| | `{old_v}` | `{new_v}` |", "|---|---|---|"]
    for label, f in [("runs", len), ("sets", lambda rs: len(by_set(rs))),
                     ("events", lambda rs: sum(sum(r["counts"].values()) for r in rs)),
                     ("set hours", lambda rs: f"{sum(r['hours'] for r in rs):.2f}")]:
        L.append(f"| {label} | {f(o_recs)} | {f(n_recs)} |")

    L += ["", "## Online metrics", "",
          f"Value [90 % bootstrap interval], then the sets and events behind it. Intervals resample whole sets "
          f"({DRAWS} draws) and need at least 2 sets; Δ is new − old.", "",
          f"| Metric | Better | `{old_v}` | `{new_v}` | Δ [90 % CI] | Verdict |", "|---|---|---|---|---|---|"]
    for key, label, direction, _, pct, _ in METRICS:
        c = cmp[key]
        d = "—" if c["delta"] is None else (f"{c['delta'] * 100:+.1f} pp" if pct else f"{c['delta']:+.2f}")
        if c["ci"]:
            d += f" [{c['ci'][0] * (100 if pct else 1):+.1f}, {c['ci'][1] * (100 if pct else 1):+.1f}]"
        arrow = {1: "↑", -1: "↓", 0: "diagnostic"}[direction]
        L.append(f"| {label} | {arrow} | {_cell(o[key], pct)} | {_cell(n[key], pct)} | {d} | {c['verdict'] or '—'} |")

    L += ["", "### Reject reasons (share of rejects)", "", f"| Reason | `{old_v}` | `{new_v}` |", "|---|---|---|"]
    reasons = [Counter(), Counter()]
    for i, rs in enumerate((o_recs, n_recs)):
        for r in rs:
            reasons[i].update(r["reasons"])
    for reason in sorted(set(reasons[0]) | set(reasons[1])) or ["(no rejects)"]:
        cells = [f"{c[reason] / sum(c.values()) * 100:.0f} % ({c[reason]})" if c[reason] else "—" for c in reasons]
        L.append(f"| {reason} | {cells[0]} | {cells[1]} |")

    L += ["", "### Per rank (top 10)", "",
          "Share of shown clips at that rank that got each outcome. Explains position bias: compare ranks, "
          "not only totals.", "",
          f"| Rank | `{old_v}` shown | impr | play | export | reject | `{new_v}` shown | impr | play | export | reject |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for rank in range(1, TOP + 1):
        row = [str(rank)]
        for rs in (o_recs, n_recs):
            c = sum((r["per_rank"].get(rank, Counter()) for r in rs), Counter())
            row.append(str(c["shown"]))
            row += [f"{c[k] / c['shown'] * 100:.0f} %" if c["shown"] else "—"
                    for k in ("impression", "play", "export", "reject")]
        L.append("| " + " | ".join(row) + " |")

    eo, en = model_registry.get(registry, old_v), model_registry.get(registry, new_v)
    om, nm = (eo or {}).get("offline_metrics") or {}, (en or {}).get("offline_metrics") or {}
    L += ["", "## Offline metrics (fixed test sets)", "",
          "From `models/registry.json` `offline_metrics`. Note: `clip_eval.py` and the fixed test sets don't exist "
          "yet, so these stay empty until a version is registered with them.", ""]
    if om or nm:
        L += [f"| Metric | `{old_v}` | `{new_v}` |", "|---|---|---|"]
        L += [f"| {k} | {om.get(k, '—')} | {nm.get(k, '—')} |" for k in sorted(set(om) | set(nm))]
    else:
        unregistered = [v for v, e in ((old_v, eo), (new_v, en)) if not e]
        L.append("No offline metrics recorded for either version"
                 + (f" ({', '.join(unregistered)} not in the registry)." if unregistered else "."))

    better_test = bool(eo and en) and model_registry.better_on_test(en, eo)
    worse = [label for key, label, *_ in METRICS if cmp[key]["verdict"] == "worse"]
    enough = o["export_rate"]["n_sets"] >= MIN_SETS and n["export_rate"]["n_sets"] >= MIN_SETS
    not_worse = enough and not worse
    online = (f"worse on {', '.join(worse)}" if worse else "not worse" if enough
              else f"insufficient data (need ≥ {MIN_SETS} sets with shown clips per version)")
    L += ["", "## Promotion", "",
          f"- Better on test: **{'yes' if better_test else 'no'}**",
          f"- Online vs `{old_v}`: **{online}**",
          f"- Eligible to become active: **{'yes' if better_test and not_worse else 'no'}** "
          "(rule: better on test AND not worse online)", ""]
    return "\n".join(L), better_test, not_worse


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"), required=True)
    ap.add_argument("--since", type=date.fromisoformat)
    ap.add_argument("--logs", type=Path, default=default_logs())
    ap.add_argument("--registry", type=Path, default=model_registry.REGISTRY)
    ap.add_argument("--out", type=Path, default=ROOT / "reports")
    ap.add_argument("--promote", action="store_true", help="make NEW active if the promotion rule allows it")
    args = ap.parse_args(argv)
    old_v, new_v = args.compare

    events, bad = load_events(args.logs, args.since)
    recs, missing = load_runs(args.logs, events)
    registry = model_registry.load(args.registry)
    meta = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "logs": args.logs,
            "since": f"since {args.since}" if args.since else "all dates", "n_events": len(events),
            "missing": missing, "bad": bad}
    md, better_test, not_worse = render(old_v, new_v, recs, meta, registry)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"iteration_{re.sub(r'[^\w.-]', '_', new_v)}.md"
    path.write_text(md, encoding="utf-8")
    print(f"wrote {path}")
    if args.promote:
        try:
            model_registry.promote(new_v, not_worse_online=not_worse, path=args.registry)
            print(f"promoted {new_v}")
        except model_registry.PromotionRefused as err:
            print(f"not promoted: {err}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
