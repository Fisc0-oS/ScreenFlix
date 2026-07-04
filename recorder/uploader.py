"""Chunked upload client with resume support, mirroring web/js/upload.js."""
import hashlib
import json
import time
from pathlib import Path
from typing import Callable

import requests

from .config import CONFIG_DIR

CHUNK_SIZE = 5 * 1024 * 1024  # 5MB, matches the web client
STATE_PATH = CONFIG_DIR / "uploads.json"

ProgressCallback = Callable[[int, int, float], None]  # (chunk_index, total_chunks, mb_per_sec)


class UploadError(Exception):
    pass


def _load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text())
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_state(state: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2))


def _forget_upload(file_path: str) -> None:
    state = _load_state()
    if file_path in state:
        del state[file_path]
        _save_state(state)


def _raise_for_error(resp: requests.Response) -> None:
    if resp.ok:
        return
    detail = resp.text
    try:
        detail = resp.json().get("detail", detail)
    except ValueError:
        pass
    raise UploadError(f"HTTP {resp.status_code}: {detail}")


class Uploader:
    """Uploads are admin-only server-side, so this logs in as the admin
    (server_url/admin_username/admin_password from config.json) and reuses
    the resulting session cookie for every request - the same auth flow the
    web UI uses, not a separate service-credential backdoor."""

    def __init__(self, server_url: str, admin_username: str, admin_password: str):
        self.server_url = server_url.rstrip("/")
        self.admin_username = admin_username
        self.admin_password = admin_password
        self.session = requests.Session()
        self._logged_in = False

    def _ensure_login(self) -> None:
        if self._logged_in:
            return
        if not self.admin_username or not self.admin_password:
            raise UploadError("Admin username/password not configured (see config.json)")
        resp = self.session.post(
            f"{self.server_url}/api/auth/login",
            json={"username": self.admin_username, "password": self.admin_password},
            timeout=10,
        )
        _raise_for_error(resp)
        self._logged_in = True

    def _received_chunks(self, upload_id: str) -> set[int]:
        resp = self.session.get(f"{self.server_url}/api/upload/{upload_id}/status", timeout=10)
        if resp.status_code == 404:
            return set()
        _raise_for_error(resp)
        return set(resp.json().get("received_chunks", []))

    def upload(
        self,
        file_path: str,
        title: str,
        description: str = "",
        tags: str = "",
        progress_cb: ProgressCallback | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> str:
        """Uploads file_path via the chunked endpoints, resuming a prior
        attempt for the same path if one is recorded in uploads.json.
        Returns the resulting video id."""
        self._ensure_login()

        path = Path(file_path)
        total_size = path.stat().st_size
        total_chunks = max(1, (total_size + CHUNK_SIZE - 1) // CHUNK_SIZE)

        state = _load_state()
        entry = state.get(str(path))
        upload_id = entry.get("upload_id") if entry else None
        received: set[int] = set()

        if upload_id:
            try:
                received = self._received_chunks(upload_id)
            except UploadError:
                upload_id = None  # server forgot this upload_id; start fresh

        if not upload_id:
            resp = self.session.post(
                f"{self.server_url}/api/upload/init",
                json={
                    "filename": path.name,
                    "total_chunks": total_chunks,
                    "total_size": total_size,
                    "title": title,
                    "description": description,
                    "tags": tags,
                },
                timeout=10,
            )
            _raise_for_error(resp)
            upload_id = resp.json()["upload_id"]
            state[str(path)] = {"upload_id": upload_id}
            _save_state(state)

        md5 = hashlib.md5()
        start = time.monotonic()
        with open(path, "rb") as f:
            for chunk_index in range(total_chunks):
                data = f.read(CHUNK_SIZE)
                md5.update(data)  # hash every chunk, even already-uploaded ones, for a full-file checksum

                if cancel_check and cancel_check():
                    raise UploadError("Upload cancelled")

                if chunk_index in received:
                    continue

                chunk_resp = self.session.post(
                    f"{self.server_url}/api/upload/chunk",
                    data={"upload_id": upload_id, "chunk_index": chunk_index},
                    files={"file": (f"chunk_{chunk_index}", data)},
                    timeout=60,
                )
                _raise_for_error(chunk_resp)

                if progress_cb:
                    elapsed = max(time.monotonic() - start, 1e-6)
                    mb_per_sec = (chunk_index + 1) * CHUNK_SIZE / elapsed / (1024 * 1024)
                    progress_cb(chunk_index + 1, total_chunks, mb_per_sec)

        checksum = md5.hexdigest()
        resp = self.session.post(
            f"{self.server_url}/api/upload/finalize",
            json={"upload_id": upload_id, "checksum": checksum},
            timeout=30,
        )
        _raise_for_error(resp)
        video_id = resp.json()["id"]
        _forget_upload(str(path))
        return video_id

    def wait_until_processed(self, video_id: str, poll_interval: float = 2.0, timeout: float = 600.0) -> str:
        self._ensure_login()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            resp = self.session.get(f"{self.server_url}/api/videos/{video_id}/status", timeout=10)
            _raise_for_error(resp)
            status = resp.json()["status"]
            if status in ("ready", "error"):
                return status
            time.sleep(poll_interval)
        return "timeout"
