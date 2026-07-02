import shutil
from datetime import datetime, timedelta

from ..config import settings
from ..models import SessionLocal, Video


def purge_stale_hls() -> int:
    """Delete HLS renditions for videos unwatched in HLS_RETENTION_DAYS.

    "Unwatched" is measured from last_viewed_at, falling back to created_at
    for videos that were never viewed at all. Originals are untouched -
    /direct playback still works, and master.m3u8 requests trigger
    regeneration (see routes/stream.py).
    """
    cutoff = datetime.utcnow() - timedelta(days=settings.hls_retention_days)
    db = SessionLocal()
    purged = 0
    try:
        candidates = db.query(Video).filter(Video.hls_ready.is_(True)).all()
        for video in candidates:
            reference = video.last_viewed_at or video.created_at
            if reference and reference < cutoff:
                if video.hls_path:
                    shutil.rmtree(video.hls_path, ignore_errors=True)
                video.hls_ready = False
                purged += 1
        db.commit()
    finally:
        db.close()
    return purged
