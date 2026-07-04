import shutil
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..auth import require_api_key
from ..models import Video, get_db

router = APIRouter(prefix="/api/videos", tags=["videos"])


class VideoUpdatePayload(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None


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
):
    q = db.query(Video).filter(Video.status == "ready")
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
async def get_video(video_id: str, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    return _serialize(v)


@router.get("/{video_id}/status")
async def get_video_status(video_id: str, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    return {"id": v.id, "status": v.status, "hls_ready": v.hls_ready}


@router.post("/{video_id}/view")
async def register_view(video_id: str, db: Session = Depends(get_db)):
    """Called once by the player when playback actually starts - not by the
    HLS/direct media routes themselves, which get hit repeatedly per segment
    and per seek/range request and would wildly overcount otherwise."""
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    v.view_count = (v.view_count or 0) + 1
    v.last_viewed_at = datetime.utcnow()
    db.commit()
    return {"view_count": v.view_count}


@router.patch("/{video_id}")
async def update_video(
    video_id: str,
    payload: VideoUpdatePayload,
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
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


@router.delete("/{video_id}")
async def delete_video(
    video_id: str,
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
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
