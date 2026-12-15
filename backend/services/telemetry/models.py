"""Telemetry event schema (docs/TELEMETRY_PLAN.md §3.1-3.2). Events are validated one by one, never as a batch."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Union
from uuid import UUID

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, model_validator

RejectReason = Literal["wrong_moment", "bad_start", "bad_end", "boring", "audio_issue", "duplicate", "other"]
RUN_ID_PATTERN = r"^r_\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z_[0-9a-f]{4}$"   # also guards the runs/<run_id> path
Short = Annotated[str, Field(min_length=1, max_length=200)]
Seconds = Annotated[float, Field(ge=0, le=86_400)]


class ClipRef(BaseModel):
    clip_id: Short
    cand_id: int = Field(ge=0)
    rank: int = Field(ge=1)
    start: Seconds
    end: Seconds
    score: float

    @model_validator(mode="after")
    def _order(self) -> "ClipRef":
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class _Base(BaseModel):
    event_id: UUID              # client-generated -> idempotent writes
    ts: datetime                # client time; the writer adds received_at
    session_id: Short
    run_id: Annotated[str, Field(pattern=RUN_ID_PATTERN)]
    set_id: Short
    app_version: Short


class RunViewed(_Base):
    type: Literal["run_viewed"]
    n_shown: int = Field(ge=0)


class ClipImpression(_Base):
    type: Literal["clip_impression"]
    clip: ClipRef


class ClipPlay(_Base):
    type: Literal["clip_play"]
    clip: ClipRef
    from_s: Seconds


class ClipPlayEnd(_Base):
    type: Literal["clip_play_end"]
    clip: ClipRef
    watched_s: Seconds
    completed: bool


class ClipKeep(_Base):
    type: Literal["clip_keep"]
    clip: ClipRef


class ClipReject(_Base):
    type: Literal["clip_reject"]
    clip: ClipRef
    reason: RejectReason


class ClipTrim(_Base):
    type: Literal["clip_trim"]
    clip: ClipRef
    new_start: Seconds
    new_end: Seconds


class ClipExport(_Base):
    type: Literal["clip_export"]
    clip: ClipRef
    final_start: Seconds
    final_end: Seconds
    format: Short


class ClipCaptionCopy(_Base):
    type: Literal["clip_caption_copy"]
    clip: ClipRef


class ClipDelete(_Base):
    type: Literal["clip_delete"]
    clip: ClipRef


class ManualClipAdd(_Base):
    type: Literal["manual_clip_add"]
    start: Seconds
    end: Seconds
    nearest_cand_id: int | None = None      # filled by the backend from the run's candidates
    nearest_cand_rank: int | None = None

    @model_validator(mode="after")
    def _order(self) -> "ManualClipAdd":
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


TelemetryEvent = Annotated[
    Union[RunViewed, ClipImpression, ClipPlay, ClipPlayEnd, ClipKeep, ClipReject,
          ClipTrim, ClipExport, ClipCaptionCopy, ClipDelete, ManualClipAdd],
    Field(discriminator="type"),
]
_event_adapter: TypeAdapter[TelemetryEvent] = TypeAdapter(TelemetryEvent)


class EventBatch(BaseModel):
    # Any, not TelemetryEvent (or even dict): one bad item must not reject the whole batch.
    events: list[Any] = Field(max_length=200)


def validate_events(items: list[Any]) -> tuple[list[BaseModel], int]:
    """(valid events, number dropped)."""
    valid: list[BaseModel] = []
    for item in items:
        try:
            valid.append(_event_adapter.validate_python(item))
        except ValidationError:
            pass
    return valid, len(items) - len(valid)
