"""Batch "Download All": bounded slicing via the per-clip job, one failure never aborts, streamed STORED zip, cleanup."""
import io
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import backend.services.download_service as ds
from backend.routers.downloads import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)

CLIPS = [
    {"start_time": 0, "end_time": 10, "title": "Drop!"},
    {"start_time": 10, "end_time": 20, "title": "Drop!"},           # duplicate title
    {"start_time": 20, "end_time": 30, "title": "../../etc/passwd"},  # path traversal attempt
    {"start_time": 30, "end_time": 40, "title": "BROKEN"},           # the fake slicer fails this one
    {"start_time": 40, "end_time": 50, "title": "Café 東京 ñ"},
]
BODY = {"video_id": "vid123", "video_url": "https://www.youtube.com/watch?v=vid123xxxxx", "clips": CLIPS}


@pytest.fixture()
def fake_slicer(tmp_path, monkeypatch):
    calls = []   # (title, aspect_ratio) per slice actually run

    async def fake(job_id, v_url, video_id, start, end, title, *args):
        calls.append((title, args[-1]))
        if title == "BROKEN":
            ds.raw_clip_download_jobs[job_id].update(status="failed", error="ffmpeg exploded")
            return
        out = tmp_path / f"{job_id}.mp4"
        out.write_bytes(f"video {start}-{end}".encode() * 1000)
        ds.raw_clip_download_jobs[job_id].update(status="ready", output_path=str(out))

    monkeypatch.setattr(ds, "run_raw_clip_download_job", fake)
    ds.batch_download_jobs.clear()
    ds.raw_clip_download_jobs.clear()
    return calls


def _run_batch(body=BODY) -> dict:
    job = client.post("/api/clips/batch-download", json=body).json()
    # TestClient runs the background task before returning, so the batch is already finished
    return client.get(f"/api/clips/batch-download/status/{job['job_id']}").json()


def test_batch_zip_contents_errors_and_cleanup(fake_slicer):
    status = _run_batch()
    assert status["state"] == "ready"
    assert (status["done"], status["total"], status["succeeded"], status["failed"]) == (5, 5, 4, 1)
    assert status["archive_name"].startswith("djclippro_clips_") and status["archive_name"].endswith("_16x9.zip")
    assert status["aspect_ratio"] == "16:9" and {r for _, r in fake_slicer} == {"16:9"}

    created = list(ds.batch_download_jobs[status["job_id"]]["created_files"])
    res = client.get(f"/api/clips/batch-download/download/{status['job_id']}")
    assert res.status_code == 200
    assert status["archive_name"] in res.headers["content-disposition"]

    zf = zipfile.ZipFile(io.BytesIO(res.content))
    assert zf.testzip() is None
    names = zf.namelist()
    assert names == ["001_Drop.mp4", "002_Drop.mp4", "003_etc_passwd.mp4", "005_Café 東京 ñ.mp4", "errors.txt"]
    assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist())
    assert zf.read("001_Drop.mp4") == b"video 0.0-10.0" * 1000
    errors = zf.read("errors.txt").decode()
    assert "1 of 5" in errors and "004_BROKEN.mp4" in errors and "ffmpeg exploded" in errors

    # downloaded: slices deleted, job forgotten
    assert not any(Path(f).exists() for f in created)
    assert client.get(f"/api/clips/batch-download/status/{status['job_id']}").status_code == 404


def test_cached_slices_are_not_resliced(fake_slicer):
    first = _run_batch()
    assert len(fake_slicer) == 5
    second = _run_batch()   # first batch's slices are still on disk (not downloaded yet)
    assert len(fake_slicer) == 6   # only the broken clip is retried
    assert second["succeeded"] == 4
    assert ds.batch_download_jobs[second["job_id"]]["created_files"] == []
    assert first["state"] == second["state"] == "ready"


def test_all_failed_reports_failed_and_has_no_download(fake_slicer):
    status = _run_batch({**BODY, "clips": [CLIPS[3]]})
    assert status["state"] == "failed" and "ffmpeg exploded" in status["error"]
    assert client.get(f"/api/clips/batch-download/download/{status['job_id']}").status_code == 409


def test_cancel_and_ttl_sweep(fake_slicer):
    status = _run_batch()
    assert not ds.cancel_batch_download_job(status["job_id"])   # finished jobs aren't cancellable
    files = list(ds.batch_download_jobs[status["job_id"]]["created_files"])
    ds.sweep_batch_download_jobs(now=ds.time.time() + ds.BATCH_DOWNLOAD_TTL_SECONDS + 1)
    assert status["job_id"] not in ds.batch_download_jobs
    assert not any(Path(f).exists() for f in files)


def test_zip_stream_chunks_large_input(tmp_path):
    big = tmp_path / "a.mp4"
    big.write_bytes(bytes(range(256)) * 4096)   # 1 MiB
    chunks = list(ds.iter_zip_stream([("a.mp4", big)], chunk_size=64 * 1024))
    assert len(chunks) > 10   # streamed, not one blob
    zf = zipfile.ZipFile(io.BytesIO(b"".join(chunks)))
    assert zf.read("a.mp4") == big.read_bytes()


def test_vertical_batch_is_sliced_and_cached_per_ratio(fake_slicer):
    landscape = _run_batch()
    vertical = _run_batch({**BODY, "aspect_ratio": "9:16"})
    assert len(fake_slicer) == 10   # a 16:9 slice is never reused for 9:16
    assert [r for _, r in fake_slicer[5:]] == ["9:16"] * 5
    assert vertical["archive_name"].endswith("_9x16.zip") and vertical["succeeded"] == 4
    again = _run_batch({**BODY, "aspect_ratio": "9:16"})
    assert len(fake_slicer) == 11 and again["succeeded"] == 4   # same ratio: only the broken clip retried
    assert landscape["state"] == "ready"


def test_unknown_ratio_is_rejected(fake_slicer):
    assert client.post("/api/clips/batch-download", json={**BODY, "aspect_ratio": "4:3"}).status_code == 422
    assert fake_slicer == []
