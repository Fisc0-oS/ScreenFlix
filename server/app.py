import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from .auth import assert_live_stream_visible, get_current_user, seed_admin
from .config import settings
from .models import SessionLocal, User, get_db, init_db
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
        await live.close_hls_proxy_client()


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
async def live_page(key: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # Unlike /player/{id} (always served, visibility enforced only by the
    # data API), the live page itself is gated: a private stream's page
    # 404s for a viewer, not just its data - a shared /live/{key} link for a
    # stream that was never public shouldn't even reveal a page exists.
    assert_live_stream_visible(db, key, user)
    # No-store is required, not just nice-to-have: FileResponse otherwise
    # sends Last-Modified/ETag with no Cache-Control, and browsers apply
    # heuristic caching to that - a viewer who loaded this page while the
    # stream was public would keep getting the cached 200 straight from
    # disk cache (no request even reaching the server) after an admin
    # unpublishes it, defeating the check above entirely.
    return FileResponse(WEB_DIR / "live.html", headers={"Cache-Control": "no-store"})


@app.exception_handler(StarletteHTTPException)
async def not_found_page_handler(request: Request, exc: StarletteHTTPException):
    """A 404 on any page route (an unmatched path, or a page-level check
    like /live/{key}'s visibility gate) is a real browser navigation, not an
    API call - serving it the same {"detail": ...} JSON blob API routes use
    would be a broken-looking page for a human. /api/* keeps the plain JSON
    body every existing client (this app's own JS, the recorder, curl-based
    tooling) already depends on; every other 404 gets the styled page."""
    if exc.status_code == 404 and not request.url.path.startswith("/api/"):
        return FileResponse(WEB_DIR / "404.html", status_code=404)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server.app:app", host="0.0.0.0", port=8000, reload=True)
