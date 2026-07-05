"""Environment-driven settings. No secrets are ever hardcoded here."""
import os
from pathlib import Path


class Settings:
    def __init__(self) -> None:
        self.storage_root = Path(os.environ.get("STORAGE_ROOT", "/srv/videos"))
        self.mediamtx_api_url = os.environ.get("MEDIAMTX_API_URL", "http://mediamtx:9997")
        # Internal-only URL for MediaMTX's HLS output - server/routes/live.py
        # proxies through this rather than clients hitting MediaMTX's HLS
        # port directly, so live media requests go through the same
        # session/visibility check as everything else. Not published to the
        # host (see docker-compose.yml) for the same reason the admin API on
        # MEDIAMTX_API_URL isn't.
        self.mediamtx_hls_url = os.environ.get("MEDIAMTX_HLS_URL", "http://mediamtx:8888")
        self.rtmp_publish_user = os.environ.get("RTMP_PUBLISH_USER", "screenflix")
        self.rtmp_publish_pass = os.environ.get("RTMP_PUBLISH_PASS", "")
        self.hls_retention_days = int(os.environ.get("HLS_RETENTION_DAYS", "30"))

        # First-run admin seed (see server/auth.py::seed_admin). Only used
        # when no admin account exists yet in the DB - ignored afterwards, so
        # leaving these in .env does not reset the password on every restart.
        self.admin_username = os.environ.get("ADMIN_USERNAME", "")
        self.admin_password = os.environ.get("ADMIN_PASSWORD", "")

        self.session_cookie_name = "screenflix_session"
        self.session_lifetime_days = int(os.environ.get("SESSION_LIFETIME_DAYS", "14"))
        # Browsers drop `Secure` cookies over plain HTTP, and this app's
        # documented default deployment is plain HTTP on a trusted LAN - so
        # this defaults to False to keep login working out of the box.
        # Set COOKIE_SECURE=true once you put TLS in front (reverse proxy).
        self.cookie_secure = os.environ.get("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")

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
