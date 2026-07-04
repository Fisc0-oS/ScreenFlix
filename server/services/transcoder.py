import json
import subprocess
from pathlib import Path

from ..config import settings
from ..models import SessionLocal, Video
from .thumbnails import generate_thumbnail

# Only two renditions to save disk - the original stays on disk and 4K
# playback goes through /direct instead of a third HLS variant.
HLS_VARIANTS = [
    {"name": "1080p", "height": 1080, "v_bitrate_kbps": 4500, "a_bitrate_kbps": 128},
    {"name": "480p", "height": 480, "v_bitrate_kbps": 900, "a_bitrate_kbps": 128},
]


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


def _even(n: int) -> int:
    return n - (n % 2)


def _scaled_dimensions(source_width: int, source_height: int, target_height: int) -> tuple[int, int]:
    """Mirror ffmpeg's `scale=-2:min(ih,target_height)` without upscaling."""
    height = _even(min(source_height, target_height))
    width = _even(round(source_width * height / source_height))
    return width, height


def _select_variants(source_height: int | None) -> list[dict]:
    if not source_height:
        return list(HLS_VARIANTS)
    selected = [v for v in HLS_VARIANTS if v["height"] <= source_height]
    return selected or [HLS_VARIANTS[-1]]  # never upscale, but always keep the smallest


def _encode_variant(
    input_path: Path, variant_dir: Path, variant: dict, source_width: int, source_height: int
) -> tuple[int, int]:
    variant_dir.mkdir(parents=True, exist_ok=True)
    width, height = _scaled_dimensions(source_width, source_height, variant["height"])
    v_bitrate = f"{variant['v_bitrate_kbps']}k"
    bufsize = f"{variant['v_bitrate_kbps'] * 2}k"

    cmd = [
        "ffmpeg", "-y", "-i", str(input_path),
        "-vf", f"scale=-2:{height}",
        "-c:v", "libx264", "-preset", "fast",
        "-b:v", v_bitrate, "-maxrate", v_bitrate, "-bufsize", bufsize,
        "-c:a", "aac", "-b:a", f"{variant['a_bitrate_kbps']}k",
        "-g", "48", "-sc_threshold", "0",
        "-hls_time", "6",
        "-hls_playlist_type", "vod",
        "-hls_list_size", "0",
        "-hls_segment_filename", str(variant_dir / "segment_%04d.ts"),
        str(variant_dir / "playlist.m3u8"),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return width, height


def _write_master_playlist(hls_dir: Path, variants: list[dict], dimensions: dict[str, tuple[int, int]]) -> None:
    lines = ["#EXTM3U", "#EXT-X-VERSION:3"]
    for variant in variants:
        width, height = dimensions[variant["name"]]
        bandwidth = (variant["v_bitrate_kbps"] + variant["a_bitrate_kbps"]) * 1000
        lines.append(f"#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},RESOLUTION={width}x{height}")
        lines.append(f"{variant['name']}/playlist.m3u8")
    (hls_dir / "master.m3u8").write_text("\n".join(lines) + "\n")


def generate_hls_ladder(input_path: Path, hls_dir: Path, source_width: int | None, source_height: int | None) -> None:
    if not source_width or not source_height:
        raise ValueError("cannot build an HLS ladder without known source dimensions")

    variants = _select_variants(source_height)
    hls_dir.mkdir(parents=True, exist_ok=True)
    dimensions = {
        variant["name"]: _encode_variant(input_path, hls_dir / variant["name"], variant, source_width, source_height)
        for variant in variants
    }
    _write_master_playlist(hls_dir, variants, dimensions)


def generate_hls_for_video(video: Video) -> None:
    hls_dir = settings.hls_dir / video.id
    generate_hls_ladder(Path(video.file_path), hls_dir, video.width, video.height)
    video.hls_path = str(hls_dir)
    video.hls_ready = True


def extract_metadata_and_thumbnail(video: Video) -> None:
    """Populates duration/dimensions/codec and generates the thumbnail for
    `video.file_path`. Raises on ffmpeg/ffprobe failure - callers decide how
    to react (both process_video and editor.process_edit mark status=error)."""
    meta = probe_metadata(Path(video.file_path))
    video.duration = meta["duration"]
    video.width = meta["width"]
    video.height = meta["height"]
    video.fps = meta["fps"]
    video.codec = meta["codec"]
    video.bitrate = meta["bitrate"]

    settings.thumbnails_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = settings.thumbnails_dir / f"{video.id}.jpg"
    generate_thumbnail(Path(video.file_path), thumb_path, video.duration)
    video.thumbnail_path = str(thumb_path)


def process_video(video_id: str, payload: dict | None = None) -> None:
    """Full pipeline for a freshly uploaded video: metadata, thumbnail, HLS ladder.

    Metadata/thumbnail failures mean the file itself is unusable -> status=error.
    An HLS failure is logged but non-fatal: the video stays status=ready and
    playback falls back to /direct (hls_ready stays False).
    """
    db = SessionLocal()
    try:
        video = db.get(Video, video_id)
        if not video:
            return

        try:
            extract_metadata_and_thumbnail(video)
            video.status = "ready"
            db.commit()
        except Exception as exc:  # noqa: BLE001 - any ffmpeg/ffprobe failure marks the video errored
            video.status = "error"
            db.commit()
            print(f"[transcoder] processing failed for {video_id}: {exc}")
            return

        try:
            generate_hls_for_video(video)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            print(f"[transcoder] HLS generation failed for {video_id}: {exc}")
    finally:
        db.close()


def regenerate_hls(video_id: str, payload: dict | None = None) -> None:
    """Rebuild HLS for a video whose renditions were purged by retention."""
    db = SessionLocal()
    try:
        video = db.get(Video, video_id)
        if not video:
            return
        try:
            generate_hls_for_video(video)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            print(f"[transcoder] HLS regeneration failed for {video_id}: {exc}")
    finally:
        db.close()
