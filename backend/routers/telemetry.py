"""POST /api/telemetry/events: usage events from the frontend into the local event log (docs/TELEMETRY_PLAN.md §3)."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.config import logger
from backend.services.telemetry.models import EventBatch, ManualClipAdd, validate_events
from backend.services.telemetry.run_artifacts import enabled, logs_dir, nearest_candidate
from backend.services.telemetry.writer import SeenIds, append_events

router = APIRouter()
_seen = SeenIds()


@router.post("/api/telemetry/events", status_code=202, response_model=None)
def post_events(batch: EventBatch) -> dict[str, int] | JSONResponse:
    # 403, not 5xx: the client re-queues on 5xx and would retry forever.
    if not enabled():
        return JSONResponse(status_code=403, content={
            "error": "Telemetry is disabled on this server.", "code": "TELEMETRY_DISABLED"})

    events, dropped = validate_events(batch.events)
    rows = []
    for e in events:
        if isinstance(e, ManualClipAdd):
            try:
                e.nearest_cand_id, e.nearest_cand_rank = nearest_candidate(e.run_id, e.start, e.end)
            except Exception:   # unreadable run: the event is still worth keeping
                logger.warning(f"Telemetry: no nearest candidate for run {e.run_id}", exc_info=True)
                e.nearest_cand_id = e.nearest_cand_rank = None
        rows.append(e.model_dump(mode="json"))

    try:
        written = append_events(logs_dir(), rows, _seen)
    except OSError:
        logger.warning("Telemetry: event log write failed", exc_info=True)
        return JSONResponse(status_code=503, content={
            "error": "Could not write the event log; retry later.", "code": "TELEMETRY_WRITE_FAILED"})
    return {"written": written, "dropped": dropped}
