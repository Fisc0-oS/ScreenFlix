"""OS detection and hardware encoder probing."""
import os
import platform
import re
import shutil
import subprocess

# Preference order for the HEVC encoder auto-detection. Each entry is
# (encoder_name, availability_check). Checked top to bottom; the first
# available one wins.
_HEVC_CANDIDATES = [
    "hevc_videotoolbox",
    "hevc_nvenc",
    "hevc_amf",
    "hevc_qsv",
    "hevc_vaapi",
]
SOFTWARE_HEVC_ENCODER = "libx265"


def current_os() -> str:
    system = platform.system()
    if system == "Windows":
        return "windows"
    if system == "Darwin":
        return "macos"
    return "linux"


def is_wayland() -> bool:
    if current_os() != "linux":
        return False
    return (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    )


def default_x11_display() -> str:
    """The X11 $DISPLAY of the session we're actually running in - not
    necessarily ':0.0' (SSH X11 forwarding, multi-seat, Xvfb, etc. all use
    other display numbers)."""
    return os.environ.get("DISPLAY", ":0.0")


def find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def ffmpeg_version(ffmpeg_bin: str = "ffmpeg") -> str | None:
    try:
        out = subprocess.run(
            [ffmpeg_bin, "-version"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    first_line = out.stdout.splitlines()[0] if out.stdout else None
    return first_line


def list_encoders(ffmpeg_bin: str = "ffmpeg") -> set[str]:
    try:
        out = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()

    encoders = set()
    for line in out.stdout.splitlines():
        m = re.match(r"^\s*[VAS.][F.][S.][X.][B.][D.]\s+(\S+)\s", line)
        if m:
            encoders.add(m.group(1))
    return encoders


def has_nvidia_gpu() -> bool:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return False
    try:
        out = subprocess.run([nvidia_smi], capture_output=True, timeout=10)
        return out.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def has_vaapi_device() -> bool:
    return os.path.exists("/dev/dri/renderD128")


def _encoder_smoke_test(name: str, ffmpeg_bin: str) -> bool:
    """ffmpeg reports hardware encoders as available whenever it was *compiled*
    with support for them, even with no matching GPU/driver present (e.g.
    hevc_qsv shows up on machines with no Intel QuickSync hardware at all).
    The only reliable check is to actually run a throwaway 1-frame encode."""
    cmd = [
        ffmpeg_bin, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=black:s=64x64:d=1:r=1",
        "-frames:v", "1", "-c:v", name, "-f", "null", "-",
    ]
    if name == "hevc_vaapi":
        cmd = [
            ffmpeg_bin, "-hide_banner", "-loglevel", "error",
            "-vaapi_device", "/dev/dri/renderD128",
            "-f", "lavfi", "-i", "color=black:s=64x64:d=1:r=1",
            "-frames:v", "1", "-vf", "format=nv12,hwupload",
            "-c:v", name, "-f", "null", "-",
        ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=15)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _encoder_available(name: str, encoders: set[str], ffmpeg_bin: str) -> bool:
    if name not in encoders:
        return False
    if name == "hevc_videotoolbox" and current_os() != "macos":
        return False
    if name == "hevc_nvenc" and not has_nvidia_gpu():
        return False
    if name == "hevc_vaapi" and not has_vaapi_device():
        return False
    return _encoder_smoke_test(name, ffmpeg_bin)


def pick_hevc_encoder(ffmpeg_bin: str = "ffmpeg") -> str:
    """Best HEVC encoder available on this machine, falling back to software."""
    encoders = list_encoders(ffmpeg_bin)
    for candidate in _HEVC_CANDIDATES:
        if _encoder_available(candidate, encoders, ffmpeg_bin):
            return candidate
    return SOFTWARE_HEVC_ENCODER


def list_avfoundation_devices(ffmpeg_bin: str = "ffmpeg") -> dict[str, list[str]]:
    """macOS only: parse `ffmpeg -f avfoundation -list_devices true -i ""`."""
    try:
        out = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"video": [], "audio": []}

    video, audio = [], []
    section = None
    for line in out.stderr.splitlines():
        if "AVFoundation video devices" in line:
            section = "video"
            continue
        if "AVFoundation audio devices" in line:
            section = "audio"
            continue
        m = re.search(r"\[(\d+)\]\s+(.+)$", line)
        if m and section:
            (video if section == "video" else audio).append(f"[{m.group(1)}] {m.group(2)}")
    return {"video": video, "audio": audio}
