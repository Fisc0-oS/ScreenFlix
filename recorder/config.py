"""Recorder settings persisted to ~/.screenflix/config.json."""
import json
from pathlib import Path

CONFIG_DIR = Path.home() / ".screenflix"
CONFIG_PATH = CONFIG_DIR / "config.json"

DEFAULTS = {
    "server_url": "http://localhost:8000",
    "admin_username": "",
    "admin_password": "",
    "resolution_preset": "Source",  # Source | 4K | 2K | 1080p
    "fps": 30,
    "encoder": "",  # empty = auto-detect on next probe
    "capture_cursor": True,
    "audio_enabled": True,
    "go_live": False,
    "stream_key": "",
    "rtmp_user": "",
    "rtmp_pass": "",
    "auto_upload": False,
    "delete_after_upload": False,
    "output_dir": str(Path.home() / "Videos" / "ScreenFlix"),
    "hotkey": "ctrl+r",
    "windows_capture_backend": "gdigrab",  # "gdigrab" (default) or "ddagrab" opt-in
}


class Config:
    def __init__(self) -> None:
        self._data = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        if CONFIG_PATH.exists():
            try:
                stored = json.loads(CONFIG_PATH.read_text())
                self._data.update(stored)
            except (json.JSONDecodeError, OSError):
                pass

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(self._data, indent=2))

    def get(self, key: str, default=None):
        if key in self._data:
            return self._data[key]
        if key in DEFAULTS:
            return DEFAULTS[key]
        return default

    def set(self, key: str, value) -> None:
        self._data[key] = value

    def as_dict(self) -> dict:
        return dict(self._data)


config = Config()
