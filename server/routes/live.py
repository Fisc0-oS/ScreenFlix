import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..auth import assert_live_stream_visible, get_current_user, get_live_visibility, require_admin
from ..config import settings
from ..models import LiveStream, User, get_db

router = APIRouter(prefix="/api/live", tags=["live"])

# Stream keys are chosen by whoever publishes over RTMP. This charset is only
# enforced here (the visibility toggle and the HLS proxy below) - not on the
# RTMP publish path itself - so a key can't be crafted into a path-traversal
# or SSRF-flavored request against MediaMTX's internal HLS server.
KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# LL-HLS's blocking playlist requests (?_HLS_msn=...&_HLS_part=...) legitimately
# hold the connection open for a couple of seconds waiting for the next part
# to be produced - this has to be generous enough not to cut that off early,
# unlike a typical short-lived proxy timeout.
_HLS_PROXY_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)
# Module-level and shared (not one-per-request) so the proxy reuses
# connections to MediaMTX instead of paying a new TCP handshake per segment.
# follow_redirects=True matters here: MediaMTX's HLS server 302s the first
# request to a path to "?cookieCheck=1" (a cookie-support probe) before
# actually serving the playlist - without this, the proxy would return that
# redirect's empty body as if it were the real response. httpx's client
# carries the resulting cookie in its own jar across subsequent requests
# from this same shared client, so only the very first request per path
# pays for the extra round trip.
_hls_proxy_client = httpx.AsyncClient(timeout=_HLS_PROXY_TIMEOUT, follow_redirects=True)


async def close_hls_proxy_client() -> None:
    await _hls_proxy_client.aclose()


def _is_safe_relative_path(path: str) -> bool:
    if not path or path.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


@router.get("")
async def list_live_streams(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Belt-and-suspenders alongside the HLS proxy's Cache-Control fix below:
    # this response's content depends on live server state (who's streaming,
    # what's visible to this role) and must never be served stale from cache.
    response.headers["Cache-Control"] = "no-store"
    is_admin = user.role == "admin"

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
        visibility = get_live_visibility(db, key)
        if not is_admin and visibility != "public":
            continue

        item = {
            # Relative and same-origin: this is now proxied through us, not
            # MediaMTX's HLS port directly, so there's no hostname to guess -
            # the browser resolves it against whatever origin served this page.
            "key": key,
            "hls_url": f"/api/live/{key}/hls/index.m3u8",
            "reader_count": len(path.get("readers") or []),
            "start_time": path.get("readyTime"),
        }
        if is_admin:
            item["visibility"] = visibility
        items.append(item)
    return {"items": items}


@router.get("/{key}")
async def get_live_stream_config(
    key: str,
    response: Response,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    if not KEY_RE.match(key):
        raise HTTPException(400, "Invalid stream key")
    return {"key": key, "visibility": get_live_visibility(db, key)}


@router.post("/{key}/publish")
async def publish_live_stream(key: str, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    if not KEY_RE.match(key):
        raise HTTPException(400, "Invalid stream key")
    row = db.get(LiveStream, key)
    if row:
        row.visibility = "public"
    else:
        db.add(LiveStream(key=key, visibility="public"))
    db.commit()
    return {"key": key, "visibility": "public"}


@router.post("/{key}/unpublish")
async def unpublish_live_stream(key: str, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    if not KEY_RE.match(key):
        raise HTTPException(400, "Invalid stream key")
    row = db.get(LiveStream, key)
    if row:
        row.visibility = "private"
    else:
        db.add(LiveStream(key=key, visibility="private"))
    db.commit()
    return {"key": key, "visibility": "private"}


@router.get("/{key}/hls/{path:path}")
async def proxy_live_hls(
    key: str,
    path: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Reverse-proxies MediaMTX's own HLS output (index.m3u8 plus the fMP4
    init/part/segment files it references) so every live media request goes
    through the same session+visibility check as everything else. MediaMTX's
    HLS port is not published to the host (see docker-compose.yml) - this
    proxy, reachable only from the server container, is the only path to it.
    """
    if not KEY_RE.match(key):
        raise HTTPException(400, "Invalid stream key")
    if not _is_safe_relative_path(path):
        raise HTTPException(400, "Invalid path")
    assert_live_stream_visible(db, key, user)

    upstream_url = f"{settings.mediamtx_hls_url}/live/{key}/{path}"
    upstream_request = _hls_proxy_client.build_request("GET", upstream_url, params=request.query_params)
    try:
        upstream_response = await _hls_proxy_client.send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Live media backend unreachable") from exc

    if upstream_response.status_code == 404:
        await upstream_response.aclose()
        raise HTTPException(404, "Stream not found")
    if upstream_response.status_code >= 400:
        status_code = upstream_response.status_code
        await upstream_response.aclose()
        raise HTTPException(status_code, "Live media backend error")

    media_type = upstream_response.headers.get("content-type", "application/octet-stream")
    # MediaMTX itself marks its playlists "private, no-cache" (segments/parts
    # are typically left cacheable, being content-addressed by session id and
    # sequence number). Forward whatever it says rather than dropping the
    # header and hoping the absence of Last-Modified/ETag on a
    # StreamingResponse is enough to stop a browser from caching a
    # visibility decision that can change from one request to the next -
    # that exact gap is what let a viewer's browser serve a stale cached
    # /live/{key} page after an admin unpublished it (see app.py).
    cache_control = upstream_response.headers.get("cache-control", "no-store")

    async def body_iter():
        # The client and this response are deliberately NOT closed via
        # `async with` above - that would close the upstream connection the
        # instant this function returns, before StreamingResponse ever reads
        # from the generator below. It's closed here instead, once the
        # response is actually fully drained (or the client disconnects).
        try:
            async for chunk in upstream_response.aiter_bytes():
                yield chunk
        finally:
            await upstream_response.aclose()

    return StreamingResponse(body_iter(), media_type=media_type, headers={"Cache-Control": cache_control})
