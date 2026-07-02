import mimetypes
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.orm import Session

from ..models import Video, get_db
from ..services.queue import transcode_queue

router = APIRouter(prefix="/api/stream", tags=["stream"])
thumb_router = APIRouter(prefix="/api/thumbnails", tags=["thumbnails"])

# Whitelists to prevent path traversal via quality/segment URL params.
QUALITY_RE = re.compile(r"^(1080p|480p)$")
SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(ts|m4s|mp4)$")
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")

READ_CHUNK = 1024 * 1024


def _touch_view(db: Session, v: Video) -> None:
    v.view_count = (v.view_count or 0) + 1
    v.last_viewed_at = datetime.utcnow()
    db.commit()


def _get_video_or_404(db: Session, video_id: str) -> Video:
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    return v


@router.get("/{video_id}/direct")
async def stream_direct(video_id: str, request: Request, db: Session = Depends(get_db)):
    v = _get_video_or_404(db, video_id)
    path = Path(v.file_path)
    if not path.exists():
        raise HTTPException(404, "File missing on disk")

    file_size = path.stat().st_size
    content_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
    range_header = request.headers.get("range")

    _touch_view(db, v)

    if range_header:
        m = RANGE_RE.match(range_header)
        if not m:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})

        start_s, end_s = m.groups()
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else file_size - 1
        end = min(end, file_size - 1)
        if start > end or start >= file_size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})

        length = end - start + 1

        def ranged_iter():
            with open(path, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    data = f.read(min(READ_CHUNK, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
        }
        return StreamingResponse(ranged_iter(), status_code=206, media_type=content_type, headers=headers)

    def full_iter():
        with open(path, "rb") as f:
            while True:
                data = f.read(READ_CHUNK)
                if not data:
                    break
                yield data

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(file_size)}
    return StreamingResponse(full_iter(), media_type=content_type, headers=headers)


@router.get("/{video_id}/master.m3u8")
async def master_playlist(video_id: str, db: Session = Depends(get_db)):
    v = _get_video_or_404(db, video_id)

    master_path = Path(v.hls_path) / "master.m3u8" if v.hls_path else None
    if not v.hls_ready or not master_path or not master_path.exists():
        # Retention (or a not-yet-processed upload) means HLS isn't on disk.
        # Kick off regeneration and let the frontend fall back to /direct
        # until this comes back 200.
        if v.status == "ready":
            await transcode_queue.enqueue(video_id, kind="hls_only")
        return Response(status_code=202, content="HLS not ready")

    _touch_view(db, v)
    return FileResponse(master_path, media_type="application/vnd.apple.mpegurl")


@router.get("/{video_id}/{quality}/playlist.m3u8")
async def variant_playlist(video_id: str, quality: str, db: Session = Depends(get_db)):
    if not QUALITY_RE.match(quality):
        raise HTTPException(400, "Invalid quality")
    v = _get_video_or_404(db, video_id)
    if not v.hls_ready or not v.hls_path:
        raise HTTPException(404, "HLS not available")

    playlist_path = Path(v.hls_path) / quality / "playlist.m3u8"
    if not playlist_path.exists():
        raise HTTPException(404, "Playlist not found")
    return FileResponse(playlist_path, media_type="application/vnd.apple.mpegurl")


@router.get("/{video_id}/{quality}/{segment}")
async def hls_segment(video_id: str, quality: str, segment: str, db: Session = Depends(get_db)):
    if not QUALITY_RE.match(quality):
        raise HTTPException(400, "Invalid quality")
    if not SEGMENT_RE.match(segment):
        raise HTTPException(400, "Invalid segment")
    v = _get_video_or_404(db, video_id)
    if not v.hls_ready or not v.hls_path:
        raise HTTPException(404, "HLS not available")

    seg_path = Path(v.hls_path) / quality / segment
    if not seg_path.exists():
        raise HTTPException(404, "Segment not found")
    media_type = "video/mp2t" if segment.endswith(".ts") else "video/mp4"
    return FileResponse(seg_path, media_type=media_type)


@thumb_router.get("/{video_id}")
async def get_thumbnail(video_id: str, db: Session = Depends(get_db)):
    v = _get_video_or_404(db, video_id)
    if not v.thumbnail_path:
        raise HTTPException(404, "Thumbnail not found")
    path = Path(v.thumbnail_path)
    if not path.exists():
        raise HTTPException(404, "Thumbnail not found")
    return FileResponse(path, media_type="image/jpeg")
