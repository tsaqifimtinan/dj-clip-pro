"""models/registry.json (docs/TELEMETRY_PLAN.md §5.2): one entry per detector/model version.

Entry: {version, created_at, git_commit, train_set_ids, feature_schema_version, offline_metrics, notes, active}.
offline_metrics are higher-is-better (precision, recall, f1, ...).
Promotion rule: a version becomes active only if it beats the active one on test AND is not worse online.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

REGISTRY = Path(__file__).resolve().parent.parent / "models" / "registry.json"
FIELDS = ("version", "created_at", "git_commit", "train_set_ids", "feature_schema_version", "offline_metrics", "notes")


class PromotionRefused(Exception):
    pass


def load(path: Path = REGISTRY) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save(entries: list[dict[str, Any]], path: Path = REGISTRY) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def get(entries: list[dict[str, Any]], version: str) -> dict[str, Any] | None:
    return next((e for e in entries if e["version"] == version), None)


def active(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((e for e in entries if e.get("active")), None)


def append(entry: dict[str, Any], path: Path = REGISTRY) -> dict[str, Any]:
    """Add a new version (inactive). Promotion is a separate step."""
    missing = [f for f in FIELDS if f not in entry]
    if missing:
        raise ValueError(f"registry entry missing {missing}")
    entries = load(path)
    if get(entries, entry["version"]):
        raise ValueError(f"version {entry['version']} already registered")
    new = {**{f: entry[f] for f in FIELDS}, "active": False}
    save(entries + [new], path)
    return new


def better_on_test(new: dict[str, Any], old: dict[str, Any]) -> bool:
    """>= on every offline metric both report, > on at least one. False when nothing is comparable."""
    a, b = new.get("offline_metrics") or {}, old.get("offline_metrics") or {}
    shared = [k for k in a if k in b and isinstance(a[k], (int, float)) and isinstance(b[k], (int, float))]
    return bool(shared) and all(a[k] >= b[k] for k in shared) and any(a[k] > b[k] for k in shared)


def promote(version: str, *, not_worse_online: bool, path: Path = REGISTRY) -> None:
    entries = load(path)
    new = get(entries, version)
    if new is None:
        raise PromotionRefused(f"{version} is not registered")
    cur = active(entries)
    if cur is not None and cur is not new:
        if not better_on_test(new, cur):
            raise PromotionRefused(f"{version} does not beat active {cur['version']} on the test sets")
        if not not_worse_online:
            raise PromotionRefused(f"{version} is worse than {cur['version']} online, or has too little data")
    for e in entries:
        e["active"] = e is new
    save(entries, path)
