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
    def __init__(self, server_url: str, api_key: str):
        self.server_url = server_url.rstrip("/")
        self.api_key = api_key

    def _headers(self) -> dict:
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def _received_chunks(self, upload_id: str) -> set[int]:
        resp = requests.get(f"{self.server_url}/api/upload/{upload_id}/status", timeout=10)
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
            resp = requests.post(
                f"{self.server_url}/api/upload/init",
                headers=self._headers(),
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

                chunk_resp = requests.post(
                    f"{self.server_url}/api/upload/chunk",
                    headers=self._headers(),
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
        resp = requests.post(
            f"{self.server_url}/api/upload/finalize",
            headers=self._headers(),
            json={"upload_id": upload_id, "checksum": checksum},
            timeout=30,
        )
        _raise_for_error(resp)
        video_id = resp.json()["id"]
        _forget_upload(str(path))
        return video_id

    def wait_until_processed(self, video_id: str, poll_interval: float = 2.0, timeout: float = 600.0) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            resp = requests.get(f"{self.server_url}/api/videos/{video_id}/status", timeout=10)
            _raise_for_error(resp)
            status = resp.json()["status"]
            if status in ("ready", "error"):
                return status
            time.sleep(poll_interval)
        return "timeout"
