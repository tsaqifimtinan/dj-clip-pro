# DJ Clip Pro — Phase 0 plan

Read-only survey of the current analyze → render path, and what DJ mode must match.

## 1. Transport: `/api/analyze` is SSE, not JSON

`POST /api/analyze` (`backend/routers/analyze.py:334`) returns `StreamingResponse(media_type="text/event-stream")`.
HTTP status is always 200. Every message is `data: <json>\n\n` (`backend/utils/sse.py`). Three event kinds:

| Event | Shape | Frontend handling (`src/hooks/useVideoAnalysis.ts:416-480`) |
|---|---|---|
| progress | `{step: 1-4, step_progress: 0-100, overall_progress: 0-100, stage: str, detail: str, message: str, model?: str}` | drives the 4-step progress UI |
| error | `{error: str, status: int}` | `throw new Error(event.error)`; `status` is ignored |
| done | `{done: true, result: AnalyzeResponse}` | `setResult(result)` |

**Consequence for "map typed exceptions to HTTP 422/500":** a status cannot change once the stream has started. DJ mode will
emit `{"error": ..., "status": 422}` (`NoMomentsFound`, `AudioDecodeError`) or `500` (anything else) as an error event,
the same way the existing path does. No real HTTP 4xx/5xx is sent.

## 2. Request schema — `AnalyzeRequest` (`backend/schemas/analyze.py`)

| Field | Type | Default | Used in DJ mode? |
|---|---|---|---|
| url | str | required | yes: YouTube URL, upload saved name, `/api/video/<name>`, or Google Drive link |
| duration | str | `"30s"` | no (replaced by `dj.min_len/max_len`) |
| api_key | str? | None | only as the `"mock"` switch |
| api_provider | str? | `"gemini"` | no |
| openrouter_key | str? | None | no |
| openrouter_model | str? | None | no |
| model | str? | `"gemini-2.0-flash"` | no |
| custom_prompt | str? | None | no |
| range_start / range_end | float? | None | yes: restrict detection to this window (cheap) |
| subtitles / subtitles_filename | str? | None | no |
| target_clip_count | int \| str? | None | no (replaced by `dj.max_clips`) |
| proxy | str? | None | yes: passed to yt-dlp |
| cookies | str? | None | yes: passed to yt-dlp |
| transcript_language | str? | `"id"` | no |

**Phase 2 additions** (additive, so old clients keep working):
```python
mode: Literal["transcript", "dj"] = "transcript"
dj: Optional[DjOptions] = None   # min_len, max_len, max_clips, min_gap, snap_to_bar, pre_roll_bars, post_roll_bars
```
The API-key check at `analyze.py:345-351` runs first today, so DJ mode must branch **before** it.

## 3. Response schema — `AnalyzeResponse`

| Field | Type | DJ mode value |
|---|---|---|
| video_id | str | YouTube id, or upload file stem |
| title | str | from yt-dlp metadata / filename |
| channel | str? | uploader / `"Local Upload"` |
| duration | float | seconds |
| heatmap | `[{start_time, end_time, value}]` | **energy curve from the detector** (~100 points, 0-1). `HeatmapTimeline` gives us a sparkline for free. |
| summary | str | e.g. `"128 BPM set · 8 drops, 2 peaks found"` |
| clips | `ViralClip[]` | see below |
| transcript | `TranscriptLine[]?` | `[]` |
| model | str? | `"dj-audio-v1"` (shown in the UI as the engine name) |
| video_url | str? | same rule as now: `None` for YouTube, `/api/video/<name>` for uploads |
| source_type | str? | `"youtube"` / `"upload"` / `"gdrive"` |

`ViralClip`, all fields required unless noted:

| Field | Type | DJ mode value |
|---|---|---|
| title | str | `"Drop @ 12:34"` / `"Build-up @ 12:34"` / `"Peak @ 12:34"` |
| start_time | float | bar-snapped start (drop bar − pre_roll_bars) |
| end_time | float | bar-snapped end, length clamped to `[min_len, max_len]` |
| hook_time | float | the drop/peak timestamp itself (UI jumps here) |
| virality_score | **int** | detector score 0-100 |
| key_quotes | list[str] | `[]` (see open question 1) |
| transcript | str | `""` |
| title_suggestion | str | same as title |
| caption_suggestion | str | `""` |
| hashtag_suggestion | str | `"#djset #techno"`-style static tags, or `""` |

## 4. Call chain today

```
SourceInputTab ─▶ useVideoAnalysis.handleAnalyze
   ├─ upload: browser extracts audio (extractAudioFromVideoClient) ─▶ POST /api/upload-video (audio only, saved to UPLOADS_DIR)
   └─ POST /api/analyze {url, ...}  (SSE)
        analyze.py
        ├─ source resolve: gdrive → download_google_drive_video | upload → _find_video_file_on_disk | youtube → extract_video_id
        ├─ step 1: metadata  (fetch_video_metadata [yt-dlp, includes "most replayed" heatmap] | get_video_file_metadata)
        ├─ step 2: heatmap   (YouTube heatmap | compute_audio_energy_heatmap for uploads)
        ├─ step 3: transcript (YT captions / Supadata / Whisper)        ← DJ mode skips
        ├─ step 4: Gemini/OpenRouter clip picking + heuristics           ← DJ mode replaces with analyze_set()
        └─ done event: AnalyzeResponse
   ◀─ setResult → RecommendedClipsTab (list, heatmap, score, hook) → select clips
ClipStudio ─▶ useBatchRender ─▶ POST /api/render-batch {video_url, video_id, clips[], settings, transcript}
        render_service.render_single_batch_clip
        ├─ download_clip_segment(start_time, end_time)   ← only start/end/title fields are read from each clip
        ├─ transcribe_clip_words + generate_ass_file      ← skipped when subtitles_enabled=false or caption_style="none"
        └─ render_clip_to_mp4(enable_face_tracking, aspect_ratio, background_style, ...)
```

DJ mode needs no render-service changes for captions or face tracking. The frontend sends `subtitles_enabled=false`,
`caption_style="none"`, `enable_face_tracking=false`, `aspect_ratio="9:16"` and `background_style="blurred"`. These
fields already exist on `RenderSettingsModel`. Phase 3's `afade` and `loudnorm` do need a small audio-filter change in
`video_engine.py`, which the rules allow.

## 5. DJ-mode reuse map

| Need | Existing code |
|---|---|
| YouTube audio download + cache | `youtube_service.download_youtube_audio_file(video_id, ...)`, which already caches `TEMP_DIR/yt_audio_<id>.*` (audio only, a much better fit than `download_service`'s 1080p video jobs) |
| Metadata + most-replayed heatmap | `youtube_service.fetch_video_metadata` |
| Heatmap blending | `utils/heatmap.get_average_heatmap_value(start, end, heatmap)` |
| Upload / GDrive resolution | the source-resolution block in `analyze.py:354-425`; I'll extract it into a helper used by both modes |
| Local file upload (Phase 5) | **already exists**: `POST /api/upload-video` (`routers/media.py:82`) with an extension allow-list incl. wav/mp3/flac, a size cap (`MAX_VIDEO_UPLOAD_BYTES`), and `UPLOADS_DIR` storage. Phase 5 shrinks to: verify DJ mode works with it, plus temp cleanup. |
| SSE helper | `utils/sse._sse` |

## 6. Frontend fields actually read

- `ViralClip`: `title`, `title_suggestion`, `start_time`, `end_time`, `hook_time`, `virality_score`, `key_quotes`,
  `transcript`, `caption_suggestion`, `hashtag_suggestion` (`RecommendedClipsTab`, `useClipActions`, `useClipFilters`,
  `useBatchRender`, `ClipStudioSection`).
- `AnalyzeResponse`: `video_id`, `title`, `duration`, `heatmap`, `summary`, `clips`, `transcript`, `model`, `video_url`,
  `source_type`. `channel` is never read.
- `virality_score` is used for sorting/filtering in `useClipFilters`, so it must stay an int 0-100.
- The results cache is localStorage keyed by `cheat_clip_cache_<id>_<duration>_model_...`. DJ mode needs `_dj` in the key,
  or a cached transcript result would be served for a DJ request.

## 7. Environment

- System Python is 3.13, with 3.14 under Homebrew. No 3.10–3.12 is installed. `uv` is available:
  `uv venv --python 3.12 venv` downloads a managed 3.12. I'll use that in Phase 1.
- `ffmpeg` is on PATH (Homebrew).
- Both `requirements.txt` and `backend/requirements.txt` exist, are near-identical, and pin torch/whisper/opencv
  (Phase 6 cleanup touches both).
- Tests live in top-level `tests/`, not `backend/tests/`. I'll put the new test at `backend/tests/` as asked unless you prefer `tests/`.

## Decisions (approved 2026-11-28)

1. `ViralClip` gains optional `bpm: float | None = None` and `kind: Literal["drop","build","peak"] | None = None`
   (mirrored in `src/types.ts`). The transcript path leaves them unset. `key_quotes` is not used for this.
2. DJ mock: `mode="dj"` + `api_key="mock"` returns 3 fixed moments (bpm/kind set) and does no download or audio work.
3. Tests go wherever pytest discovers them, in a single test root (see Phase 1 commit).
4. SSE errors: `AudioDecodeError` and `NoMomentsFound` emit status 422; unexpected errors emit 500.
5. DJ mode downloads via `download_youtube_audio_file` and reuses the `yt_audio_<id>.*` cache, never `download_service`.
6. The detector's energy curve goes in `heatmap`.
7. Cache keys: frontend `..._dj_<hash(min_len,max_len,max_clips,snap_to_bar)>`. Server-side, the detector's
   features are cached per video id only (stamped with `DETECTOR_VERSION`), and moments are re-picked from them on
   every request, so option changes need no recompute.
8. venv: `uv venv --python 3.12 venv`.

## Open items

- **Merged render joins are hard cuts.** `render_merged_batch_clips` concatenates segments with the `concat` filter, then
  applies fades/loudness once to the final audio. Option: an `acrossfade` of ~0.3 s at each join, behind a render
  setting that is off by default. See the TODO in `backend/services/render_service.py`.
- ~~Browser render path has no fades or loudness gain.~~ Done in Phase 4b (below).

- **YouTube/Drive results carry no source dimensions** (open, not scheduled). DJ layout orientation is known only for
  local uploads, so a vertical Drive set is treated as horizontal (fitted over blur instead of centre-cropped). Cheap
  fix later: have the server return optional `source_width`/`source_height` in `AnalyzeResponse`.

## Phase 4b: browser audio polish

- DJ uploads are decoded in the browser to **22.05 kHz mono** (the analysis rate, ~159 MB/h, 2 h = ~318 MB, under the
  4 GB upload cap). Transcript mode keeps 16 kHz.
- `ViralClip.gain_db`: measured at analysis time per clip from the native-rate audio (YouTube `yt_audio_<id>.*`, Drive
  download) with the render's own loudnorm first pass + `_two_pass_gain` (`video_engine.measure_clip_gain`). Uploads
  get `null` (the uploaded copy is the 22 kHz analysis file).
- Browser renders: `gain = clip.gain_db ?? POST /api/dj/measure-gain(clip audio)`, then 0.3 s linear fades
  (`src/utils/djAudioPolish.ts`). WebCodecs applies them to the clip PCM; WASM decodes the clip audio once and adds
  the server's exact `-af` chain. A failed measurement renders with fades only and shows "no loudness polish".
- The clip audio is sent **stereo**, not mono: R128 sums channel power, so a mono downmix read 3.1-3.8 dB quieter and
  up to 0.44 dB low on true peak on real tracks, which would over-boost.
- `/api/dj/measure-gain`: multipart 16-bit PCM WAV only (ffmpeg demuxer pinned to wav), 30 MB, <= 120 s, temp file
  removed in `finally`.

Real-browser parity (2026-11-28). Synthetic set uploaded as a 1280x720 mp4: browser extract at 22.05 kHz
(3.97 MB), `/api/upload-video`, DJ analysis, then one clip ("Drop @ 00:44", 37.5-58.1 s, `gain_db` null, so both
browser renders called measure-gain) rendered 9:16 blurred. Measured with `ebur128=peak=true`:

| Renderer | How it ran | Audio | LUFS | dBTP |
|---|---|---|---|---|
| Server | `/api/render-batch`, source served from `/api/video/` | AAC 192k, 44.1 kHz | -14.1 | -2.5 |
| WebCodecs | headless Google Chrome | AAC 192k (Chrome encoder) | -14.0 | -2.2 |
| WASM | Playwright Chromium, ffmpeg.wasm | AAC 192k (DJ; was 128k: -14.4 / -2.7) | -14.2 | -2.2 |

Fade ramps: server and WASM agree within 0.6 dB at 5/75/150/225/400 ms from both ends. The WebCodecs ramp has the
same shape, starting 48 ms later (see below).

Known issues:
- WebCodecs output starts with 48.0 ms of silence: AAC encoder priming (2112 samples at 44.1 kHz) with no edit list
  from mp4-muxer, so its audio lags the video by ~48 ms. Pre-existing; affects every WebCodecs render.
- WebCodecs' fade-out ends at the clip's last sample. Server and WASM trim 50 ms first (the `-shortest` margin).
- Transcript mode only: 9:16 + black is a crop on server/WebCodecs but a black letterbox on WASM. DJ mode avoids
  it by sending 'crop' (4c-1).

## Phase 4c-1: DJ render layout

DJ renders choose the layout by source orientation instead of the studio prefs (`djRenderLayout`):
horizontal/unknown -> `16:9` + `blurred` (whole frame fitted on the 1080x1920 canvas over a blurred cover of itself);
vertical/square -> `9:16` + `crop`, centred (`cropXPercent` 50 plus a centre `faceBox`, so WebCodecs skips face
detection). The WebCodecs blurred background is now cover-fit before blurring, like WASM and the server.

## Phase 4c-2: audio-only sets

- The upload picker accepts `audio/*` plus .mp3/.wav/.flac/.m4a. The browser extracts 22.05 kHz mono for analysis
  exactly as for video.
- Audio-only uploads render over a static 1080x1920 background (`src/utils/djBackground.ts`): an optional cover image
  (object-fit cover, 50% black overlay) or a gradient from an FNV-1a hash of the set title, and the clip title (Outfit
  800, max 3 lines, word wrap, ellipsis) centred between the top 10% and the bottom 20%. The font is awaited first.
  The canvas is rendered once per clip. WebCodecs draws it every frame; WASM encodes it to bg.png and runs
  `-loop 1 -framerate 30 -i bg.png ... -t <clip>`.
- WASM now draws the title on video renders too: the same `drawTitleOnCanvas` as WebCodecs on a transparent
  title.png, overlaid (`enable` for 5 s / 10 s titles).
- Verified in real browsers through the UI (`scripts/e2e/dj_upload_render.mjs`), mp3 and wav on both renderers:
  -14.1 to -14.4 LUFS, -2.1 to -2.3 dBTP. WASM still-image output lasts exactly the clip length
  (`scripts/e2e/wasm_static_duration.mjs`: 12.5 s -> 375 frames, 45.3 s -> 1359 frames).
