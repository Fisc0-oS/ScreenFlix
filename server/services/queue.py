import asyncio
from dataclasses import dataclass


@dataclass(frozen=True)
class Job:
    video_id: str
    kind: str  # "full" | "hls_only"


class TranscodeQueue:
    """Bounds concurrent ffmpeg processes to a small worker pool.

    Each worker pulls a job and offloads the blocking ffmpeg/ffprobe calls to
    a thread via asyncio.to_thread, so the event loop stays responsive while
    at most `worker_count` transcodes run at once.
    """

    def __init__(self, worker_count: int = 2) -> None:
        self.worker_count = worker_count
        self._queue: asyncio.Queue[Job] = asyncio.Queue()
        self._workers: list[asyncio.Task] = []
        self._pending: set[tuple[str, str]] = set()

    def start(self) -> None:
        from .transcoder import process_video, regenerate_hls

        handlers = {"full": process_video, "hls_only": regenerate_hls}
        self._workers = [asyncio.create_task(self._worker(handlers)) for _ in range(self.worker_count)]

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        self._workers.clear()
        self._pending.clear()

    async def enqueue(self, video_id: str, kind: str = "full") -> None:
        key = (video_id, kind)
        if key in self._pending:
            return
        self._pending.add(key)
        await self._queue.put(Job(video_id, kind))

    async def _worker(self, handlers: dict) -> None:
        while True:
            job = await self._queue.get()
            try:
                await asyncio.to_thread(handlers[job.kind], job.video_id)
            except Exception as exc:  # noqa: BLE001 - keep the worker alive across bad jobs
                print(f"[queue] unhandled error processing {job.video_id} ({job.kind}): {exc}")
            finally:
                self._pending.discard((job.video_id, job.kind))
                self._queue.task_done()


transcode_queue = TranscodeQueue(worker_count=2)
