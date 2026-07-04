import httpx
from fastapi import APIRouter, Depends, Request

from ..auth import get_current_user
from ..config import settings
from ..models import User

router = APIRouter(prefix="/api/live", tags=["live"])


@router.get("")
async def list_live_streams(request: Request, user: User = Depends(get_current_user)):
    # Build the HLS URL from the host the client actually used to reach us
    # (the Host header), not a hardcoded/configured hostname - otherwise a
    # viewer on a different machine than PUBLIC_HOST gets a URL their
    # browser can't resolve (e.g. "localhost" pointing back at itself).
    client_host = request.url.hostname or settings.public_host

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
                "hls_url": f"http://{client_host}:{settings.public_hls_port}/{name}/index.m3u8",
                "reader_count": len(path.get("readers") or []),
                "start_time": path.get("readyTime"),
            }
        )
    return {"items": items}
