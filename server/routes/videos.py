import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..auth import get_current_user, get_visible_video, require_admin
from ..config import settings
from ..models import User, Video, get_db
from ..services.queue import transcode_queue

router = APIRouter(prefix="/api/videos", tags=["videos"])

# Below this, a trim/cut result is treated as "no video left" rather than a
# real (if tiny) clip.
MIN_EDIT_RESULT_SECONDS = 0.2


class VideoUpdatePayload(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class EditPayload(BaseModel):
    mode: Literal["trim", "cut"]
    start: float | None = None
    end: float | None = None
    ranges: list[tuple[float, float]] | None = None
    title: str | None = None


def _clamp_and_merge_ranges(raw_ranges: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    cleaned = []
    for a, b in raw_ranges:
        start, end = min(a, b), max(a, b)
        start = max(0.0, start)
        end = min(duration, end)
        if end - start > 1e-6:
            cleaned.append((start, end))
    cleaned.sort(key=lambda r: r[0])

    merged: list[list[float]] = []
    for start, end in cleaned:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged]


def _complement(ranges: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    """The parts of [0, duration] NOT covered by `ranges` (which must already
    be sorted and non-overlapping)."""
    keep = []
    cursor = 0.0
    for start, end in ranges:
        if start > cursor:
            keep.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < duration:
        keep.append((cursor, duration))
    return keep


def _serialize(v: Video) -> dict:
    return {
        "id": v.id,
        "title": v.title,
        "description": v.description,
        "tags": [t for t in (v.tags or "").split(",") if t],
        "original_filename": v.original_filename,
        "file_size": v.file_size,
        "duration": v.duration,
        "width": v.width,
        "height": v.height,
        "fps": v.fps,
        "codec": v.codec,
        "bitrate": v.bitrate,
        "hls_ready": v.hls_ready,
        "status": v.status,
        "visibility": v.visibility,
        "view_count": v.view_count,
        "last_viewed_at": v.last_viewed_at.isoformat() if v.last_viewed_at else None,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "updated_at": v.updated_at.isoformat() if v.updated_at else None,
    }


@router.get("")
async def list_videos(
    page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=100),
    search: str | None = None,
    tag: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = db.query(Video).filter(Video.status == "ready")
    if user.role != "admin":
        q = q.filter(Video.visibility == "public")
    if search:
        like = f"%{search}%"
        q = q.filter(or_(Video.title.ilike(like), Video.description.ilike(like), Video.tags.ilike(like)))
    if tag:
        q = q.filter(Video.tags.ilike(f"%{tag}%"))

    total = q.count()
    items = (
        q.order_by(Video.created_at.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return {
        "page": page,
        "limit": limit,
        "total": total,
        "items": [_serialize(v) for v in items],
    }


@router.get("/{video_id}")
async def get_video(video_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = get_visible_video(db, video_id, user)
    return _serialize(v)


@router.get("/{video_id}/status")
async def get_video_status(video_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = get_visible_video(db, video_id, user)
    return {"id": v.id, "status": v.status, "hls_ready": v.hls_ready}


@router.post("/{video_id}/view")
async def register_view(video_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Called once by the player when playback actually starts - not by the
    HLS/direct media routes themselves, which get hit repeatedly per segment
    and per seek/range request and would wildly overcount otherwise."""
    v = get_visible_video(db, video_id, user)
    v.view_count = (v.view_count or 0) + 1
    v.last_viewed_at = datetime.utcnow()
    db.commit()
    return {"view_count": v.view_count}


@router.patch("/{video_id}")
async def update_video(
    video_id: str,
    payload: VideoUpdatePayload,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")

    if payload.title is not None:
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "Title cannot be empty")
        v.title = title
    if payload.description is not None:
        v.description = payload.description
    if payload.tags is not None:
        v.tags = ",".join(t.strip() for t in payload.tags if t.strip())

    db.commit()
    db.refresh(v)
    return _serialize(v)


@router.post("/{video_id}/edit")
async def edit_video(
    video_id: str,
    payload: EditPayload,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """Trims or cuts `video_id` into a brand-new Video row; the source is
    never modified. The actual ffmpeg work happens in the transcode queue
    (services/editor.py) so it can't fork unbounded ffmpeg processes."""
    source = db.get(Video, video_id)
    if not source:
        raise HTTPException(404, "Video not found")
    if source.status != "ready" or not source.file_path or not Path(source.file_path).exists():
        raise HTTPException(409, "Source video isn't ready to edit")
    if not source.duration or source.duration <= 0:
        raise HTTPException(422, "Source video has no known duration")

    duration = source.duration

    if payload.mode == "trim":
        if payload.start is None or payload.end is None:
            raise HTTPException(422, "Trim requires both start and end")
        keep_ranges = _clamp_and_merge_ranges([(payload.start, payload.end)], duration)
        if not keep_ranges:
            raise HTTPException(422, "Trim range is empty or out of bounds")
    else:
        if not payload.ranges:
            raise HTTPException(422, "Cut requires at least one range")
        cut_ranges = _clamp_and_merge_ranges(payload.ranges, duration)
        keep_ranges = _complement(cut_ranges, duration)
        if not keep_ranges:
            raise HTTPException(422, "Cut removes the entire video")

    total_kept = sum(end - start for start, end in keep_ranges)
    if total_kept < MIN_EDIT_RESULT_SECONDS:
        raise HTTPException(422, "Result would be zero-length")

    new_id = str(uuid.uuid4())
    dest = settings.originals_dir / f"{new_id}.mp4"
    title = (payload.title or "").strip() or f"{source.title} (edited)"

    new_video = Video(
        id=new_id,
        title=title,
        description=source.description,
        tags=source.tags,
        original_filename=source.original_filename,
        file_path=str(dest),
        file_size=0,
        status="processing",
        visibility="private",
    )
    db.add(new_video)
    db.commit()

    await transcode_queue.enqueue(
        new_id,
        kind="edit",
        payload={"source_path": source.file_path, "keep_ranges": keep_ranges},
    )

    return {"id": new_id, "status": new_video.status}


@router.delete("/{video_id}")
async def delete_video(
    video_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")

    if v.file_path:
        Path(v.file_path).unlink(missing_ok=True)
    if v.hls_path:
        shutil.rmtree(v.hls_path, ignore_errors=True)
    if v.thumbnail_path:
        Path(v.thumbnail_path).unlink(missing_ok=True)

    db.delete(v)
    db.commit()
    return {"deleted": video_id}


@router.post("/{video_id}/publish")
async def publish_video(video_id: str, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    if v.status != "ready":
        raise HTTPException(409, "Only a fully processed video can be published")
    v.visibility = "public"
    db.commit()
    db.refresh(v)
    return _serialize(v)


@router.post("/{video_id}/unpublish")
async def unpublish_video(video_id: str, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    v.visibility = "private"
    db.commit()
    db.refresh(v)
    return _serialize(v)
