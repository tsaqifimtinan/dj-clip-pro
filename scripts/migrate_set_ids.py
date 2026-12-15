#!/usr/bin/env python3
"""One-off: move upload runs to the stable set_id upload_<audio sha256[:12]> (see dj_analyze._run).

usage: python scripts/migrate_set_ids.py [old_set_id ...] [--dry-run] [--logs data/logs] [--labels data/labels]

Stop the backend first: it appends to the event log. The old -> new mapping comes from run manifests
(source_kind "upload", audio_sha256 set, set_id not yet upload_<sha[:12]>), limited to the old set ids
given, if any. Rewrites set_id in
<logs>/events/*.jsonl and <logs>/runs/*/manifest.json, and merges <labels>/<old>.json into <labels>/<new>.json:
protected labels (manual, posted_clip, ...) are copied verbatim, app labels are kept, conflicts recomputed.
Manifests are rewritten last, so a run that stops halfway can be repeated; a finished one finds nothing to do.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from logs_to_labels import ROOT, default_logs, is_app, merge, write_json_atomic  # noqa: E402


def _replace(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def find_mapping(logs: Path, only: set[str] | None = None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for p in sorted((logs / "runs").glob("*/manifest.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        sha = m.get("audio_sha256")
        if m.get("source_kind") == "upload" and sha and m["set_id"] != f"upload_{sha[:12]}" \
                and (not only or m["set_id"] in only):
            mapping[m["set_id"]] = f"upload_{sha[:12]}"
    return mapping


def merge_label_docs(docs: list[dict], new_id: str) -> dict:
    """One doc from several: every distinct protected label once, app labels deduped by id (later wins)."""
    combined: dict = {}
    protected: list[dict] = []
    app: dict[str, dict] = {}
    for d in docs:
        combined.update({k: v for k, v in d.items() if k not in ("labels", "conflicts")})
        for lab in d.get("labels", []):
            if not is_app(lab):
                if lab not in protected:         # a repeated run must not duplicate hand-made labels
                    protected.append(lab)
            else:
                app[lab["id"]] = lab
    return merge({**combined, "labels": protected + list(app.values())}, new_id, [])


def migrate(logs: Path, labels_dir: Path, dry_run: bool, only: set[str] | None = None) -> dict[str, str]:
    mapping = find_mapping(logs, only)
    if not mapping:
        print("nothing to migrate")
        return mapping
    for old, new in sorted(mapping.items()):
        print(f"  {old} -> {new}")

    # 1. labels: write the merged file, then drop the old ones
    for new in sorted(set(mapping.values())):
        olds = sorted(o for o, n in mapping.items() if n == new)
        paths = [labels_dir / f"{new}.json"] + [labels_dir / f"{o}.json" for o in olds]
        docs = [json.loads(p.read_text(encoding="utf-8")) for p in paths if p.exists()]
        if not docs:
            continue
        doc = merge_label_docs(docs, new)
        n_prot = sum(not is_app(lab) for lab in doc["labels"])
        print(f"  labels {new}.json: {len(doc['labels'])} labels ({n_prot} protected), "
              f"{len(doc['conflicts'])} conflicts, from {[p.name for p in paths if p.exists()]}")
        if not dry_run:
            write_json_atomic(labels_dir / f"{new}.json", doc)
            for p in paths[1:]:
                p.unlink(missing_ok=True)

    # 2. events
    for path in sorted((logs / "events").glob("*.jsonl")):
        out, n = [], 0
        for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
            try:
                e = json.loads(line)
            except ValueError:
                out.append(line)                 # keep unreadable lines as they are
                continue
            if isinstance(e, dict) and e.get("set_id") in mapping:
                e["set_id"] = mapping[e["set_id"]]
                line, n = json.dumps(e, default=str) + "\n", n + 1
            out.append(line)
        if n:
            print(f"  {path.name}: {n} events")
            if not dry_run:
                _replace(path, "".join(out))

    # 3. manifests (the mapping's source, so last)
    for p in sorted((logs / "runs").glob("*/manifest.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        if m.get("set_id") in mapping:
            print(f"  manifest {p.parent.name}")
            if not dry_run:
                _replace(p, json.dumps({**m, "set_id": mapping[m["set_id"]]}, indent=2))
    if dry_run:
        print("dry run: nothing written")
    return mapping


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("only", nargs="*", help="old set ids to migrate (default: every upload set)")
    ap.add_argument("--dry-run", action="store_true", help="print what would change, write nothing")
    ap.add_argument("--logs", type=Path, default=default_logs())
    ap.add_argument("--labels", type=Path, default=ROOT / "data" / "labels")
    args = ap.parse_args(argv)
    migrate(args.logs, args.labels, args.dry_run, set(args.only))
    return 0


if __name__ == "__main__":
    sys.exit(main())
