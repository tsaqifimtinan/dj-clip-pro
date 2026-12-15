# DJ Clip Pro — Detection telemetry & iteration logs (Phase 8-T)

Companion to `docs/CLIP_ACCURACY_PLAN.md`. **Replaces Phase 8g** there and should be built **before 8c**, so every analysis run and every click from then on becomes training data and a before/after measurement.

Goal: one command turns the logs into (a) new labels for training and (b) an "iteration report" that compares model versions on real usage.

---

## 1. What gets logged

Two kinds of records:

| Kind | Where | Written by | Purpose |
|---|---|---|---|
| **Run artifacts** | `data/logs/runs/<run_id>/` | backend, at the end of each analysis | What the detector saw and decided: config, versions, **every candidate with features and score** |
| **Event log** | `data/logs/events/YYYY-MM-DD.jsonl` | frontend → backend endpoint | What you did with the result: play, keep, reject, trim, export, add a missed clip |

Every event carries `run_id`, so any click can be joined back to the exact features, model version and config that produced the clip.

### 1.1 Why log *all* candidates, not just the shown clips
The ranker (8e) needs negatives and needs to know what it ranked 11th–80th. If only shown clips are logged, you can't retrain without re-running analysis, and you can't tell whether a missed moment was "never a candidate" (fix the generator) or "candidate ranked too low" (fix the ranker).

---

## 2. Run artifacts

```
data/logs/runs/<run_id>/
  manifest.json        # identity + versions + timings
  candidates.parquet   # one row per candidate (fallback: candidates.jsonl.gz)
  shown.json           # final clip list sent to the UI, with rank
```

`manifest.json`:

```json
{
  "run_id": "r_2026-12-13T06-01-22Z_7f3a",
  "set_id": "acip-2026-11-club",
  "audio_sha256": "9b1c…",
  "duration_s": 5412.0,
  "source_kind": "upload",
  "detector_version": "heuristic-1.3.0",
  "model_version": null,
  "config_hash": "c4e2…",
  "config": {"min_gap_s": 45, "drop_threshold": 0.62},
  "feature_schema_version": 3,
  "git_commit": "a1b2c3d",
  "genre_profile": "tech-house",
  "timings_ms": {"decode": 4100, "features": 22800, "rank": 90},
  "created_at": "2026-12-13T06:01:22Z"
}
```

`candidates.parquet` columns: `cand_id, start, end, peak, heuristic_score, model_score, rank (null if not shown), shown (bool)`, then every feature column (`f_*`). Schema version comes from `feature_schema_version`.

---

## 3. Event schema

### 3.1 Events

| `type` | When | Payload | Derived label |
|---|---|---|---|
| `run_viewed` | results page opens | `n_shown` | — |
| `clip_impression` | clip card scrolled into view (≥50 % for 1 s) | `clip` | needed for position bias |
| `clip_play` | preview starts | `clip`, `from_s` | — |
| `clip_play_end` | preview stops | `clip`, `watched_s`, `completed` | skip in < 3 s = weak negative |
| `clip_keep` | Keep pressed | `clip` | quality 2 |
| `clip_reject` | Reject pressed | `clip`, `reason` | quality 0 (`reject`) |
| `clip_trim` | trim saved | `clip`, `new_start`, `new_end` | boundary label |
| `clip_export` | render/download | `clip`, `final_start`, `final_end`, `format` | quality 3, the strongest signal |
| `clip_caption_copy` | copy caption | `clip` | weak positive |
| `manual_clip_add` | user makes a clip the detector didn't suggest | `start`, `end`, `nearest_cand_id`, `nearest_cand_rank` | quality 3 **missed positive** |
| `clip_delete` | clip removed from the list | `clip` | weak negative |

`reason` for rejects (chips on the card, one tap): `wrong_moment`, `bad_start`, `bad_end`, `boring`, `audio_issue`, `duplicate`, `other`. `bad_start`/`bad_end` mean the moment is right but the boundaries are wrong, so they are boundary labels, not ranking negatives.

`clip` is always self-contained, so logs survive even if run artifacts are pruned:

```json
{"clip_id": "r_…_7f3a:3", "cand_id": 41, "rank": 3, "start": 1230.0, "end": 1262.0, "score": 0.81}
```

### 3.2 Backend models

```python
# backend/services/telemetry/models.py
from __future__ import annotations
from datetime import datetime
from typing import Annotated, Literal, Union
from uuid import UUID
from pydantic import BaseModel, Field, model_validator

RejectReason = Literal["wrong_moment", "bad_start", "bad_end", "boring",
                       "audio_issue", "duplicate", "other"]

class ClipRef(BaseModel):
    clip_id: str
    cand_id: int
    rank: int = Field(ge=1)
    start: float = Field(ge=0)
    end: float
    score: float

    @model_validator(mode="after")
    def _order(self) -> "ClipRef":
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self

class _Base(BaseModel):
    event_id: UUID              # client-generated → idempotent writes
    ts: datetime                # client time; server adds received_at
    session_id: str
    run_id: str
    set_id: str
    app_version: str

class RunViewed(_Base):        type: Literal["run_viewed"]; n_shown: int
class ClipImpression(_Base):   type: Literal["clip_impression"]; clip: ClipRef
class ClipPlay(_Base):         type: Literal["clip_play"]; clip: ClipRef; from_s: float
class ClipPlayEnd(_Base):      type: Literal["clip_play_end"]; clip: ClipRef; watched_s: float; completed: bool
class ClipKeep(_Base):         type: Literal["clip_keep"]; clip: ClipRef
class ClipReject(_Base):       type: Literal["clip_reject"]; clip: ClipRef; reason: RejectReason
class ClipTrim(_Base):         type: Literal["clip_trim"]; clip: ClipRef; new_start: float; new_end: float
class ClipExport(_Base):       type: Literal["clip_export"]; clip: ClipRef; final_start: float; final_end: float; format: str
class ClipCaptionCopy(_Base):  type: Literal["clip_caption_copy"]; clip: ClipRef
class ClipDelete(_Base):       type: Literal["clip_delete"]; clip: ClipRef
class ManualClipAdd(_Base):
    type: Literal["manual_clip_add"]
    start: float; end: float
    nearest_cand_id: int | None; nearest_cand_rank: int | None  # filled by backend

TelemetryEvent = Annotated[
    Union[RunViewed, ClipImpression, ClipPlay, ClipPlayEnd, ClipKeep, ClipReject,
          ClipTrim, ClipExport, ClipCaptionCopy, ClipDelete, ManualClipAdd],
    Field(discriminator="type"),
]

class EventBatch(BaseModel):
    events: list[TelemetryEvent] = Field(max_length=200)
```

### 3.3 Writer

```python
# backend/services/telemetry/writer.py
from __future__ import annotations
import fcntl, json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

def append_events(root: Path, events: Iterable[dict], seen: set[str]) -> int:
    """Append validated events to today's JSONL. Skips duplicate event_ids
    (client retries / sendBeacon double-fire). Returns count written."""
    now = datetime.now(timezone.utc)
    path = root / "events" / f"{now:%Y-%m-%d}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = [e for e in events if (eid := str(e["event_id"])) not in seen and not seen.add(eid)]
    if not fresh:
        return 0
    lines = "".join(json.dumps({**e, "received_at": now.isoformat()}, default=str) + "\n" for e in fresh)
    with path.open("a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)        # safe with multiple uvicorn workers
        try:
            f.write(lines)
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    return len(fresh)
```

`seen` is an in-memory LRU of recent `event_id`s (~10k). The log reader also dedupes by `event_id`, so a restart can't double-count.

Endpoint: `POST /api/telemetry/events` (body `EventBatch`) → `202 {"written": n}`. Invalid events are dropped individually and counted in the response, never failing the batch. Error code `TELEMETRY_DISABLED` when off. For `manual_clip_add`, the backend fills `nearest_cand_*` from the run's candidates before writing.

### 3.4 Frontend client

```ts
// src/shared/telemetry.ts
import type { TelemetryEventInput } from "./telemetryTypes"; // mirrors models.py

const ENDPOINT = "/api/telemetry/events";
const MAX_BATCH = 20;
const FLUSH_MS = 5_000;

const queue: Array<TelemetryEventInput & { event_id: string; ts: string }> = [];
const sessionId: string = crypto.randomUUID();
let timer: ReturnType<typeof setTimeout> | null = null;

// No-op in the static demo (mockApi) or when disabled in settings
const enabled = (): boolean =>
  import.meta.env.VITE_TELEMETRY !== "off" && !import.meta.env.VITE_DEMO;

export function track(e: Omit<TelemetryEventInput, "session_id" | "app_version">): void {
  if (!enabled()) return;
  queue.push({
    ...e,
    session_id: sessionId,
    app_version: __APP_VERSION__,
    event_id: crypto.randomUUID(),
    ts: new Date().toISOString(),
  } as TelemetryEventInput & { event_id: string; ts: string });
  if (queue.length >= MAX_BATCH) void flush();
  else timer ??= setTimeout(() => void flush(), FLUSH_MS);
}

export async function flush(): Promise<void> {
  if (timer) { clearTimeout(timer); timer = null; }
  const batch = queue.splice(0, queue.length);
  if (batch.length === 0) return;
  try {
    const res = await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ events: batch }),
      keepalive: true,
    });
    if (!res.ok && res.status >= 500) queue.unshift(...batch); // retry later; server dedupes
  } catch {
    queue.unshift(...batch.slice(-200)); // offline: keep the most recent, bounded
  }
}

// Last chance on tab close / navigation
addEventListener("pagehide", () => {
  if (queue.length === 0) return;
  navigator.sendBeacon(ENDPOINT, new Blob([JSON.stringify({ events: queue.splice(0) })],
    { type: "application/json" }));
});
```

Hook points: clip card (impression via `IntersectionObserver`, play, keep, reject + reason chips, trim save, caption copy, delete), export flow (after render succeeds, not on click), "add clip" on the timeline. Keep/Reject chips follow Studio Utility: neutral fills, accent only on the selected state.

---

## 4. Turning logs into training data

`scripts/logs_to_labels.py [--since 2026-12-01]`

1. Read events, dedupe by `event_id`, group by `(set_id, clip_id)`, sort by `ts`.
2. Resolve each clip to **one** final label, strongest signal wins:
   `export (3) > manual_add (3) > keep (2) > caption_copy (1, weak) > reject (0) > quick-skip/delete (weak 0)`.
   The latest of `keep` and `reject` wins if you change your mind.
3. Boundaries: `final_start/end` from export, else the last trim. `bad_start`/`bad_end` rejects become boundary labels with no ranking label.
4. Write into `data/labels/<set_id>.json` with `origin: "app_export" | "app_keep" | "app_reject" | "app_trim" | "app_manual"`. **Never overwrite `manual` or `posted_clip` labels**; if they conflict, keep both and flag it in the output.
5. Weak signals go in `labels[].weight` (≈0.3) so the trainer can down-weight them.

`clip_train_ranker.py` then joins labels with `candidates.parquet` from the matching runs, so you don't need to recompute features. If the schema version differs from the current one, it recomputes for that set only.

---

## 5. Iteration report (the "did it improve?" log)

`scripts/iteration_report.py --compare heuristic-1.3.0 ranker-0.2.0 [--since …]` → `reports/iteration_<new>.md`

### 5.1 Online metrics (from usage logs, per model version)

| Metric | Definition | Better |
|---|---|---|
| **Export rate @10** | exported clips ÷ shown clips (top 10) | ↑ |
| **Keep rate** | (keep + export) ÷ clips with any decision | ↑ |
| **Reject rate** + reason breakdown | rejects ÷ decided clips | ↓ |
| **Misses per hour** | `manual_clip_add` ÷ set hours | ↓ |
| **Miss type** | % of manual adds where `nearest_cand_rank` is null/far (generator miss) vs. candidate existed but ranked low (ranker miss) | tells you what to fix |
| **Mean trim distance** | mean \|Δstart\| + \|Δend\| on trimmed/exported clips | ↓ |
| **Rank of first export** | median rank of the first exported clip per run | ↓ |
| **Time to first export** | `run_viewed` → first `clip_export` | ↓ |

The report also includes **offline** metrics from `clip_eval.py` on the fixed test sets, so each version shows both kinds side by side, plus the set count and event count behind each number, and a bootstrap 90 % interval so a +2 % on 4 sets isn't read as real.

### 5.2 Model registry
`models/registry.json`, one entry per version: `version, created_at, git_commit, train_set_ids, feature_schema_version, offline_metrics, notes`. `retrain` appends to it; the report reads it. Promote a version (`"active": true`) only if it beats the active one on test **and** isn't worse on online metrics.

### 5.3 Position bias
Clips higher in the list get more plays and exports just because they're on top. Two fixes:
- Online metrics are computed **per rank** as well as overall, and the trainer weights examples by inverse propensity (based on impression and play rates per rank).
- Optional `TELEMETRY_EXPLORE=0.1`: in 10 % of runs, swap one random clip from candidates ranked 11–20 into slot 8–10, marked `explore: true` in `shown.json`. That gives unbiased feedback on what the ranker would have missed. Off by default.

---

## 6. Privacy, size and retention

- Local only: logs live in `data/logs/` (gitignored); no third-party analytics.
- No file paths or titles in events: `set_id` and `audio_sha256` only. The manifest may keep a local source path for your own convenience.
- The static demo site never logs (no backend; `enabled()` is false).
- Size: about 1–3 MB of candidate parquet per 1-hour set; events are tiny. `scripts/logs_prune.py --keep-days 365` deletes old run artifacts but keeps manifests and events.
- Settings toggle: "Help improve detection (store usage locally)", on by default for you.

---

## 7. Phases

| Phase | Deliverable | Done when |
|---|---|---|
| **T1** | Backend: run artifacts at end of analysis (manifest, candidates, shown), `run_id` returned to the frontend; `detector_version` / `config_hash` / `feature_schema_version` constants | One analysis writes a full run folder; existing outputs unchanged |
| **T2** | Telemetry models, writer, `POST /api/telemetry/events`, tests (dedupe, bad events dropped, lock) | curl test writes JSONL |
| **T3** | Frontend `telemetry.ts` + hooks + Keep/Reject/reason chips + "add clip" flow | Manual session produces each event type once |
| **T4** | `logs_to_labels.py`, `iteration_report.py`, `models/registry.json` | Report generated from a real session; labels merge without touching manual ones |
| **T5** (later) | Position-bias weighting + exploration flag | Per-rank table in report |

---

## Kickoff prompt for Claude Code (T1–T2)

```
Read docs/CLIP_ACCURACY_PLAN.md, docs/TELEMETRY_PLAN.md and
docs/DETECTOR_AUDIT.md (if present). Implement phases T1 and T2 only.

T1:
- At the end of each clip analysis, write data/logs/runs/<run_id>/
  manifest.json, candidates.parquet (fallback candidates.jsonl.gz if pyarrow
  isn't installed), shown.json, exactly as in §2.
- Log ALL candidates the detector scored, with every feature it computed
  (prefix f_), not only the shown clips.
- Add DETECTOR_VERSION, FEATURE_SCHEMA_VERSION and a stable config_hash.
- Return run_id and cand_id per clip to the frontend (additive fields only).
- Do not change detection results; add a test that output is identical
  with logging on and off.

T2:
- backend/services/telemetry/{models.py, writer.py} from §3.2–3.3,
  router POST /api/telemetry/events, TELEMETRY_ENABLED env flag,
  error code TELEMETRY_DISABLED, nearest_cand_* fill for manual_clip_add.
- Tests: dedupe by event_id, one invalid event doesn't fail the batch,
  concurrent appends don't interleave lines.

Rules: data/ is gitignored; type hints; production-ready error handling;
logging failures must never break analysis (catch, log a warning, continue).
Stop and report files changed, test results and a sample manifest.json.
```

## Kickoff prompt for Claude Code (T3–T4)

```
Read docs/TELEMETRY_PLAN.md. Implement T3 and T4.

T3: src/shared/telemetry.ts and telemetryTypes.ts (mirror models.py) from
§3.4; hook every event in §3.1 into the clip cards, export flow (fire after
render succeeds) and timeline "add clip". Keep/Reject + reason chips in
Studio Utility style. No-op in demo mode.

T4: scripts/logs_to_labels.py (§4), scripts/iteration_report.py (§5.1–5.2,
including bootstrap intervals), models/registry.json.

Stop and report; include a sample report generated from a short real session.
```
