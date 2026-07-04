"""Environment-driven settings. No secrets are ever hardcoded here."""
import os
from pathlib import Path


class Settings:
    def __init__(self) -> None:
        self.api_key = os.environ.get("API_KEY", "")
        self.storage_root = Path(os.environ.get("STORAGE_ROOT", "/srv/videos"))
        self.mediamtx_api_url = os.environ.get("MEDIAMTX_API_URL", "http://mediamtx:9997")
        self.public_hls_port = int(os.environ.get("PUBLIC_HLS_PORT", "8888"))
        self.public_host = os.environ.get("PUBLIC_HOST", "localhost")
        self.rtmp_publish_user = os.environ.get("RTMP_PUBLISH_USER", "screenflix")
        self.rtmp_publish_pass = os.environ.get("RTMP_PUBLISH_PASS", "")
        self.hls_retention_days = int(os.environ.get("HLS_RETENTION_DAYS", "30"))

    @property
    def originals_dir(self) -> Path:
        return self.storage_root / "originals"

    @property
    def hls_dir(self) -> Path:
        return self.storage_root / "hls"

    @property
    def thumbnails_dir(self) -> Path:
        return self.storage_root / "thumbnails"

    @property
    def uploads_tmp_dir(self) -> Path:
        return self.storage_root / "uploads_tmp"

    @property
    def live_recordings_dir(self) -> Path:
        """Where MediaMTX writes recordings of live/ paths (mediamtx.yml's
        recordPath) - shared with the server via the same STORAGE_ROOT
        volume. Finished recordings are moved out of here into
        originals_dir by services/live_ingest.py."""
        return self.storage_root / "live_recordings"

    @property
    def db_path(self) -> Path:
        return self.storage_root / "db" / "videos.db"

    def ensure_dirs(self) -> None:
        for directory in (
            self.originals_dir,
            self.hls_dir,
            self.thumbnails_dir,
            self.uploads_tmp_dir,
            self.live_recordings_dir,
            self.db_path.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
