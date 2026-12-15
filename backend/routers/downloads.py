from __future__ import annotations

import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse

from backend.config import EXPORTS_DIR, logger
from backend.schemas.downloads import BatchDownloadRequest, PrepareSourceRequest, RawClipDownloadRequest, RawVideoDownloadRequest
from backend.utils.local_source import resolve_media_ref
from backend.services.download_service import (
    batch_download_jobs,
    batch_status,
    cancel_batch_download_job,
    cleanup_batch_download_job,
    clip_slice_key,
    iter_zip_stream,
    run_batch_download_job,
    sweep_batch_download_jobs,
    zip_entry_name,
    cancel_master_source_job,
    cancel_raw_download_job,
    cancel_raw_clip_download_job,
    find_master_source_video,
    master_source_jobs,
    raw_clip_download_jobs,
    raw_download_jobs,
    run_master_source_job,
    run_raw_clip_download_job,
    run_raw_download_job,
)

router = APIRouter(tags=["Downloads"])


@router.get("/api/source-status")
async def get_source_status(
    video_id: Optional[str] = None,
    video_url: Optional[str] = None,
    required_duration: Optional[float] = None
):
    """
    Checks if a master source video (1080p HD) is cached locally on disk.
    If ready, clip slicing can be executed in ~1 second via local FFmpeg.
    """
    v_url = video_url.strip() if video_url else ""
    master_path = find_master_source_video(video_id or "", v_url, required_duration=required_duration)
    if master_path and master_path.exists():
        size_mb = round(master_path.stat().st_size / (1024 * 1024), 1)
        return {
            "ready": True,
            "video_id": video_id,
            "filename": master_path.name,
            "size_mb": size_mb,
            "download_url": f"/api/download-rendered/{master_path.name}"
        }
    return {
        "ready": False,
        "video_id": video_id,
        "filename": None,
        "size_mb": 0.0
    }


@router.post("/api/prepare-source")
async def handle_prepare_source(req: PrepareSourceRequest, background_tasks: BackgroundTasks, http_request: Request):
    """
    Initiates Phase 1: Downloading/acquiring the full master source video (1080p).
    If already cached, completes immediately.
    """
    if resolve_media_ref(http_request, req.video_id, req.video_url, req.source_type)[1]:
        raise HTTPException(status_code=422, detail="Local files render on the server from disk; nothing to prepare.")
    v_url = req.video_url.strip() if req.video_url else ""
    if req.video_id and (req.video_id.startswith("gdrive_") or req.video_id.startswith("upload_")):
        if not v_url.startswith("/api/video/"):
            v_url = f"/api/video/{req.video_id}"
    elif not v_url:
        if req.video_id:
            v_url = f"https://www.youtube.com/watch?v={req.video_id}"
    elif not v_url.startswith("http") and not v_url.startswith("/api/video/"):
        v_url = f"https://www.youtube.com/watch?v={v_url}"

    existing = find_master_source_video(req.video_id or "", v_url, required_duration=req.max_end_time)
    if existing and existing.exists():
        size_mb = round(existing.stat().st_size / (1024 * 1024), 1)
        job_id = f"ready_{str(uuid.uuid4())[:6]}"
        master_source_jobs[job_id] = {
            "job_id": job_id,
            "status": "ready",
            "progress_percent": 100.0,
            "downloaded": f"{size_mb} MB",
            "total": f"{size_mb} MB",
            "speed": "",
            "eta": "",
            "filename": existing.name,
            "detail": f"Video bahan master 1080p siap ({size_mb} MB)",
            "error": None
        }
        return {"job_id": job_id, "status": "ready"}

    job_id = str(uuid.uuid4())[:8]
    master_source_jobs[job_id] = {
        "job_id": job_id,
        "status": "starting",
        "progress_percent": 5.0,
        "downloaded": "",
        "total": "",
        "speed": "",
        "eta": "",
        "filename": None,
        "detail": "Menghubungkan ke server YouTube...",
        "error": None
    }
    background_tasks.add_task(
        run_master_source_job,
        job_id,
        v_url,
        req.video_id or "",
        req.cookies,
        req.max_end_time,
        req.clips
    )
    return {"job_id": job_id, "status": "starting"}


@router.get("/api/prepare-source-status/{job_id}")
async def get_prepare_source_status(job_id: str):
    job = master_source_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Master source job not found")
    return {
        "job_id": job.get("job_id", job_id),
        "status": job.get("status", "unknown"),
        "progress_percent": float(job.get("progress_percent", 0.0) or 0.0),
        "downloaded": str(job.get("downloaded", "") or ""),
        "total": str(job.get("total", "") or ""),
        "speed": str(job.get("speed", "") or ""),
        "eta": str(job.get("eta", "") or ""),
        "filename": job.get("filename"),
        "detail": str(job.get("detail", "") or ""),
        "error": job.get("error")
    }


@router.post("/api/cancel-prepare-source/{job_id}")
async def handle_cancel_prepare_source(job_id: str):
    cancelled = cancel_master_source_job(job_id)
    return {"job_id": job_id, "cancelled": cancelled}


@router.post("/api/download-raw-video")
async def handle_download_raw_video(req: RawVideoDownloadRequest, background_tasks: BackgroundTasks, http_request: Request):
    if resolve_media_ref(http_request, req.video_id, req.video_url, req.source_type)[1]:
        raise HTTPException(status_code=422, detail="Local files download directly: GET /api/local-media/<id>?download=1.")
    v_url = req.video_url.strip() if req.video_url else ""
    if req.video_id and (req.video_id.startswith("gdrive_") or req.video_id.startswith("upload_")):
        if not v_url.startswith("/api/video/"):
            v_url = f"/api/video/{req.video_id}"
    elif not v_url:
        if req.video_id:
            v_url = f"https://www.youtube.com/watch?v={req.video_id}"
    elif not v_url.startswith("http") and not v_url.startswith("/api/video/"):
        v_url = f"https://www.youtube.com/watch?v={v_url}"

    job_id = str(uuid.uuid4())[:8]
    safe_id = re.sub(r'[^a-zA-Z0-9_-]', '_', req.video_id or "youtube_video")
    filename = f"{safe_id}_raw_{int(time.time())}.mp4"
    out_path = str(EXPORTS_DIR / filename)

    clean_title = re.sub(r'[\\/*?:"<>|]', "", (req.title or "").strip())
    download_title = f"{clean_title} (Full Video)" if clean_title else f"{safe_id} (Full Video)"

    raw_download_jobs[job_id] = {
        "job_id": job_id,
        "status": "starting",
        "progress_percent": 0.0,
        "downloaded": "",
        "total": "",
        "speed": "",
        "eta": "",
        "download_url": None,
        "filename": f"{download_title}.mp4",
        "error": None
    }

    background_tasks.add_task(run_raw_download_job, job_id, v_url, out_path, filename, download_title, req.cookies, req.video_id)
    return {"job_id": job_id, "status": "starting"}


@router.get("/api/download-raw-status/{job_id}")
async def get_raw_download_status(job_id: str):
    job = raw_download_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Download job not found")
    return job


@router.post("/api/download-raw-cancel/{job_id}")
async def handle_cancel_raw_download(job_id: str):
    cancelled = cancel_raw_download_job(job_id)
    return {"job_id": job_id, "cancelled": cancelled}


def _resolve_clip_source(http_request: Request, video_id: str, video_url: str, source_type: Optional[str]) -> Tuple[str, bool]:
    """(v_url, is_local) for slicing clips out of a result's source."""
    ref, is_local = resolve_media_ref(http_request, video_id, video_url, source_type)
    v_url = (video_url or "").strip()
    if is_local:
        v_url = ref   # registered, re-validated path: sliced in place, never looked up online
    elif video_id and (video_id.startswith("gdrive_") or video_id.startswith("upload_")):
        if not v_url.startswith("/api/video/"):
            v_url = f"/api/video/{video_id}"
    elif not v_url:
        if video_id:
            v_url = f"https://www.youtube.com/watch?v={video_id}"
    elif not v_url.startswith("http") and not v_url.startswith("/api/video/"):
        v_url = f"https://www.youtube.com/watch?v={v_url}"
    return v_url, is_local


@router.post("/api/download-raw-clip")
async def handle_download_raw_clip(req: RawClipDownloadRequest, background_tasks: BackgroundTasks, http_request: Request):
    v_url, is_local = _resolve_clip_source(http_request, req.video_id, req.video_url, req.source_type)

    job_id = str(uuid.uuid4())[:8]
    clean_title = re.sub(r'[\\/*?:"<>|]', "", (req.title or "clip").strip()) or "clip"
    download_title = f"{clean_title} (raw)"

    raw_clip_download_jobs[job_id] = {
        "job_id": job_id,
        "status": "starting",
        "stage": "Menyiapkan antrean...",
        "current_step": 1,
        "total_steps": 4,
        "step_name": "Ambil Bahan",
        "started_at": time.time(),
        "progress_percent": 0.0,
        "downloaded": "",
        "total": "",
        "speed": "",
        "eta": "",
        "title": download_title,
        "download_url": None,
        "filename": f"{download_title}.mp4",
        "slice_key": clip_slice_key(req.video_id, req.start_time, req.end_time, req.aspect_ratio),
        "error": None
    }

    background_tasks.add_task(
        run_raw_clip_download_job,
        job_id,
        v_url,
        req.video_id,
        req.start_time,
        req.end_time,
        req.title,
        req.cookies,
        req.proxy,
        is_local,
        req.aspect_ratio,
    )
    return {"job_id": job_id, "status": "starting"}


@router.get("/api/download-raw-clip-status/{job_id}")
async def get_raw_clip_download_status(job_id: str):
    job = raw_clip_download_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Clip download job not found")
    return job


@router.post("/api/download-raw-clip-cancel/{job_id}")
async def handle_cancel_raw_clip_download(job_id: str):
    cancelled = cancel_raw_clip_download_job(job_id)
    return {"job_id": job_id, "cancelled": cancelled}


@router.post("/api/clips/batch-download")
async def handle_batch_download(req: BatchDownloadRequest, background_tasks: BackgroundTasks, http_request: Request):
    """Starts slicing every listed clip; poll /status, then GET /download for one ZIP."""
    if not req.clips:
        raise HTTPException(status_code=400, detail="No clips provided")
    sweep_batch_download_jobs()
    v_url, is_local = _resolve_clip_source(http_request, req.video_id, req.video_url, req.source_type)
    now = time.time()
    job_id = uuid.uuid4().hex[:10]
    batch_download_jobs[job_id] = {
        "job_id": job_id,
        "state": "running",
        "done": 0,
        "total": len(req.clips),
        "succeeded": 0,
        "failed": 0,
        "error": None,
        "aspect_ratio": req.aspect_ratio,
        "archive_name": time.strftime("djclippro_clips_%Y%m%d_%H%M%S", time.localtime(now)) + f"_{req.aspect_ratio.replace(':', 'x')}.zip",
        "names": [zip_entry_name(i, c.title) for i, c in enumerate(req.clips)],
        "files": [None] * len(req.clips),
        "errors": [],
        "sub_jobs": [],
        "created_files": [],
        "last_seen": now,
        "finished_at": None,
    }
    background_tasks.add_task(
        run_batch_download_job, job_id, v_url, req.video_id, [c.model_dump() for c in req.clips],
        req.cookies, req.proxy, is_local, req.aspect_ratio,
    )
    return batch_status(batch_download_jobs[job_id])


def _batch_job(job_id: str) -> dict:
    job = batch_download_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Batch download not found or expired")
    return job


@router.get("/api/clips/batch-download/status/{job_id}")
async def get_batch_download_status(job_id: str):
    job = _batch_job(job_id)
    job["last_seen"] = time.time()
    return batch_status(job)


@router.post("/api/clips/batch-download/cancel/{job_id}")
async def handle_cancel_batch_download(job_id: str):
    return {"job_id": job_id, "cancelled": cancel_batch_download_job(job_id)}


@router.get("/api/clips/batch-download/download/{job_id}")
def download_batch_zip(job_id: str):
    job = _batch_job(job_id)
    if job["state"] != "ready":
        raise HTTPException(status_code=409, detail=f"Batch is {job['state']}, not ready")
    entries = [(name, Path(f)) for name, f in zip(job["names"], job["files"]) if f and Path(f).is_file()]
    errors_text = ""
    if job["errors"]:
        errors_text = f"{job['failed']} of {job['total']} clips failed to slice:\n\n" + "\n".join(job["errors"]) + "\n"

    def stream():
        yield from iter_zip_stream(entries, errors_text)
        cleanup_batch_download_job(job_id)   # only after the last byte; a dropped connection keeps it for the TTL

    return StreamingResponse(
        stream(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{job["archive_name"]}"'},
    )
