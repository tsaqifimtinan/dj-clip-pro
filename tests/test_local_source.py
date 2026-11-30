"""Localhost-only "Use file path" DJ source: path validation, the 403 gate, analysis in place, server background."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import backend.utils.local_source as ls
from backend.routers.analyze import router as analyze_router
from backend.routers.render import router as render_router
from backend.utils.local_source import NOT_LOCAL_MSG, PERMISSION_MSG, validate_source_path

WEIRD = "DJ Set (Live) [B2B] — Café 東京 ñ.wav"   # spaces, parentheses, brackets, non-ASCII
REAL_REGISTRY_FILE = ls._registry_file


@pytest.fixture(autouse=True)
def _test_registry(tmp_path_factory, monkeypatch):
    """Tests register their temp files in a throwaway registry, never the user's backend/local_sources.json."""
    reg = tmp_path_factory.getbasetemp() / "local_sources.json"
    monkeypatch.setattr(ls, "_registry_file", lambda: reg)

app = FastAPI()
app.include_router(analyze_router)
app.include_router(render_router)


def local_client() -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:27889", client=("127.0.0.1", 50000))


def _422(raw: str) -> str:
    with pytest.raises(HTTPException) as e:
        validate_source_path(raw)
    assert e.value.status_code == 422
    return e.value.detail


@pytest.fixture
def media(tmp_path: Path) -> Path:
    f = tmp_path / "music" / "set.mp3"
    f.parent.mkdir()
    f.write_bytes(b"ID3" + b"\0" * 100)
    return f


# --- validation -----------------------------------------------------------------------------------------------

def test_valid_file_resolves(media: Path):
    assert validate_source_path(str(media)) == Path(os.path.realpath(media))


def test_spaces_parens_non_ascii(tmp_path: Path):
    f = tmp_path / "Sets (2026)" / WEIRD.replace(".wav", ".flac")
    f.parent.mkdir()
    f.write_bytes(b"fLaC" + b"\0" * 10)
    assert validate_source_path(f"  {f}  ") == Path(os.path.realpath(f))   # surrounding whitespace trimmed


def test_expanduser(media: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(media.parent.parent))
    assert validate_source_path("~/music/set.mp3") == Path(os.path.realpath(media))


def test_relative_path_rejected(media: Path, monkeypatch):
    monkeypatch.chdir(media.parent)
    assert "absolute" in _422("set.mp3")


def test_traversal_resolves_to_real_target(tmp_path: Path, media: Path):
    secret = tmp_path / "secret.txt"
    secret.write_text("x")
    assert "Unsupported" in _422(str(media.parent / ".." / "secret.txt"))
    assert "Unsupported" in _422(str(media.parent) + "/../../../../../../../etc/passwd")
    # '..' that lands on an allowed file is fine, and the resolved path is what the server uses
    assert validate_source_path(str(media.parent / ".." / "music" / "set.mp3")) == Path(os.path.realpath(media))


def test_symlink_out_to_non_media_rejected(tmp_path: Path):
    link = tmp_path / "innocent.mp3"
    link.symlink_to("/etc/passwd")
    assert "Unsupported" in _422(str(link))


def test_symlink_to_directory_rejected(tmp_path: Path):
    d = tmp_path / "folder.mp4"
    d.mkdir()
    (tmp_path / "link.mp4").symlink_to(d)
    assert "regular file" in _422(str(tmp_path / "link.mp4"))


def test_directory_rejected(tmp_path: Path):
    d = tmp_path / "album.flac"
    d.mkdir()
    assert "regular file" in _422(str(d))


@pytest.mark.parametrize("name", ["notes.txt", "clip.avi", "x.mp3.exe", "noext", ".bashrc"])
def test_wrong_extension(tmp_path: Path, name: str):
    f = tmp_path / name
    f.write_bytes(b"data")
    assert "Unsupported" in _422(str(f))


def test_missing_and_zero_byte_and_icloud_placeholder(tmp_path: Path):
    assert _422(str(tmp_path / "gone.mp3")) == NOT_LOCAL_MSG
    empty = tmp_path / "empty.m4a"
    empty.touch()
    assert _422(str(empty)) == NOT_LOCAL_MSG
    ph = tmp_path / ".Track.mp3.icloud"
    ph.write_bytes(b"bplist00")
    assert _422(str(ph)) == NOT_LOCAL_MSG


def test_permission_error_points_to_privacy_settings(media: Path):
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes")
    media.chmod(0)
    try:
        assert _422(str(media)) == PERMISSION_MSG
        assert "Privacy & Security > Files and Folders" in PERMISSION_MSG
    finally:
        media.chmod(0o644)


def test_nul_byte_is_422_not_500():
    assert "Cannot read" in _422("/tmp/a\0b.mp3")


# --- 403 gate ---------------------------------------------------------------------------------------------------

def _analyze(client: TestClient, path: str, **headers):
    return client.post("/api/analyze", json={"url": "", "mode": "dj", "source_path": path}, headers=headers)


def test_non_local_client_gets_403(media: Path):
    remote = TestClient(app, base_url="http://127.0.0.1:27889", client=("203.0.113.7", 50000))
    assert _analyze(remote, str(media)).status_code == 403
    r = remote.post("/api/render-batch", json={"video_url": "", "video_id": "local_" + "0" * 16, "clips": [{"start_time": 0}],
                                               "settings": {}, "source_type": "local"})
    assert r.status_code == 403


def test_deployed_instance_gets_403_even_from_loopback(media: Path, monkeypatch):
    monkeypatch.setattr(ls, "is_server_environment", lambda: True)
    assert _analyze(local_client(), str(media)).status_code == 403


def test_403_beats_422_for_remote_bad_paths(monkeypatch):
    remote = TestClient(app, base_url="http://127.0.0.1:27889", client=("10.0.0.2", 1))
    assert _analyze(remote, "/etc/passwd").status_code == 403   # no path oracle for remote callers


def test_cross_site_origin_and_rebinding_host_get_403(media: Path):
    c = local_client()
    assert _analyze(c, str(media), origin="https://evil.example").status_code == 403
    rebinding = TestClient(app, base_url="http://evil.example:27889", client=("127.0.0.1", 50000))
    assert _analyze(rebinding, str(media)).status_code == 403


def test_local_client_gets_422_for_bad_path_not_500(tmp_path: Path):
    r = _analyze(local_client(), str(tmp_path / "missing.mp3"), origin="http://localhost:27888")
    assert r.status_code == 422 and r.json()["detail"] == NOT_LOCAL_MSG


def test_source_path_requires_dj_mode(media: Path):
    r = local_client().post("/api/analyze", json={"url": "", "mode": "transcript", "source_path": str(media)})
    assert r.status_code == 422


# --- analysis in place + server render pieces ---------------------------------------------------------------------

@pytest.fixture(scope="module")
def weird_set(tmp_path_factory) -> Path:
    from test_dj_audio_service import SR, _synth_track
    d = tmp_path_factory.mktemp("local src (é)")
    f = d / WEIRD
    y = _synth_track(np.random.default_rng(0))
    sf.write(f, np.stack([y, y], axis=1), SR)
    return f


def test_analysis_reads_file_in_place(weird_set: Path):
    from backend.routers.dj_analyze import _features_path
    from backend.utils.local_source import local_video_id

    vid = local_video_id(weird_set)
    try:
        body = _analyze(local_client(), str(weird_set), origin="http://127.0.0.1:27888").text
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        assert not any("error" in e for e in events), events
        res = next(e["result"] for e in events if e.get("done"))
        assert res["video_id"] == vid and res["source_type"] == "local" and res["title"] == weird_set.stem
        assert "source_path" not in res and str(weird_set) not in json.dumps(res)   # clients only get the id
        assert res["source_width"] is None and res["video_url"] == f"/api/local-media/{vid}"
        assert res["clips"] and all(c["gain_db"] is not None for c in res["clips"])  # measured at native rate
    finally:
        _features_path(vid).unlink(missing_ok=True)


def test_slice_and_background_for_audio_only(weird_set: Path, tmp_path: Path):
    from PIL import Image
    from backend.config import UPLOADS_DIR, download_clip_segment
    from backend.services.render_service import apply_dj_background

    raw = download_clip_segment(str(weird_set), 40.0, 52.5, "pytest_local_clip_raw.mp4")
    bg = UPLOADS_DIR / "wm_pytest_bg.png"
    Image.new("RGB", (1080, 1920), (40, 10, 90)).save(bg)
    out = None
    try:
        with pytest.raises(RuntimeError):   # backgrounds only from the uploads dir
            apply_dj_background(raw, {"background_image": "/etc/hosts"}, 12.5)
        assert apply_dj_background(raw, {}, 12.5) == raw
        out = apply_dj_background(raw, {"background_image": str(bg)}, 12.5)
        assert not os.path.exists(raw)
        probe = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
             "-of", "json", out], capture_output=True, text=True).stdout)
        v = next(s for s in probe["streams"] if s["codec_type"] == "video")
        assert (v["width"], v["height"]) == (1080, 1920)
        assert any(s["codec_type"] == "audio" for s in probe["streams"])
        assert abs(float(probe["format"]["duration"]) - 12.5) < 0.1
    finally:
        bg.unlink(missing_ok=True)
        for p in (raw, out):
            if p:
                Path(p).unlink(missing_ok=True)


# --- regression: a local_ source never reaches yt-dlp; every consumer branches on source_type --------------------

@pytest.fixture
def ytdlp_calls(monkeypatch):
    """Spy on every way the backend can start yt-dlp: the base-command builder, any subprocess whose argv mentions
    yt-dlp, and the yt_dlp Python API. The test fails if any of them is used."""
    import yt_dlp
    import backend.video_engine as ve
    calls = []

    def boom(*a, **k):
        calls.append(("get_yt_dlp_base_cmd", a))
        raise AssertionError("yt-dlp must not be used for a local source")
    for mod in [m for n, m in list(sys.modules.items())
                if n.startswith("backend") and getattr(m, "get_yt_dlp_base_cmd", None) is ve.get_yt_dlp_base_cmd]:
        monkeypatch.setattr(mod, "get_yt_dlp_base_cmd", boom)
    for name in ("Popen", "run"):
        real = getattr(subprocess, name)

        def spy(cmd, *a, _real=real, **k):
            if any("yt-dlp" in str(x) or "yt_dlp" in str(x) for x in (cmd if isinstance(cmd, (list, tuple)) else [cmd])):
                calls.append(("subprocess", cmd))
            return _real(cmd, *a, **k)
        monkeypatch.setattr(subprocess, name, spy)
    monkeypatch.setattr(yt_dlp, "YoutubeDL", lambda *a, **k: calls.append(("YoutubeDL", a)) or boom())
    return calls


@pytest.fixture(scope="module")
def weird_video(weird_set: Path) -> Path:
    f = weird_set.parent / "Live set (B2B) with spaces ñ.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-i", str(weird_set),
                    "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(f)], check=True)
    return f


def _analyzed(path: Path) -> dict:
    body = _analyze(local_client(), str(path), origin="http://localhost:27888").text
    events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
    return next(e["result"] for e in events if e.get("done"))


def _full_app() -> FastAPI:
    from backend.routers.downloads import router as downloads_router
    from backend.routers.media import router as media_router
    a = FastAPI()
    for r in (analyze_router, render_router, downloads_router, media_router):
        a.include_router(r)
    return a


@pytest.mark.parametrize("kind", ["video", "audio"])
def test_local_source_never_calls_ytdlp(kind, weird_set, weird_video, ytdlp_calls):
    from backend.routers.dj_analyze import _features_path
    from backend.services.download_service import raw_clip_download_jobs
    from backend.services.render_service import RENDER_BATCHES

    src = weird_video if kind == "video" else weird_set
    res = _analyzed(src)
    vid, clip = res["video_id"], res["clips"][0]
    assert res["source_type"] == "local"
    c = TestClient(_full_app(), base_url="http://127.0.0.1:27889", client=("127.0.0.1", 50000))
    made = []
    try:
        # (a) in-app playback: localhost-only, Range-capable, nothing but the registered file
        r = c.get(res["video_url"], headers={"Range": "bytes=0-99"})
        assert r.status_code == 206 and len(r.content) == 100 and r.content == src.read_bytes()[:100]
        # face/frame preview: local -> registered file, never a YouTube lookup
        assert c.get("/api/detect-face", params={"video_id": vid, "timestamp": 40, "source_type": "local"}).status_code == 200
        c.get("/api/clip-frame", params={"video_id": vid, "timestamp": 40, "source_type": "local"})
        # (d) "Download Full Video": the original file as an attachment, straight from disk
        r = c.get(res["video_url"] + "?download=1", headers={"Range": "bytes=0-9"})
        assert r.status_code == 206 and r.content == src.read_bytes()[:10]
        assert "attachment" in r.headers["content-disposition"] and src.name.split(" ")[0] in r.headers["content-disposition"]
        # (b) clip download: sliced in place
        r = c.post("/api/download-raw-clip", json={"video_id": vid, "video_url": "", "source_type": "local",
                                                    "start_time": clip["start_time"], "end_time": clip["end_time"], "title": "t"})
        job = raw_clip_download_jobs[r.json()["job_id"]]
        assert job["status"] == "ready" and job.get("download_url"), job
        from backend.config import EXPORTS_DIR
        clip_file = EXPORTS_DIR / job["download_url"].split("?")[0].rsplit("/", 1)[-1]
        made.append(str(clip_file))
        streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                                  str(clip_file)], capture_output=True, text=True).stdout.split()
        assert "audio" in streams and (("video" in streams) == (kind == "video") or kind == "audio")
        # (b) render: server path from the registry (audio-only gets the 4c-2 background PNG)
        clip_req = dict(clip)
        bg = None
        if kind == "audio":
            from PIL import Image
            from backend.config import UPLOADS_DIR
            bg = UPLOADS_DIR / "wm_pytest_routing_bg.png"
            Image.new("RGB", (1080, 1920), (9, 9, 60)).save(bg)
            clip_req["background_image"] = str(bg)
        r = c.post("/api/render-batch", json={"video_id": vid, "video_url": "", "source_type": "local", "clips": [clip_req],
                                              "settings": {"aspect_ratio": "9:16", "background_style": "crop", "title_position": "none",
                                                           "subtitles_enabled": False, "caption_style": "none",
                                                           "enable_face_tracking": False, "loudnorm": True, "audio_fade_sec": 0.3}})
        assert r.status_code == 200, r.text
        batch = RENDER_BATCHES[r.json()["batch_id"]]
        assert batch["overall_status"] == "completed", batch
        out = batch["clips"][0]["output_path"]
        made.append(out)
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                "-of", "csv=p=0", out], capture_output=True, text=True).stdout.strip()
        assert probe == "1080,1920"
        if bg:
            bg.unlink()
    finally:
        _features_path(vid).unlink(missing_ok=True)
        for f in made:
            Path(f).unlink(missing_ok=True)
    assert ytdlp_calls == []


def test_local_id_without_source_type_is_refused_not_downloaded(weird_set, ytdlp_calls):
    """The exact request the old frontend sent: a local_ id dressed up as a YouTube URL."""
    vid = _analyzed(weird_set)["video_id"]
    c = TestClient(_full_app(), base_url="http://127.0.0.1:27889", client=("127.0.0.1", 50000))
    bad = {"video_id": vid, "video_url": f"https://www.youtube.com/watch?v={vid}", "start_time": 1, "end_time": 5, "title": "t"}
    assert c.post("/api/download-raw-clip", json=bad).status_code == 422
    assert c.post("/api/download-raw-video", json=bad).status_code == 422
    assert c.post("/api/prepare-source", json=bad).status_code == 422
    assert c.get("/api/detect-face", params={"video_id": vid}).status_code == 422
    assert c.post("/api/render-batch", json={**bad, "clips": [{}], "settings": {}}).status_code == 422
    assert ytdlp_calls == []


def test_engine_backstop_refuses_local_ids(ytdlp_calls, tmp_path):
    from backend.video_engine import download_clip_segment, download_full_raw_video, extract_clip_frame
    vid = "local_" + "ab" * 8
    with pytest.raises(RuntimeError, match="source_type='local'"):
        download_clip_segment(f"https://www.youtube.com/watch?v={vid}", 0, 5, "x.mp4")
    with pytest.raises(RuntimeError, match="source_type='local'"):
        download_full_raw_video(f"https://www.youtube.com/watch?v={vid}", tmp_path / "o.mp4")
    assert extract_clip_frame("", vid, 3.0) is None
    assert ytdlp_calls == []


def test_raw_client_paths_never_reach_the_engine(media: Path, monkeypatch):
    import backend.routers.media as m
    seen = []
    monkeypatch.setattr(m, "extract_clip_frame", lambda url, *a, **k: seen.append(url))
    c = TestClient(_full_app(), base_url="http://127.0.0.1:27889", client=("127.0.0.1", 50000))
    for path in (str(media), "../../etc/passwd", "/api/video/../../secret.mp4"):
        c.get("/api/clip-frame", params={"video_id": "abc", "video_url": path})
        c.get("/api/detect-face", params={"video_id": "abc", "video_url": path})
    assert seen and all(not os.path.isabs(u) or u.startswith("http") for u in seen), seen
    assert all(".." not in u for u in seen)
    r = c.post("/api/render-batch", json={"video_url": "", "video_id": "x", "clips": [{}], "settings": {}, "source_path": str(media)})
    assert r.status_code == 422   # clients can no longer hand render a path


def test_local_media_route_is_gated(weird_set):
    vid = _analyzed(weird_set)["video_id"]
    remote = TestClient(_full_app(), base_url="http://127.0.0.1:27889", client=("198.51.100.4", 1))
    assert remote.get(f"/api/local-media/{vid}").status_code == 403
    embed = TestClient(_full_app(), base_url="http://127.0.0.1:27889", client=("127.0.0.1", 1))
    assert embed.get(f"/api/local-media/{vid}", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert embed.get("/api/local-media/local_" + "0" * 16).status_code == 422


# --- root cause of the "empty player" report: the registry was deleted by the TEMP_DIR cleanup worker ----------------

def test_registry_lives_outside_every_cleanup_target():
    from backend.config import EXPORTS_DIR, TEMP_DIR, UPLOADS_DIR
    from backend.services import system_service
    reg = REAL_REGISTRY_FILE().resolve()
    targets = [TEMP_DIR, Path(system_service._base_dir) / "temp", UPLOADS_DIR, EXPORTS_DIR]   # auto-cleanup + Clear Temp
    assert not any(reg.is_relative_to(t.resolve()) for t in targets), reg
    assert reg.parent == Path(system_service._base_dir).resolve()


def test_registry_survives_the_hourly_cleanup_worker(media: Path, tmp_path: Path, monkeypatch):
    """Mirror of the real layout (backend/{temp_clips,temp,exports,local_sources.json}), aged 2 h, then the worker runs."""
    import time
    import backend.config as cfg
    from backend.services import system_service
    backend_dir = tmp_path / "backend"
    temp, exports = backend_dir / "temp_clips", backend_dir / "exports"
    for d in (temp / "uploads", exports, backend_dir / "temp"):
        d.mkdir(parents=True)
    monkeypatch.setattr(cfg, "TEMP_DIR", temp)
    monkeypatch.setattr(cfg, "EXPORTS_DIR", exports)
    monkeypatch.setattr(cfg, "UPLOADS_DIR", temp / "uploads")
    monkeypatch.setattr(system_service, "_base_dir", str(backend_dir))
    monkeypatch.setattr(ls, "_registry_file", lambda: backend_dir / "local_sources.json")   # same place as the real one

    vid = ls.register_local_source(validate_source_path(str(media)))
    stale = temp / "dj_features_old.npz"
    stale.write_bytes(b"x")
    two_hours_ago = time.time() - 7200
    for f in (stale, backend_dir / "local_sources.json"):
        os.utime(f, (two_hours_ago, two_hours_ago))

    system_service.auto_cleanup_expired_files(max_age_seconds=3600)

    assert not stale.exists()                                   # the worker did run
    from starlette.requests import Request
    scope = {"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"host", b"127.0.0.1:27889")], "method": "GET", "path": "/"}
    assert ls.resolve_local_id(vid, Request(scope)) == Path(os.path.realpath(media))


def test_api_video_never_fuzzy_matches_a_local_id(weird_set):
    from backend.config import EXPORTS_DIR
    vid = _analyzed(weird_set)["video_id"]
    decoy = EXPORTS_DIR / f"{vid}_clip_1_2_3_raw.mp4"      # what an earlier clip download leaves behind
    decoy.write_bytes(b"\0" * 20000)
    try:
        c = TestClient(_full_app(), base_url="http://127.0.0.1:27889", client=("127.0.0.1", 50000))
        assert c.get(f"/api/video/{vid}").status_code == 404           # the bare id: no fuzzy match
        assert c.get(f"/api/video/{decoy.name}").status_code == 200    # the clip export itself is still served
    finally:
        decoy.unlink()
