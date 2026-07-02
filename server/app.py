from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .models import init_db
from .routes import stream, upload, videos

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    init_db()
    yield


app = FastAPI(title="ScreenFlix", lifespan=lifespan)

app.include_router(upload.router)
app.include_router(videos.router)
app.include_router(stream.router)
app.include_router(stream.thumb_router)

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/player/{video_id}")
async def player_page(video_id: str):
    return FileResponse(WEB_DIR / "player.html")


@app.get("/live/{key}")
async def live_page(key: str):
    return FileResponse(WEB_DIR / "live.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server.app:app", host="0.0.0.0", port=8000, reload=True)
