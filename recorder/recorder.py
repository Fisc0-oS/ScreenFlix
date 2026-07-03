"""FFmpeg screen-capture process management: local recording and Go Live (tee)."""
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from . import platform_utils

RESOLUTION_TARGET_WIDTH = {
    "4K": 3840,
    "2K": 2560,
    "1080p": 1920,
}

STOP_GRACE_SECONDS = 5.0


@dataclass
class RecordSettings:
    output_path: str
    encoder: str = "libx265"
    resolution_preset: str = "Source"  # Source | 4K | 2K | 1080p
    fps: int = 30
    capture_cursor: bool = True
    audio_enabled: bool = True
    go_live: bool = False
    rtmp_url: str = ""  # e.g. rtmp://host:1935/live/{key}?user=...&pass=...
    # Linux/X11-only
    display: str = ":0.0"
    audio_device: str = "default"
    # macOS-only (avfoundation device indices, e.g. "1" and "0")
    video_device_index: str = "1"
    audio_device_index: str = "0"
    # Windows-only: "gdigrab" (default - works everywhere, no GPU driver
    # dependency) or "ddagrab" (Desktop Duplication - handles 4K@60 better,
    # but needs a recent enough GPU driver to downconvert its D3D11 hardware
    # frames; fails outright on older drivers with "Function not
    # implemented" rather than degrading gracefully, so it's opt-in, not
    # auto-detected).
    windows_capture_backend: str = "gdigrab"


def _scale_filter(preset: str) -> str | None:
    width = RESOLUTION_TARGET_WIDTH.get(preset)
    if width is None:
        return None
    return f"scale='min({width},iw)':-2"


def _hevc_quality_args(encoder: str, stream_idx: int = 0) -> list[str]:
    """Per-encoder rate-control flags; each hardware encoder has different knobs.

    Every flag is bound to `v:{stream_idx}` (ffmpeg's per-output-stream
    specifier). Without it, an option like `-tag:v hvc1` applies to *all*
    output video streams - fatal in Go Live mode, where output stream 1 is
    the H.264 RTMP branch and tagging it `hvc1` makes the FLV muxer reject it.
    """
    v = f"v:{stream_idx}"
    if encoder == "libx265":
        return [f"-crf:{v}", "28", f"-preset:{v}", "medium", f"-tag:{v}", "hvc1"]
    if encoder == "hevc_nvenc":
        return [f"-preset:{v}", "p4", f"-rc:{v}", "vbr", f"-cq:{v}", "28", f"-tag:{v}", "hvc1"]
    if encoder == "hevc_qsv":
        return [f"-global_quality:{v}", "28", f"-tag:{v}", "hvc1"]
    if encoder == "hevc_amf":
        return [f"-rc:{v}", "cqp", f"-qp_i:{v}", "28", f"-qp_p:{v}", "28", f"-tag:{v}", "hvc1"]
    if encoder == "hevc_vaapi":
        return [f"-qp:{v}", "28", f"-tag:{v}", "hvc1"]
    if encoder == "hevc_videotoolbox":
        return [f"-q:{v}", "65", f"-tag:{v}", "hvc1"]
    return [f"-crf:{v}", "28", f"-preset:{v}", "medium", f"-tag:{v}", "hvc1"]


def _capture_input_args(settings: RecordSettings, os_name: str) -> list[str]:
    if os_name == "windows":
        draw_mouse = 1 if settings.capture_cursor else 0
        if settings.windows_capture_backend == "ddagrab":
            # ddagrab (Desktop Duplication) hands back frames as a D3D11
            # hardware surface, not normal system-memory frames. With no
            # explicit filter (local recording at the "Source" preset)
            # ffmpeg auto-inserts the hw->sw conversion for you, but a
            # `-filter_complex` graph (Go Live's split into local+RTMP
            # branches) does NOT get that automatic conversion - `split`
            # chokes on hardware frames and ffmpeg exits immediately during
            # graph configuration. Converting right here in the lavfi source
            # description makes both paths see plain frames - but on GPUs
            # with an older driver, ddagrab can't do that hw->sw conversion
            # at all ("Function not implemented") and this whole backend is
            # a dead end regardless of filtergraph shape; use gdigrab then.
            video = ["-f", "lavfi", "-i", f"ddagrab=draw_mouse={draw_mouse},hwdownload,format=bgra"]
        else:
            # gdigrab (GDI screen capture): always plain system-memory BGRA
            # frames, no GPU/driver dependency, works identically in simple
            # and complex filtergraphs. Slower and capped below 4K@60 vs. a
            # working ddagrab, but it's the reliable default.
            video = ["-f", "gdigrab", "-framerate", str(settings.fps), "-draw_mouse", str(draw_mouse), "-i", "desktop"]
        if settings.audio_enabled:
            return video + ["-f", "dshow", "-i", "audio=virtual-audio-capturer"]
        return video

    if os_name == "macos":
        draw_cursor = "1" if settings.capture_cursor else "0"
        av_input = f"{settings.video_device_index}:{settings.audio_device_index if settings.audio_enabled else ''}"
        return [
            "-f", "avfoundation",
            "-capture_cursor", draw_cursor,
            "-framerate", str(settings.fps),
            "-i", av_input,
        ]

    # linux / X11
    video = [
        "-f", "x11grab",
        "-framerate", str(settings.fps),
        "-draw_mouse", "1" if settings.capture_cursor else "0",
        "-i", settings.display,
    ]
    if settings.audio_enabled:
        return video + ["-f", "pulse", "-i", settings.audio_device]
    return video


def build_local_command(settings: RecordSettings, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Local-only recording: HEVC MP4, faststart, keyframe every 2s."""
    os_name = platform_utils.current_os()
    cmd = [ffmpeg_bin, "-y", *_capture_input_args(settings, os_name)]

    scale = _scale_filter(settings.resolution_preset)
    if scale:
        cmd += ["-vf", scale]

    cmd += ["-c:v", settings.encoder, *_hevc_quality_args(settings.encoder)]
    cmd += ["-g", str(settings.fps * 2), "-pix_fmt", "yuv420p"]
    if settings.audio_enabled:
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    cmd += ["-movflags", "+faststart", settings.output_path]
    return cmd


def build_go_live_command(settings: RecordSettings, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Single process, two independently mapped+encoded outputs: the full-res
    local HEVC file, and a 1080p H.264 4500k RTMP push.

    The spec's first choice was the `-f tee` muxer, but that proved fragile in
    testing: with `-use_fifo 1` (tee's default since ffmpeg 4.x), the RTMP
    slave silently never received its H.264 config packet (MediaMTX logged
    "unable to parse H264 config: EOF" and the path never went ready) even
    though the local MP4 branch wrote out fine. Two plain mapped outputs in
    one ffmpeg invocation - the spec's documented fallback - don't share that
    async fifo layer and were verified end-to-end against a real MediaMTX
    instance (see project memory / commit message for the repro)."""
    os_name = platform_utils.current_os()
    cmd = [ffmpeg_bin, "-y", *_capture_input_args(settings, os_name)]

    # vfull keeps settings.resolution_preset (never upscaled); v1080 is always
    # capped to 1080p for the RTMP branch regardless of the local setting.
    local_scale = _scale_filter(settings.resolution_preset)
    filter_parts = ["[0:v]split=2[vfull][vraw]"]
    if local_scale:
        filter_parts.append(f"[vfull]{local_scale}[vfull_s]")
        vfull_label = "[vfull_s]"
    else:
        vfull_label = "[vfull]"
    filter_parts.append(f"[vraw]{_scale_filter('1080p')}[v1080]")
    cmd += ["-filter_complex", ";".join(filter_parts)]

    # Output 1: local HEVC file, full (capped) resolution.
    cmd += ["-map", vfull_label, "-c:v", settings.encoder, *_hevc_quality_args(settings.encoder)]
    if settings.audio_enabled:
        cmd += ["-map", "1:a", "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-g", str(settings.fps * 2), "-pix_fmt", "yuv420p", "-movflags", "+faststart", settings.output_path]

    # Output 2: RTMP push, 1080p H.264 veryfast 4500k as FLV.
    cmd += ["-map", "[v1080]", "-c:v", "libx264", "-preset", "veryfast", "-b:v", "4500k", "-pix_fmt", "yuv420p"]
    if settings.audio_enabled:
        cmd += ["-map", "1:a", "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-g", str(settings.fps * 2), "-f", "flv", settings.rtmp_url]

    return cmd


def build_command(settings: RecordSettings, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    if settings.go_live:
        return build_go_live_command(settings, ffmpeg_bin)
    return build_local_command(settings, ffmpeg_bin)


class Recorder:
    """Owns the ffmpeg subprocess for a single recording session."""

    def __init__(self, settings: RecordSettings, ffmpeg_bin: str = "ffmpeg"):
        self.settings = settings
        self.ffmpeg_bin = ffmpeg_bin
        self._proc: subprocess.Popen | None = None
        self._start_ts: float | None = None
        self._log_file = None

    @property
    def is_recording(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def returncode(self) -> int | None:
        return self._proc.returncode if self._proc else None

    @property
    def elapsed_seconds(self) -> float:
        if self._start_ts is None:
            return 0.0
        return time.monotonic() - self._start_ts

    def command_str(self) -> str:
        return " ".join(shlex.quote(part) for part in build_command(self.settings, self.ffmpeg_bin))

    def close(self) -> None:
        """Releases the log file handle without touching a still-running
        process; use this (not stop()) after detecting the process already
        exited on its own."""
        if self._log_file:
            self._log_file.close()
            self._log_file = None

    def start(self) -> None:
        if self.is_recording:
            return
        cmd = build_command(self.settings, self.ffmpeg_bin)
        # ffmpeg's progress/diagnostic output goes to a log file, not a PIPE:
        # nothing reads a stdout/stderr PIPE during a long recording, so the
        # OS pipe buffer eventually fills and ffmpeg blocks on write() -
        # silently freezing the capture.
        log_path = Path(self.settings.output_path).with_suffix(".log")
        self._log_file = open(log_path, "wb")
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
        )
        self._start_ts = time.monotonic()

    def stop(self) -> None:
        """Graceful stop: send 'q' to ffmpeg's stdin so it finalizes the file,
        then escalate to terminate/kill if it doesn't exit in time."""
        if self._proc is None:
            return
        proc = self._proc
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.write(b"q")
                proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

        try:
            proc.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=STOP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

        self._proc = None
        self._start_ts = None
        if self._log_file:
            self._log_file.close()
            self._log_file = None
