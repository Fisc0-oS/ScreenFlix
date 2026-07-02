import json
import subprocess
from pathlib import Path

from ..config import settings
from ..models import SessionLocal, Video
from .thumbnails import generate_thumbnail


def _parse_frame_rate(rate: str | None) -> float | None:
    """Parse ffprobe's "num/den" frame rate strings without eval()."""
    if not rate:
        return None
    if "/" in rate:
        num_s, den_s = rate.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
        except ValueError:
            return None
        return num / den if den else None
    try:
        return float(rate)
    except ValueError:
        return None


def probe_metadata(path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)

    fmt = data.get("format", {})
    video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)

    duration = float(fmt["duration"]) if fmt.get("duration") else None
    bitrate = int(fmt["bit_rate"]) if fmt.get("bit_rate") else None

    width = height = codec = None
    fps = None
    if video_stream:
        width = video_stream.get("width")
        height = video_stream.get("height")
        codec = video_stream.get("codec_name")
        rate = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
        fps = _parse_frame_rate(rate)

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "codec": codec,
        "bitrate": bitrate,
    }


def process_video(video_id: str) -> None:
    """Milestone 1: probe metadata + generate thumbnail, mark ready.

    The HLS ladder + transcode queue are added in Milestone 2; until then
    playback falls back to /direct and hls_ready stays False.
    """
    db = SessionLocal()
    try:
        video = db.get(Video, video_id)
        if not video:
            return
        try:
            meta = probe_metadata(Path(video.file_path))
            video.duration = meta["duration"]
            video.width = meta["width"]
            video.height = meta["height"]
            video.fps = meta["fps"]
            video.codec = meta["codec"]
            video.bitrate = meta["bitrate"]

            settings.thumbnails_dir.mkdir(parents=True, exist_ok=True)
            thumb_path = settings.thumbnails_dir / f"{video_id}.jpg"
            generate_thumbnail(Path(video.file_path), thumb_path, video.duration)
            video.thumbnail_path = str(thumb_path)

            video.status = "ready"
            db.commit()
        except Exception as exc:  # noqa: BLE001 - any ffmpeg/ffprobe failure marks the video errored
            video.status = "error"
            db.commit()
            print(f"[transcoder] processing failed for {video_id}: {exc}")
    finally:
        db.close()
