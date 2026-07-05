# ScreenFlix

A private "Netflix for screen recordings," self-hosted for a home/office LAN.
It's a FastAPI + MediaMTX server that stores recordings, transcodes them to
HLS, and serves a web UI (Library / Player / Live / Upload) where you can
search, tag, edit metadata, and trim/cut clips - plus an optional
cross-platform PyQt6 recorder client (Windows 11, macOS, Linux/X11) that
captures the screen with FFmpeg and can push a live RTMP stream while
recording.

## Architecture

```
screenflix/
├── server/          FastAPI app, SQLite models, transcoding pipeline
├── web/             static UI served by the server (vanilla JS + Tailwind + hls.js)
├── recorder/        optional PyQt6 desktop client
├── mediamtx.yml     live RTMP ingest / LL-HLS output config
└── docker-compose.yml
```

- **server** (FastAPI + SQLite) owns all state: video metadata, upload
  handling, ffmpeg/ffprobe orchestration, and the HTTP API the web UI and
  recorder both talk to. A small in-process queue (`server/services/queue.py`)
  bounds how many ffmpeg jobs (transcode, HLS regen, trim/cut) run at once.
- **web** is a static site (no build step beyond Tailwind's CSS, no
  framework) served directly by the FastAPI app and driven by vanilla JS
  fetch calls to the API.
- **MediaMTX** handles RTMP ingest and low-latency HLS output for live
  streaming, and records every live session to disk so the server can pick
  it up afterward - it never talks to SQLite or the rest of the app
  directly, only through files on the shared storage volume and its own
  admin API.
- **recorder** is a standalone desktop app; it only ever talks to the server
  over the same HTTP API a browser would use (chunked upload) and to
  MediaMTX over RTMP (Go Live) - it has no special access.
- Everything durable - originals, HLS renditions, thumbnails, the SQLite DB,
  live recordings pending ingest - lives under one directory tree,
  `STORAGE_ROOT`, so backing up or moving the whole app is "copy this
  directory."

## Prerequisites

- Docker and the Compose plugin, on the machine that will host ScreenFlix.
- Nothing else for a Docker-based server setup - ffmpeg/ffprobe are baked
  into the server image.
- For the optional native recorder: Python 3.11+ and `ffmpeg`/`ffprobe` on
  `PATH` (see [section 3](#3-recorder-client-setup-optional)).

## 1. Server setup

```bash
git clone <this repo> screenflix && cd screenflix
cp .env.example .env
# edit .env: set ADMIN_PASSWORD and RTMP_PUBLISH_PASS to real random values
# (python3 -c "import secrets; print(secrets.token_urlsafe(32))")
docker compose up --build -d
```

- Web UI: `http://<server-host>:8000` (your server's LAN IP or hostname -
  not "localhost", that's only correct if you're browsing from the server
  itself). First login is `ADMIN_USERNAME`/`ADMIN_PASSWORD` from `.env`,
  which forces a password change immediately.
- RTMP publish (from OBS or the recorder): `rtmp://<server-host>:1935/live/{stream_key}?user=<RTMP_PUBLISH_USER>&pass=<RTMP_PUBLISH_PASS>`

Check it's healthy:

```bash
curl http://localhost:8000/healthz   # {"status": "ok"}
```

### Configuration reference (`.env`)

| Variable | Purpose |
|---|---|
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | Seeds the first admin account on first run only (ignored once an admin exists in the DB). `ADMIN_PASSWORD` must be at least 12 characters and not a common/placeholder password. The seeded account is forced to change its password on first login. |
| `SESSION_LIFETIME_DAYS` | Session cookie lifetime, in days. |
| `COOKIE_SECURE` | Adds the `Secure` attribute to the session cookie - leave `false` for plain-HTTP LAN deployments (the default), set `true` once you put TLS in front. |
| `STORAGE_ROOT` | Where originals, HLS renditions, thumbnails, live recordings pending ingest, and the SQLite DB live. See [Storage](#storage) below. |
| `MEDIAMTX_API_URL` | Internal URL the server uses to query MediaMTX's admin API (`/api/live`). Not reachable from outside the compose network by design. |
| `MEDIAMTX_HLS_URL` | Internal URL the server proxies live HLS (playlists/segments) through, so live media requests get the same session/visibility check as everything else. Also not reachable from outside the compose network - MediaMTX's HLS port is not published to the host. |
| `RTMP_PUBLISH_USER` / `RTMP_PUBLISH_PASS` | Credentials required to publish (not watch) an RTMP stream to MediaMTX. Anonymous publish is rejected. |
| `HLS_RETENTION_DAYS` | Videos unwatched for this many days have their HLS renditions purged (regenerated on next playback request) to save disk; originals are never deleted by this job. |

### Development without Docker

Requires `ffmpeg`/`ffprobe` on `PATH` (see the per-OS install commands in
[section 3](#3-recorder-client-setup-optional) - the same packages work for
running the server locally).

```bash
scripts/dev.sh   # creates a venv, installs deps, runs uvicorn --reload on :8000
```

This skips MediaMTX entirely, so `/api/live` will just report no live
streams; run `docker compose up mediamtx` alongside it if you need live
streaming locally too.

## Storage

`STORAGE_ROOT` (default `/srv/videos` inside the container) is the one
directory tree that holds everything durable: `originals/`, `hls/`,
`thumbnails/`, `uploads_tmp/` (in-progress chunked uploads),
`live_recordings/` (finished live sessions waiting to be ingested), and
`db/videos.db`.

`docker-compose.yml` bind-mounts a host path straight into that location for
both the `server` and `mediamtx` services:

```yaml
volumes:
  - /srv/videos:/srv/videos   # <host path>:<STORAGE_ROOT>
```

Point the host side at a dedicated disk for anything beyond casual use -
recordings add up fast. To move an existing installation onto a new disk:

```bash
docker compose down                      # stops containers, keeps all data
# mount/format the new disk at, say, /srv/videos, then copy the old data over:
docker run --rm -v <old_volume_or_path>:/old:ro -v /srv/videos:/new alpine sh -c "cp -a /old/. /new/"
# update the volumes: lines in docker-compose.yml to point at /srv/videos, then:
docker compose up -d
```

Both containers run as root, so no `chown`/UID mapping is needed for a bind
mount - just make sure the host path exists and has enough free space before
`docker compose up`.

## 2. Live streaming

MediaMTX runs LL-HLS (~1-3s glass-to-glass latency) and rejects anonymous
RTMP publishing.

### Streaming in with OBS

1. **Settings → Stream → Service: Custom...**
2. **Server**: `rtmp://<server-host>:1935/live`
3. **Stream Key**: `{any-stream-key}?user=<RTMP_PUBLISH_USER>&pass=<RTMP_PUBLISH_PASS>`
   (the stream key becomes the URL you watch at, e.g. key `desktop` →
   `http://<server-host>:8000/live/desktop`)

Equivalently, as one full URL (for `ffmpeg -f flv` or the recorder's Go Live
tab): `rtmp://<server-host>:1935/live/{any-stream-key}?user=<RTMP_PUBLISH_USER>&pass=<RTMP_PUBLISH_PASS>`

**Credentials must be query-string params, not `rtmp://user:pass@host/...`
userinfo** - that's the more common-looking form for e.g. FTP/HTTP URLs, but
MediaMTX's `authInternalUsers` only reads RTMP publish auth from the query
string. The userinfo form connects but always fails with `authentication
failed: authentication failed` in the MediaMTX logs, even with the right
username/password.

**Audio**: OBS's audio source selection controls what gets captured, not
ScreenFlix or MediaMTX - they just relay whatever tracks OBS sends. To
stream a single application's sound instead of your whole desktop, add an
**Application Audio Capture** source (Windows 11 / recent OBS) scoped to
that app, and mute/remove "Desktop Audio" so system sounds and other apps
don't bleed in.

The stream appears in the web UI's "Live Now" section within ~10s (polled
every 10s) and at `http://<server-host>:8000/live/{stream-key}`.

**Every stream is private by default** - only an admin can see or watch it,
same as an uploaded video. From the live page, an admin gets a Public/Private
toggle to make a specific stream key visible to viewers; toggling it back to
private immediately cuts off any viewer currently watching (every playlist
and segment request is re-checked, not just the initial page load). MediaMTX
itself never serves HLS to a browser directly - the server proxies every live
media request through `/api/live/{key}/hls/...`, gated by the same
login+visibility check as everything else, and MediaMTX's HLS port isn't
published to the host at all (see `docker-compose.yml`).

### Live streams are automatically saved to the library

MediaMTX records every `live/` stream to disk (`mediamtx.yml`'s `record`/
`recordPath`, under `STORAGE_ROOT/live_recordings/`, shared with the server
via the same storage mount). A background loop in the server
(`server/services/live_ingest.py`, polling every 30s) picks up recordings
whose stream has stopped and are old enough to be safely finalized, then
feeds them through the exact same pipeline as an upload: metadata, a
thumbnail, an HLS ladder, and a `status=ready` row tagged `live`, titled
from the stream key and the finish time (rename it from the player's edit
button whenever you like - see [Editing videos](#editing-videos)). No
manual step is needed - stop streaming, and within roughly a minute the
recording shows up in the Library like any other video.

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

## Editing videos

The player has two editing tools, both admin-only and both
**non-destructive** - they always write a new video and leave the source
untouched:

- **Metadata** (pencil icon): title, description, and tags as removable
  chips. This is what makes the library's tag filter chips (Meetings,
  Tutorials, ...) useful, and how you'd give an auto-saved live recording a
  real title.
- **Trim/cut** (scissors icon): a timeline UI to either keep a
  `[start, end]` range (trim) or mark one or more ranges to remove and
  concatenate the rest (cut). "Save as new video" runs the edit through the
  same background queue as transcoding, then the result goes through the
  normal thumbnail/HLS pipeline like any other video.

## 3. Recorder client setup (optional)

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

## Accounts, roles, and privacy

Every account is either **admin** or **viewer**. There's no public
sign-up - the admin creates viewer accounts from the Users page
(account menu → Manage users). Auth is a server-side session (httponly
cookie), not a shared secret: every data and mutating endpoint requires a
valid session, and every mutating one additionally requires the admin role,
enforced per-request on the server (not just hidden in the UI).

Everything is **private by default** and an admin has to explicitly publish
it: uploaded/edited videos, auto-saved live recordings, and live streams
themselves (an admin toggles a stream key public/private from the live
page). A viewer only ever sees public content - private videos and streams
return 404 (not 403) to a viewer, identical to a nonexistent id, so a
hand-crafted request can't distinguish "private" from "doesn't exist."

## Security: not hardened for the public internet

ScreenFlix is built for a trusted home/office LAN, not for exposure on the
open internet. Specifically:

- **No TLS.** Everything is plain HTTP/RTMP; session cookies, credentials,
  and video content cross the network unencrypted. Set `COOKIE_SECURE=true`
  once you put TLS in front (see below).
- **No rate limiting or brute-force protection** on login or RTMP publish
  credentials.

If you want to reach ScreenFlix from outside your LAN, don't just
port-forward it. Put something in front of it that actually provides
encryption for the public internet - a
WireGuard/[Tailscale](https://tailscale.com/) network (recommended: this
gets you "feels local" access from anywhere with no exposed ports at all),
or a reverse proxy (Caddy/nginx/Traefik) terminating TLS in front of ports
8000/1935 (MediaMTX's HLS and admin API ports, 8888/9997, are never
published to the host at all - see `docker-compose.yml`).

## 4. Acceptance checks

- `docker compose up` on a clean Linux box brings up a working system with
  no manual steps beyond editing `.env`.
- Uploading a large file (web or recorder) never buffers the whole file in
  RAM - both stream to disk / read in fixed-size chunks.
- A 4K/HEVC original plays via the player's "Original" quality with full
  seek support (HTTP Range).
- HLS auto-switches between 1080p/480p renditions; the "Original" option
  always falls back to the source file directly.
- Trimming or cutting a video produces a new, independently playable video
  and leaves the source's file/duration/size unchanged.
- `ruff check server/` is clean; no `eval`, no unsanitized paths in the
  streaming routes (quality/segment names are validated against a
  whitelist regex before touching disk).
- No secrets are committed - `.env` is gitignored; only `.env.example`
  (with placeholder values) is tracked.
