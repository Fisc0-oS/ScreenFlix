# ScreenFlix — Self-Hosted Screen Recording & Streaming Service

Build a complete, working project in this repository. Work through the milestones
in order, committing after each one. Read this entire file before writing any code.

## 0. Design reference (MANDATORY first step)

The folder `design-reference/` contains the approved UI design exported from
Google Stitch:

- `DESIGN.md` — the full design system: color tokens, typography (Space Grotesk
  headings / Inter body), spacing, radii, glassmorphism rules, glow effects,
  component specs. **This is the single source of truth for all styling.**
- `screen7.html/.png` — desktop Library (home) page
- `screen8.html/.png` — mobile Library with bottom tab bar
- `screen1.png`, `code2.html/.png` — desktop Player page (left sidebar variant)
- `code3.html/.png` — mobile Player with quality bottom sheet (`code4.png` shows
  the open "Video Quality" bottom sheet: Auto / 1080p / 480p Data Saver / Original 4K)
- `code5.html/.png` — desktop Live stream page
- `code4.html` + mobile live screenshot — mobile Live view
- `code6.html/.png` — desktop Upload modal
- `code1.html` + mobile upload screenshot — mobile Upload (full page, sticky CTA)

Read every HTML file and DESIGN.md before building the frontend. Reuse the CSS
patterns from these files (`.glass-panel`, `.live-pulse`, coral glow hovers,
gradient progress bar with chunk indicator, etc.) — but rewrite them as clean,
deduplicated code; do not copy the files verbatim.

**Navigation unification (the Stitch exports are inconsistent — fix this):**
- Desktop (≥1024px): sticky top navbar like `screen7.html` — logo left, centered
  pill search, links Library / Live / Upload, avatar right. Do NOT use the left
  sidebar from the player mockup; keep the player page content layout (player +
  right "More recordings" column) but under the unified top navbar.
- Mobile (<768px): bottom tab bar like `screen8.html` — Library, Live, Upload
  tabs with coral active state. Compact top bar with logo + search icon.
- The site must be fully responsive from 360px to 4K. Breakpoints: 1024px
  (sidebar column collapses under the player), 768px (nav switches to bottom
  tabs, grids go single/two-column), 480px.

Stitch pages load Tailwind from CDN. For production, set up the **Tailwind
standalone CLI** (no Node required) to compile a static `web/css/app.css` from
the tokens in DESIGN.md; commit the built CSS so the server works with zero
build steps. Keep hls.js as the only runtime JS dependency (vendored or CDN).

## 1. Project overview

A private "Netflix for screen recordings" running on my Linux server:

1. **Recorder** — cross-platform Python desktop client (Windows 11, macOS,
   Linux/X11) that records the screen with FFmpeg, can push a live stream to
   the server while recording, and uploads finished recordings.
2. **Server** — FastAPI app + MediaMTX (live ingest/output) via docker-compose.
   Stores originals on local disk, transcodes to HLS, serves the web UI.
3. **Web UI** — static frontend (vanilla JS + compiled Tailwind + hls.js)
   implementing the design above: Library, Player, Live, Upload.

Target repo layout:

```
screenflix/
├── design-reference/        # (already present — read-only)
├── server/
│   ├── app.py               # FastAPI entrypoint
│   ├── config.py            # env-driven settings
│   ├── models.py            # SQLAlchemy: Video, ChunkedUpload
│   ├── routes/              # upload.py, videos.py, stream.py, live.py
│   ├── services/            # transcoder.py, thumbnails.py, cleanup.py
│   ├── Dockerfile           # python:3.12-slim + ffmpeg
│   └── requirements.txt
├── web/                     # served by FastAPI as static + templates
│   ├── index.html           # Library
│   ├── player.html
│   ├── live.html
│   ├── css/  js/  vendor/
├── recorder/
│   ├── main.py              # PyQt6 GUI
│   ├── recorder.py          # FFmpeg capture logic
│   ├── platform_utils.py    # OS + hardware encoder detection
│   ├── uploader.py          # chunked upload client
│   ├── config.py            # persisted to ~/.screenflix/config.json
│   └── requirements.txt
├── mediamtx.yml
├── docker-compose.yml
├── .env.example
├── scripts/dev.sh           # run server locally without docker
└── README.md
```

## 2. Server spec (FastAPI + SQLite + FFmpeg)

### Storage & config
- All persistent data under `STORAGE_ROOT` (default `/srv/videos`):
  `originals/`, `hls/`, `thumbnails/`. SQLite DB at `STORAGE_ROOT/db/videos.db`.
- All secrets/paths from environment (`.env.example` documents them):
  `API_KEY`, `STORAGE_ROOT`, `MEDIAMTX_API_URL`, `PUBLIC_HLS_PORT`,
  `RTMP_PUBLISH_USER`, `RTMP_PUBLISH_PASS`, `HLS_RETENTION_DAYS`.
- Never hardcode API keys anywhere, including the frontend.

### Models
`Video`: id (uuid), title, description, tags (comma string), original_filename,
file_path, file_size, checksum, duration, width, height, fps, codec, bitrate,
hls_path, hls_ready, thumbnail_path, status (uploading|processing|ready|error),
view_count, last_viewed_at, created_at, updated_at.
`ChunkedUpload`: upload_id, metadata fields, total_chunks, uploaded_chunks,
temp_dir, status, created_at.

### Endpoints
- `POST /api/upload` — simple multipart upload (small files), auth via
  `X-API-Key` header. Streams to disk in 1MB chunks, never loads file in RAM.
- `POST /api/upload/init` / `POST /api/upload/chunk` / `POST /api/upload/finalize`
  — chunked upload (5MB chunks). Finalize merges chunks, verifies MD5 checksum
  against the client-provided one, kicks off background processing, cleans temp.
  Support resumability: `GET /api/upload/{upload_id}/status` returns which
  chunk indices were received.
- `GET /api/videos` — list with `page`, `limit`, `search` (title ilike),
  `tag` filters; only `status=ready` by default.
- `GET /api/videos/{id}`, `GET /api/videos/{id}/status`,
  `DELETE /api/videos/{id}` (auth; removes original + HLS + thumbnail).
- `GET /api/stream/{id}/master.m3u8`, `/{quality}/playlist.m3u8`,
  `/{quality}/{segment}` — serve HLS from disk. Validate `quality` and
  `segment` against a whitelist pattern to prevent path traversal.
- `GET /api/stream/{id}/direct` — serve the ORIGINAL file with full HTTP
  **Range request** support (use Starlette's FileResponse range handling or
  implement 206 partial responses) so browsers can seek in the 4K original.
  Increment view_count + last_viewed_at here and on master.m3u8.
- `GET /api/thumbnails/{id}` — jpeg.
- `GET /api/live` — proxy MediaMTX API (`/v3/paths/list`), return active
  streams under `live/`: key, hls_url (built from `PUBLIC_HLS_PORT`), reader
  count, start time.
- `GET /`, `/player/{id}`, `/live/{key}` serve the web pages; `/static/*`
  serves assets.

Read-only endpoints (list, stream, thumbnails, live) are open (LAN use);
all mutating endpoints require `X-API-Key`.

### Transcoding pipeline (background task after upload)
1. `ffprobe` metadata extraction (parse JSON; never `eval()` frame rates —
   parse "num/den" safely).
2. Thumbnail at 5s (fall back to 0s for shorter videos), scaled to 480w.
3. HLS ladder — **only two variants** to save disk (originals stay on disk and
   4K playback uses `/direct`): 1080p @ ~4500k and 480p @ ~900k, H.264
   (`libx264 -preset fast`) for maximum browser compatibility, AAC 128k,
   6s segments, VOD playlist, plus a generated `master.m3u8`.
   Never upscale: skip variants taller than the source; always keep at least
   the smallest one.
4. Set `hls_ready`, `status=ready`. On any failure set `status=error` and log.
5. Concurrency: run transcodes through an asyncio queue with max 1–2 workers
   so simultaneous uploads don't fork unbounded ffmpeg processes.

### HLS retention (disk economy)
Daily background job: for videos not viewed in `HLS_RETENTION_DAYS` (default 30),
delete the HLS directory and set `hls_ready=false`. When a player requests
`master.m3u8` for such a video, respond 202 + trigger regeneration, and the
frontend falls back to `/direct` playback until HLS is ready again.

## 3. Live streaming (MediaMTX)

- `docker-compose.yml`: two services — `server` (FastAPI, port 8000) and
  `mediamtx` (ports 1935 RTMP, 8888 HLS, 9997 API). Shared volume for
  `STORAGE_ROOT`. `restart: unless-stopped`.
- `mediamtx.yml`: LL-HLS enabled (`hlsVariant: lowLatency`, 1s segments,
  200ms parts, CORS `*`), API on 9997, path `live/~^.+$` with
  `publishUser`/`publishPass` taken from env — anonymous publishing must be
  rejected. Reading (playback) stays open.
- Recorder pushes to `rtmp://user:pass@server:1935/live/{stream_key}`.
- Web plays `http://server:8888/live/{key}/index.m3u8` via hls.js with
  `lowLatencyMode: true` and automatic reconnect on fatal errors (retry every
  3s while the stream is listed in `/api/live`).

## 4. Web UI spec

Implement four views styled strictly per `design-reference/`:

**Library (`index.html`)** — per screen7/screen8:
- "Live Now" section at top: rendered ONLY when `/api/live` returns streams;
  poll every 10s. Cards have the violet pulsing LIVE badge (`.live-pulse`
  animation from code5.html) and viewer count. Clicking opens `/live/{key}`.
- Featured hero card = newest ready video: big thumbnail, play overlay,
  4K/2K/HD badge (derive from height: ≥2160→4K, ≥1440→2K, ≥1080→HD).
- Filter chips (All, Meetings, Tutorials, Gameplay, Presentations) filter by
  tag; debounced search (300ms) wired to `/api/videos?search=`.
- Responsive grid → single column list on mobile; duration badge bottom-right,
  quality badge top-left, meta line (date, views, file size).
- Empty state: friendly "No recordings yet — hit record!".

**Player (`player.html`)** — per screen1/code2 + mobile code3/code4:
- hls.js if `hls_ready`, Safari native HLS fallback, `/direct` fallback on
  fatal HLS errors or when hls_ready=false.
- Quality selector: Auto / 1080p / 480p (hls.js levels) / **Original** (switches
  the `<video>` src to `/direct`, preserving currentTime). Desktop: dropdown in
  the control bar; mobile: bottom sheet exactly like code4.png.
- Keyboard shortcuts: space/k play-pause, f fullscreen, m mute, ←/→ ±10s,
  ↑/↓ volume.
- Title, meta row (date, duration, resolution, views), tag pills, description
  (collapsible "Show more" on mobile), Download (`/direct` with download attr),
  Share (copy URL), Delete (ghost danger; prompts for API key if none stored,
  keep it in localStorage after first entry).
- Right column "More recordings" (desktop) / list below (mobile).

**Live (`live.html`)** — per code5 + mobile live screenshot:
- LL-HLS playback, pulsing violet LIVE badge, "~3s delay" chip, uptime timer
  computed from stream start time, viewer count polled every 5s from `/api/live`.
- Offline state: if the key disappears from `/api/live`, show "Stream ended —
  the recording will appear in your library shortly" with a link back.

**Upload** — desktop modal per code6, mobile full page per code1:
- Drag & drop + browse; auto-fill title from filename.
- Always use the chunked endpoints (5MB chunks) with real progress: percent,
  speed (MB/s), "chunk N / M" — the exact UI from the design. Compute MD5
  in the browser incrementally (SparkMD5, vendored) while reading chunks.
- On finish, poll `/api/videos/{id}/status` and show "Processing…" until ready.

No frontend framework. Organize JS as small ES modules (`api.js`, `player.js`,
`upload.js`, `live.js`, `ui.js`). Escape all user-provided strings before
injecting into DOM (XSS).

## 5. Recorder client spec (PyQt6, Win11 / macOS / Linux-X11)

- **Capture per OS**: Windows → `ddagrab` (Desktop Duplication, handles 4K@60;
  fall back to `gdigrab` if unavailable); macOS → `avfoundation` with
  `-capture_cursor 1` and a settings dialog that lists devices via
  `ffmpeg -f avfoundation -list_devices true` so the user picks screen/audio
  index; Linux → `x11grab` + PulseAudio default. On Wayland show a clear
  message recommending an X11 session or wf-recorder (do not crash).
- **Encoder auto-detection** (`platform_utils.py`): probe `ffmpeg -encoders`
  and pick the best HEVC encoder in this order: `hevc_videotoolbox` (macOS),
  `hevc_nvenc` (verify with nvidia-smi), `hevc_amf`, `hevc_qsv`,
  `hevc_vaapi` (verify /dev/dri/renderD128), else software `libx265 -crf 28
  -preset medium -tag:v hvc1`. Show the chosen encoder in the UI.
- **Resolution presets**: Source / 4K / 2K / 1080p — downscale only, never
  upscale (`scale='min(W,iw)':-2`).
- **Local recording**: HEVC MP4, `-movflags +faststart`, keyframe every 2s,
  AAC audio.
- **Go Live mode**: single FFmpeg process using the `tee` muxer — output 1 is
  the local HEVC file (full resolution), output 2 is an H.264 1080p
  `veryfast` 4500k stream to `rtmp://user:pass@host:1935/live/{stream_key}`
  as FLV. Test the tee escaping carefully; if tee proves fragile on some
  platform, fall back to two mapped outputs in one command.
- **GUI**: Record tab (big record button, timer, encoder/resolution/fps
  settings, Go Live toggle, stream key field), Upload tab (recordings list,
  title/description/tags, progress bar with chunk indicator), Library tab
  (button opening the web UI). Settings persisted to
  `~/.screenflix/config.json`. Global hotkey Ctrl+R (Cmd+R on macOS).
- **Auto-upload**: on stop, if enabled, chunked-upload the file with resume
  support (query `/api/upload/{id}/status`, skip received chunks); optional
  delete-after-upload.
- Graceful stop: send `q` to ffmpeg stdin, wait, then terminate on timeout.

## 6. Milestones (commit after each)

1. **Scaffold + server core**: repo layout, config, models, docker-compose,
   mediamtx.yml, simple+chunked upload, videos API, direct streaming with
   Range, thumbnails. Smoke-test with curl.
2. **Transcoder**: HLS pipeline, queue, master playlist, retention job.
3. **Web UI — Library + Player**: compiled Tailwind theme from DESIGN.md,
   both pages fully responsive, hls.js playback + quality selector +
   Original mode + upload modal/page.
4. **Live**: MediaMTX auth config, `/api/live`, live.html, Live Now section.
5. **Recorder**: platform_utils, recorder, tee live mode, uploader, GUI.
6. **Polish + docs**: error states, empty states, README with setup for the
   Linux server (docker compose up) and each client OS (ffmpeg install
   instructions per platform), .env.example, `scripts/dev.sh`.

## 7. Quality bar / acceptance

- `docker compose up` on a clean Linux box brings up a working system.
- Uploading a 2GB file via web works without exhausting RAM; progress shows
  chunk N/M; checksum verified.
- A 4K HEVC original plays via "Original" quality with seeking (Range).
- HLS auto-switches between 1080p/480p on throttled connection.
- Pushing RTMP (e.g. from OBS or the recorder) makes the stream appear in
  Live Now within 10s and plays with <5s latency.
- Lighthouse mobile layout check: no horizontal scroll at 360px width.
- No secrets in git; `ruff` clean on Python; no `eval`, no path traversal in
  stream routes.
