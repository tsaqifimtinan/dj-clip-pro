"""Localhost-only "Use file path" source for DJ mode: the server reads a file on the user's own disk in place.

Accepted only when the server runs in local (desktop) mode AND the request comes from loopback. Every refusal is an
HTTPException (403 for "not allowed here", 422 for "bad or unreadable path"), never a 500.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from backend.services.system_service import is_server_environment

ALLOWED_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".mp4", ".mov", ".mkv", ".webm"}
LOOPBACK_IPS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
SF_DATALESS = 0x40000000   # macOS st_flags: iCloud "Optimize Mac Storage" evicted file (content not on disk)

NOT_LOCAL_MSG = "file not available locally; download it first"
PERMISSION_MSG = ("Permission denied reading this file. Allow the app (your terminal or Python) in "
                  "System Settings > Privacy & Security > Files and Folders (or Full Disk Access), then retry.")


def _host_of(value: Optional[str]) -> Optional[str]:
    try:
        return urlsplit(value if "//" in value else f"//{value}").hostname if value else None
    except ValueError:
        return "invalid"


def require_local_client(request: Request) -> None:
    """403 unless local mode + loopback peer. Host/Origin checks stop DNS rebinding and cross-site pages in the
    user's own browser, which also arrive from 127.0.0.1."""
    peer = request.client.host if request.client else None
    origin = request.headers.get("origin")
    if (is_server_environment() or peer not in LOOPBACK_IPS
            or _host_of(request.headers.get("host")) not in LOOPBACK_HOSTS
            or (origin is not None and _host_of(origin) not in LOOPBACK_HOSTS)
            or request.headers.get("sec-fetch-site") == "cross-site"):   # e.g. <video src> embedded by another site
        raise HTTPException(status_code=403, detail="source_path is only accepted from localhost on a local install.")


def validate_source_path(raw: str) -> Path:
    """Resolved, readable, non-empty regular media file, or HTTPException(422)."""
    try:
        p = Path(raw.strip()).expanduser()
        if not p.is_absolute():
            raise HTTPException(status_code=422, detail="source_path must be an absolute path.")
        real = Path(os.path.realpath(p))   # follows symlinks and '..': every check below is on the real target
        if real.suffix.lower() == ".icloud":   # pre-Sonoma iCloud placeholder: ".Song.mp3.icloud"
            raise HTTPException(status_code=422, detail=NOT_LOCAL_MSG)
        if real.suffix.lower() not in ALLOWED_EXTS:
            raise HTTPException(status_code=422, detail=f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_EXTS))}")
        st = real.stat()
        if not stat.S_ISREG(st.st_mode):
            raise HTTPException(status_code=422, detail="source_path must be a regular file.")
        if st.st_size == 0 or getattr(st, "st_flags", 0) & SF_DATALESS:
            raise HTTPException(status_code=422, detail=NOT_LOCAL_MSG)
        with open(real, "rb") as f:   # macOS privacy (TCC) blocks here, not at stat()
            f.read(1)
        return real
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=422, detail=NOT_LOCAL_MSG)
    except PermissionError:
        raise HTTPException(status_code=422, detail=PERMISSION_MSG)
    except (OSError, ValueError) as e:   # NUL bytes, name too long, I/O errors on the volume
        raise HTTPException(status_code=422, detail=f"Cannot read source_path: {e}")


def resolve_local_source(raw: str, request: Request) -> Path:
    require_local_client(request)
    return validate_source_path(raw)


def local_video_id(path: Path) -> str:
    """Stable per file version: same path + size + mtime reuses the cached DJ features."""
    st = path.stat()
    return "local_" + hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def video_dims(path: Path) -> tuple[Optional[int], Optional[int]]:
    """First real video stream's size; (None, None) for audio-only (embedded cover art does not count)."""
    try:
        res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v",
                              "-show_entries", "stream=width,height:stream_disposition=attached_pic",
                              "-of", "json", str(path)], capture_output=True, text=True, timeout=15)
        for s in json.loads(res.stdout or "{}").get("streams", []):
            if not s.get("disposition", {}).get("attached_pic") and s.get("width") and s.get("height"):
                return int(s["width"]), int(s["height"])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None, None


# --- registry: local_<id> -> validated path. Clients only ever send the id; the server owns the path. ------------
# ponytail: one JSON file, read-modify-write without a lock; a handful of analyses per session never race.
# NOT in TEMP_DIR: the background worker in main.py deletes TEMP_DIR files older than an hour (and Clear Temp wipes
# it), which silently orphaned every local result in History (player 422 -> empty, clip/full downloads 422).

LOCAL_ID_RE = re.compile(r"local_[0-9a-f]{16}")
UNKNOWN_LOCAL_MSG = "This local file is no longer registered (temp was cleared?). Analyze it again from its path."


def _registry_file() -> Path:
    from backend.config import ROOT_DIR
    return ROOT_DIR / "backend" / "local_sources.json"   # outside TEMP_DIR/EXPORTS_DIR/uploads: survives cleanup


def _registry() -> dict:
    try:
        return json.loads(_registry_file().read_text())
    except (OSError, ValueError):
        return {}


def register_local_source(path: Path) -> str:
    vid = local_video_id(path)
    reg = _registry()
    reg[vid] = str(path)
    _registry_file().parent.mkdir(parents=True, exist_ok=True)
    _registry_file().write_text(json.dumps(reg))
    return vid


def resolve_local_id(video_id: str, request: Request) -> Path:
    """Registered path for a local_ id: localhost-gated, re-validated on every use (file may have moved/changed)."""
    require_local_client(request)
    raw = _registry().get(video_id or "")
    if not raw:
        raise HTTPException(status_code=422, detail=UNKNOWN_LOCAL_MSG)
    return validate_source_path(raw)


def _is_app_media_ref(url: str) -> bool:
    """http(s) URL, /api/video/<name>, or a bare file name the engine looks up inside the app's own folders."""
    if url.startswith(("http://", "https://")):
        return True
    name = url[len("/api/video/"):] if url.startswith("/api/video/") else url
    return bool(name) and "/" not in name and "\\" not in name and ".." not in name and "\0" not in name


def resolve_media_ref(request: Request, video_id: Optional[str], video_url: Optional[str],
                      source_type: Optional[str]) -> tuple[Optional[str], bool]:
    """(what the engine may read, is_local). Branches on source_type only; never guesses a source from the id.

    local  -> the registered, re-validated absolute path (localhost only).
    other  -> video_url if it is an app media reference, else None: a raw client filesystem path never reaches
              ffmpeg or yt-dlp. A local_ id sent without source_type='local' is refused instead of becoming a
              YouTube lookup.
    """
    if source_type == "local":
        return str(resolve_local_id(video_id or "", request)), True
    if LOCAL_ID_RE.fullmatch(video_id or ""):
        raise HTTPException(status_code=422, detail="Local sources must be requested with source_type='local'.")
    return (video_url if video_url and _is_app_media_ref(video_url) else None), False


def refuse_local_id_for_download(target: str) -> None:
    """Engine backstop before any yt-dlp call: a local_ id is never a YouTube video."""
    if LOCAL_ID_RE.search(target or ""):
        raise RuntimeError("Local source reached the online downloader; request it with source_type='local'.")
