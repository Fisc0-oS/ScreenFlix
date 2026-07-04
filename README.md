# ScreenFlix

A private "Netflix for screen recordings" for a home/office LAN: a FastAPI +
MediaMTX server that stores recordings, transcodes them to HLS, and serves a
web UI (Library / Player / Live / Upload), plus a cross-platform PyQt6
recorder client (Windows 11, macOS, Linux/X11) that captures the screen with
FFmpeg and can push a live RTMP stream while recording.

```
screenflix/
├── server/        FastAPI app, SQLite models, transcoding pipeline
├── web/           static UI served by the server (vanilla JS + Tailwind + hls.js)
├── recorder/       PyQt6 desktop client
├── mediamtx.yml    live RTMP ingest / LL-HLS output config
└── docker-compose.yml
```

## 1. Server setup (Linux, Docker)

Requires Docker and the Compose plugin on the machine that will host
ScreenFlix.

```bash
git clone <this repo> screenflix && cd screenflix
cp .env.example .env
# edit .env: set API_KEY and RTMP_PUBLISH_PASS to real random values,
# and PUBLIC_HOST to the server's LAN IP or hostname (not "localhost" -
# that's only correct if you're browsing from the server itself).
docker compose up --build -d
```

- Web UI: `http://<PUBLIC_HOST>:8000`
- RTMP publish (from the recorder or OBS): `rtmp://<PUBLIC_HOST>:1935/live/{stream_key}?user=<RTMP_PUBLISH_USER>&pass=<RTMP_PUBLISH_PASS>`
- Recordings/HLS/thumbnails live under the `videos_data` Docker volume
  (`STORAGE_ROOT`, default `/srv/videos` inside the container).

Check it's healthy:

```bash
curl http://localhost:8000/healthz   # {"status": "ok"}
```

### Configuration reference (`.env`)

| Variable | Purpose |
|---|---|
| `API_KEY` | Required in the `X-API-Key` header for all mutating endpoints (upload, delete). Read-only endpoints (list, stream, thumbnails, live) are open on the LAN. |
| `STORAGE_ROOT` | Where originals, HLS renditions, thumbnails and the SQLite DB live. |
| `MEDIAMTX_API_URL` | Internal URL the server uses to query MediaMTX's admin API (`/api/live`). Not reachable from outside the compose network by design. |
| `PUBLIC_HLS_PORT` | Port `/api/live`'s `hls_url` points viewers at for HLS playback (the hostname part comes from the request's own `Host` header, so it works for whichever address a viewer actually used to reach the server - `PUBLIC_HOST` is only a fallback if that header is ever missing). |
| `RTMP_PUBLISH_USER` / `RTMP_PUBLISH_PASS` | Credentials required to publish (not read) an RTMP stream to MediaMTX. Anonymous publish is rejected. |
| `HLS_RETENTION_DAYS` | Videos unwatched for this many days have their HLS renditions purged (regenerated on next playback request) to save disk; originals are never deleted by this job. |

### Development without Docker

Requires `ffmpeg`/`ffprobe` on `PATH` (see the per-OS install commands in
section 3 - the same packages work for running the server locally).

```bash
scripts/dev.sh   # creates a venv, installs deps, runs uvicorn --reload on :8000
```

This skips MediaMTX entirely, so `/api/live` will just report no live
streams; run `docker compose up mediamtx` alongside it if you need live
streaming locally too.

## 2. Live streaming

MediaMTX runs LL-HLS (~1-3s glass-to-glass latency) and rejects anonymous
RTMP publishing. To go live from any encoder (OBS, ffmpeg, the recorder's
"Go Live" toggle):

```
rtmp://<PUBLIC_HOST>:1935/live/{any-stream-key}?user=<RTMP_PUBLISH_USER>&pass=<RTMP_PUBLISH_PASS>
```

**Credentials must be query-string params, not `rtmp://user:pass@host/...`
userinfo** - that's the more common-looking form for e.g. FTP/HTTP URLs, but
MediaMTX's `authInternalUsers` only reads RTMP publish auth from the query
string. The userinfo form connects but always fails with `authentication
failed: authentication failed` in the MediaMTX logs, even with the right
username/password.

The stream appears in the web UI's "Live Now" section within ~10s (polled
every 10s) and at `http://<PUBLIC_HOST>:8000/live/{stream-key}`. Playback
(reading) is open - anyone on the LAN can watch without credentials.

### Live streams are automatically saved to the library

MediaMTX records every `live/` stream to disk (`mediamtx.yml`'s `record`/
`recordPath`, under `STORAGE_ROOT/live_recordings/`, shared with the server
via the same Docker volume). A background loop in the server
(`server/services/live_ingest.py`, polling every 30s) picks up recordings
whose stream has stopped and are old enough to be safely finalized, then
feeds them through the exact same pipeline as an upload: metadata, a
thumbnail, an HLS ladder, and a `status=ready` row tagged `live`, titled
from the stream key and the finish time. No manual step is needed - stop
streaming, and within roughly a minute the recording shows up in the
Library like any other video.

This runs as a poller rather than a MediaMTX hook
(`runOnRecordSegmentComplete`/`runOnNotReady`) because the official
`bluenviron/mediamtx` Docker image ships nothing but the `mediamtx` binary
itself - no shell, no `curl`, no coreutils - so a hook has nothing to
execute inside that container. Recordings under ~64KB (a stream that
connected and disconnected within a second or two) are discarded rather
than cluttering the library; a session longer than `recordSegmentDuration`
(12h) rolls over into a second recording, ingested as its own video rather
than never finishing.

### Troubleshooting: RTMP publish fails / "authentication failed"

1. Check you're using the query-string credential form above, not
   `user:pass@host` - this is the most common cause.
2. Confirm the vars actually resolve: `docker compose config` should show
   `MTX_AUTHINTERNALUSERS_1_USER`/`_PASS` under the `mediamtx` service with
   your real values, not blank. If they're blank, `.env` is missing or
   doesn't define `RTMP_PUBLISH_USER`/`RTMP_PUBLISH_PASS` - compose will
   also print `variable is not set. Defaulting to a blank string.` warnings
   in that case.
3. `docker compose exec mediamtx env` will fail with `exec: "env": executable
   file not found` - MediaMTX's image ships no shell/coreutils, so this
   isn't a way to check its environment. Use `docker compose config` (above)
   or inspect the *effective* MediaMTX config instead:
   `docker compose exec server python3 -c "import httpx; print(httpx.get('http://mediamtx:9997/v3/config/global/get').json()['authInternalUsers'])"`
   - index 1 should show your publish user with a `publish` permission
   (index 0 is the anonymous read/api user and should stay untouched).

## 3. Recorder client setup

The recorder needs Python 3.11+ and `ffmpeg`/`ffprobe` on `PATH`.

### Windows 11

```powershell
winget install ffmpeg          # or: choco install ffmpeg
py -3 -m venv .venv
.venv\Scripts\pip install -r recorder\requirements.txt
.venv\Scripts\python -m recorder.main
```

Screen capture defaults to `gdigrab` - no GPU/driver dependency, works on
every Windows machine. The Record tab has a "Windows capture" selector to
opt into `ddagrab` (Desktop Duplication) instead, which handles 4K@60
better *if* your GPU driver is recent enough to downconvert its D3D11
frames - on an older driver it fails outright (`Function not implemented`)
rather than degrading gracefully, which is why it isn't the default. Audio
capture needs a "Stereo Mix" or virtual-audio-cable device enabled in
Windows Sound settings for `dshow` to see `audio=virtual-audio-capturer`.

### macOS

```bash
brew install ffmpeg
python3 -m venv .venv
source .venv/bin/activate
pip install -r recorder/requirements.txt
python -m recorder.main
```

The first run will prompt for **Screen Recording** permission (System
Settings → Privacy & Security) - required for `avfoundation` capture and for
`pynput`'s global hotkey listener. If audio doesn't show up, check available
device indices with:

```bash
ffmpeg -f avfoundation -list_devices true -i ""
```

### Linux (X11 only - Wayland is not supported)

```bash
# Debian/Ubuntu
sudo apt install ffmpeg pulseaudio-utils build-essential python3-dev python3-venv
# Fedora
sudo dnf install ffmpeg pulseaudio-utils gcc python3-devel   # ffmpeg needs RPM Fusion enabled
# Arch
sudo pacman -S ffmpeg pulseaudio base-devel

python3 -m venv .venv
source .venv/bin/activate
pip install -r recorder/requirements.txt
python -m recorder.main
```

`build-essential`/`gcc`/`python3-dev` (or your distro's equivalents) are
needed because `pynput`'s Linux backend (used for the global Ctrl+R hotkey)
compiles a small `evdev` extension on install.

If you're on Wayland, the app still runs but screen capture and the global
hotkey are disabled with an on-screen message - log into an X11 session
(most desktop environments offer one at the login screen), or use
[wf-recorder](https://github.com/ammen99/wf-recorder) instead.

### Using the recorder

- **Record tab**: pick an encoder (auto-detected HEVC hardware encoder, or
  `libx265` software), resolution cap (downscale-only, never upscales),
  FPS, and optionally "Go Live" with a stream key. Ctrl+R (Cmd+R on macOS)
  starts/stops recording globally, even when the window isn't focused.
- **Upload tab**: lists local recordings; uploads via the same chunked,
  resumable protocol as the web UI (5MB chunks, MD5-verified). If the app
  is closed or the network drops mid-upload, re-selecting the file and
  uploading again resumes from the last chunk instead of restarting.
- **Library tab**: opens the web UI in your default browser.

Encoder auto-detection actually runs a throwaway test encode for each
hardware candidate (NVENC, QuickSync, VAAPI, AMF, VideoToolbox) rather than
trusting ffmpeg's compiled-in encoder list, since that list includes
encoders ffmpeg *can* use in principle even when the matching GPU/driver
isn't present. If none of the hardware encoders pass, it falls back to
`libx265` (software).

## 4. Acceptance checks

- `docker compose up` on a clean Linux box brings up a working system with
  no manual steps beyond editing `.env`.
- Uploading a large file (web or recorder) never buffers the whole file in
  RAM - both stream to disk / read in fixed-size chunks.
- A 4K/HEVC original plays via the player's "Original" quality with full
  seek support (HTTP Range).
- HLS auto-switches between 1080p/480p renditions; the "Original" option
  always falls back to the source file directly.
- `ruff check server/ recorder/` is clean; no `eval`, no unsanitized paths
  in the streaming routes (quality/segment names are validated against a
  whitelist regex before touching disk).
- No secrets are committed - `.env` is gitignored; only `.env.example` (with
  placeholder values) is tracked.
