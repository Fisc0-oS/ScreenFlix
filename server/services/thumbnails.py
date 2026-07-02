import subprocess
from pathlib import Path


def generate_thumbnail(input_path: Path, output_path: Path, duration: float | None) -> None:
    timestamp = 5.0 if duration and duration > 5 else 0.0
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(timestamp),
        "-i", str(input_path),
        "-frames:v", "1",
        "-vf", "scale=480:-2",
        str(output_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
