import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .auth import seed_admin
from .config import settings
from .models import SessionLocal, init_db
from .routes import auth, live, stream, upload, users, videos
from .services.cleanup import purge_stale_hls
from .services.live_ingest import ingest_finished_live_recordings
from .services.queue import transcode_queue

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

RETENTION_INTERVAL_SECONDS = 24 * 3600
LIVE_INGEST_INTERVAL_SECONDS = 30


async def _retention_loop() -> None:
    while True:
        try:
            purged = await asyncio.to_thread(purge_stale_hls)
            if purged:
                print(f"[retention] purged HLS for {purged} video(s)")
        except Exception as exc:  # noqa: BLE001 - keep the loop alive across errors
            print(f"[retention] error: {exc}")
        await asyncio.sleep(RETENTION_INTERVAL_SECONDS)


async def _live_ingest_loop() -> None:
    while True:
        try:
            video_ids = await ingest_finished_live_recordings()
            for video_id in video_ids:
                await transcode_queue.enqueue(video_id)
        except Exception as exc:  # noqa: BLE001 - keep the loop alive across errors
            print(f"[live-ingest] error: {exc}")
        await asyncio.sleep(LIVE_INGEST_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    init_db()
    db = SessionLocal()
    try:
        seed_admin(db)
    finally:
        db.close()
    transcode_queue.start()
    retention_task = asyncio.create_task(_retention_loop())
    live_ingest_task = asyncio.create_task(_live_ingest_loop())
    try:
        yield
    finally:
        retention_task.cancel()
        live_ingest_task.cancel()
        await transcode_queue.stop()


app = FastAPI(title="ScreenFlix", lifespan=lifespan)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(upload.router)
app.include_router(videos.router)
app.include_router(stream.router)
app.include_router(stream.thumb_router)
app.include_router(live.router)

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/login")
async def login_page():
    return FileResponse(WEB_DIR / "login.html")


@app.get("/users")
async def users_page():
    return FileResponse(WEB_DIR / "users.html")


@app.get("/upload")
async def upload_page():
    return FileResponse(WEB_DIR / "upload.html")


@app.get("/player/{video_id}")
async def player_page(video_id: str):
    return FileResponse(WEB_DIR / "player.html")


@app.get("/live/{key}")
async def live_page(key: str):
    return FileResponse(WEB_DIR / "live.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server.app:app", host="0.0.0.0", port=8000, reload=True)
