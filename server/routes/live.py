import httpx
from fastapi import APIRouter

from ..config import settings

router = APIRouter(prefix="/api/live", tags=["live"])


@router.get("")
async def list_live_streams():
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            resp = await client.get(f"{settings.mediamtx_api_url}/v3/paths/list")
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError:
            return {"items": []}

    items = []
    for path in data.get("items", []):
        name = path.get("name", "")
        if not name.startswith("live/") or not path.get("ready"):
            continue
        key = name[len("live/") :]
        items.append(
            {
                "key": key,
                "hls_url": f"http://{settings.public_host}:{settings.public_hls_port}/{name}/index.m3u8",
                "reader_count": len(path.get("readers") or []),
                "start_time": path.get("readyTime"),
            }
        )
    return {"items": items}
