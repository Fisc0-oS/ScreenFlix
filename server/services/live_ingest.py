"""Picks up MediaMTX recordings of finished live streams and feeds them
through the same ingestion pipeline as an uploaded video (metadata,
thumbnail, HLS ladder) - so a live stream ends up in the library exactly
like an upload does.

Why polling instead of a MediaMTX hook (runOnRecordSegmentComplete /
runOnNotReady): the official bluenviron/mediamtx Docker image ships nothing
but the mediamtx binary itself - no shell, no curl, no coreutils at all.
MediaMTX launches "runOn*" commands via `sh -c`, so a hook has no shell to
run in and nothing to exec even if it did. A poller living in the *server*
container (which already has Python, ffmpeg, and network access to both
MediaMTX's API and the shared storage volume) is the only mechanism that
actually works in this deployment, not just the more convenient one.
"""
import asyncio
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import httpx

from ..config import settings
from ..models import SessionLocal, Video

# Extra settle margin after a path stops being live, on top of the "not in
# /v3/paths/list anymore" check, in case MediaMTX is still flushing the last
# recording part to disk.
SETTLE_SECONDS = 10
# Recordings smaller than this are almost certainly a connect-then-
# immediately-disconnect (stream started/stopped within a second or two)
# rather than real content; discard instead of cluttering the library.
MIN_VALID_SIZE_BYTES = 64 * 1024


async def _active_live_paths() -> set[str] | None:
    """MediaMTX path names (e.g. "live/mystream") currently publishing.

    None means "couldn't reach MediaMTX" - callers should skip ingestion
    entirely this tick rather than risk treating a path as finished when we
    simply failed to ask.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.mediamtx_api_url}/v3/paths/list")
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError:
        return None
    return {p["name"] for p in data.get("items", []) if p.get("ready")}


def _stream_path_for(recording_file: Path) -> str:
    """live_recordings/live/{key}/{timestamp}.mp4 -> "live/{key}" (matches
    MediaMTX's own path naming, as used in /v3/paths/list and /api/live)."""
    rel = recording_file.relative_to(settings.live_recordings_dir)
    return "/".join(rel.parts[:-1])


def find_ingestible_recordings(active_paths: set[str]) -> list[tuple[Path, str]]:
    """Recording files whose stream is no longer live and old enough to be
    considered finalized (not mid-write). Returns (file, stream_path) pairs."""
    root = settings.live_recordings_dir
    if not root.exists():
        return []

    now = datetime.utcnow().timestamp()
    found = []
    for recording_file in sorted(root.rglob("*.mp4")):
        stream_path = _stream_path_for(recording_file)
        if stream_path in active_paths:
            continue  # still being written
        age = now - recording_file.stat().st_mtime
        if age < SETTLE_SECONDS:
            continue  # just stopped - give MediaMTX a moment to finish flushing
        found.append((recording_file, stream_path))
    return found


def ingest_one(recording_file: Path, stream_path: str) -> str | None:
    """Moves a finalized recording into originals/ and creates its Video
    row (status=processing, same as a freshly finalized upload). Returns the
    new video_id to be enqueued for transcoding, or None if the recording
    was discarded as too small to be real content."""
    size = recording_file.stat().st_size
    if size < MIN_VALID_SIZE_BYTES:
        print(f"[live-ingest] discarding tiny recording ({size}B) from '{stream_path}': {recording_file}")
        recording_file.unlink(missing_ok=True)
        _rmdir_if_empty(recording_file.parent)
        return None

    key = stream_path.split("/", 1)[-1] if "/" in stream_path else stream_path
    video_id = str(uuid.uuid4())
    settings.originals_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.originals_dir / f"{video_id}.mp4"
    shutil.move(str(recording_file), str(dest))
    _rmdir_if_empty(recording_file.parent)

    db = SessionLocal()
    try:
        video = Video(
            id=video_id,
            title=f"{key} - {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
            description=f"Recorded from the live stream '{key}'.",
            tags="live",
            original_filename=dest.name,
            file_path=str(dest),
            file_size=dest.stat().st_size,
            status="processing",
            visibility="private",
        )
        db.add(video)
        db.commit()
    finally:
        db.close()

    print(f"[live-ingest] ingested '{stream_path}' -> video {video_id}")
    return video_id


def _rmdir_if_empty(directory: Path) -> None:
    try:
        directory.rmdir()
    except OSError:
        pass  # not empty (other segments still in there) or already gone


async def ingest_finished_live_recordings() -> list[str]:
    """One pass over live_recordings/: returns video_ids that were created
    and still need transcode_queue.enqueue() (left to the caller, since
    enqueueing must run on the event loop and importing .queue here would
    create a circular import - queue imports transcoder, not this module,
    but app.py already owns the queue's lifecycle)."""
    active = await _active_live_paths()
    if active is None:
        return []

    candidates = await asyncio.to_thread(find_ingestible_recordings, active)

    video_ids = []
    for recording_file, stream_path in candidates:
        video_id = await asyncio.to_thread(ingest_one, recording_file, stream_path)
        if video_id:
            video_ids.append(video_id)
    return video_ids
