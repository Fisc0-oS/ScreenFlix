import subprocess
import tempfile
from pathlib import Path

from ..models import SessionLocal, Video
from .transcoder import extract_metadata_and_thumbnail, generate_hls_for_video, probe_metadata

# A stream-copy trim can only cut on keyframes, so its output duration may
# drift from the requested one by up to a GOP length. If it drifts by more
# than this, the cut wasn't accurate enough and we re-encode instead.
COPY_ACCURACY_TOLERANCE_SECONDS = 0.75


def _copy_trim(input_path: Path, start: float, duration: float, output_path: Path) -> bool:
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}", "-i", str(input_path), "-t", f"{duration:.3f}",
        "-c", "copy", "-avoid_negative_ts", "make_zero",
        str(output_path),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except subprocess.CalledProcessError:
        output_path.unlink(missing_ok=True)
        return False

    meta = probe_metadata(output_path)
    actual = meta["duration"]
    if actual is None or abs(actual - duration) > COPY_ACCURACY_TOLERANCE_SECONDS:
        output_path.unlink(missing_ok=True)
        return False
    return True


def _reencode_trim(input_path: Path, start: float, duration: float, output_path: Path) -> None:
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}", "-i", str(input_path), "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(output_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def extract_segment(input_path: Path, start: float, end: float, output_path: Path) -> None:
    """Cuts [start, end) out of input_path into output_path.

    Tries a fast stream-copy trim first; -c copy can only cut on keyframes,
    so if the result's duration drifted too far from what was requested it
    re-encodes instead, trading speed for frame accuracy.
    """
    duration = end - start
    if _copy_trim(input_path, start, duration, output_path):
        return
    _reencode_trim(input_path, start, duration, output_path)


def _concat(segment_paths: list[Path], output_path: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        for p in segment_paths:
            escaped = str(p).replace("'", "'\\''")
            f.write(f"file '{escaped}'\n")
        list_path = Path(f.name)
    try:
        cmd = [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_path),
            "-c", "copy",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
    finally:
        list_path.unlink(missing_ok=True)


def build_edit(source_path: Path, output_path: Path, keep_ranges: list[tuple[float, float]]) -> None:
    """keep_ranges must already be sorted, non-overlapping, and clamped to
    the source's duration (server/routes/videos.py does this validation
    before a job is ever enqueued)."""
    if len(keep_ranges) == 1:
        start, end = keep_ranges[0]
        extract_segment(source_path, start, end, output_path)
        return

    with tempfile.TemporaryDirectory(prefix="screenflix-edit-") as tmp:
        tmp_dir = Path(tmp)
        segments = []
        for i, (start, end) in enumerate(keep_ranges):
            seg_path = tmp_dir / f"seg_{i:03d}.mp4"
            extract_segment(source_path, start, end, seg_path)
            segments.append(seg_path)
        _concat(segments, output_path)


def process_edit(video_id: str, payload: dict | None) -> None:
    """Runs a trim/cut job for a Video row created by POST /api/videos/{id}/edit.

    Unlike a normal upload, the output file doesn't exist yet when this
    starts - `payload` (passed straight through the in-memory queue, see
    services/queue.py) carries the source path and the ranges to keep.
    """
    db = SessionLocal()
    try:
        video = db.get(Video, video_id)
        if not video or not payload:
            return

        source_path = Path(payload["source_path"])
        keep_ranges = [(float(s), float(e)) for s, e in payload["keep_ranges"]]
        output_path = Path(video.file_path)

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            build_edit(source_path, output_path, keep_ranges)

            video.file_size = output_path.stat().st_size
            extract_metadata_and_thumbnail(video)
            video.status = "ready"
            db.commit()
        except Exception as exc:  # noqa: BLE001 - any ffmpeg/ffprobe failure marks the video errored
            video.status = "error"
            db.commit()
            print(f"[editor] edit job failed for {video_id}: {exc}")
            return

        try:
            generate_hls_for_video(video)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            print(f"[editor] HLS generation failed for {video_id}: {exc}")
    finally:
        db.close()
