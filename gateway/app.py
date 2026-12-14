"""FastAPI reverse-proxy gateway serving the branded Trailytics observability UI."""

from __future__ import annotations

import os

# Disable Trailytics SDK tracing inside the UI gateway process so HTTP proxy routes never self-trace.
os.environ.setdefault("TRAILYTICS_DISABLE_TRACING", "1")

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
import httpx
import websockets

from gateway.injector import inject_branding
from trailytics.config import get_config

_STATIC_DIR = Path(__file__).resolve().parent / "static"

_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-encoding",
    "content-length",
}

_STATIC_MEDIA_TYPES = {
    ".svg": "image/svg+xml",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
}


def _build_upstream_headers(request: Request) -> dict[str, str]:
    """Copy request headers for upstream forwarding while forcing identity encoding."""
    headers: dict[str, str] = {}
    for key, value in request.headers.items():
        lower = key.lower()
        if lower in _HOP_BY_HOP_HEADERS or lower in {"host", "accept-encoding"}:
            continue
        headers[key] = value
    headers["accept-encoding"] = "identity"
    return headers


def _rewrite_response_headers(
    upstream_headers: httpx.Headers,
    upstream_base: str,
    request: Request,
) -> dict[str, str]:
    """Strip hop-by-hop headers and rewrite upstream redirect Locations to the gateway origin."""
    parsed_upstream = urlparse(upstream_base)
    upstream_netloc = parsed_upstream.netloc
    gateway_origin = str(request.base_url).rstrip("/")
    gateway_parsed = urlparse(gateway_origin)

    headers: dict[str, str] = {}
    for key, value in upstream_headers.items():
        lower = key.lower()
        if lower in _HOP_BY_HOP_HEADERS:
            continue
        if lower == "location":
            for scheme in ("http", "https"):
                src_origin = f"{scheme}://{upstream_netloc}"
                if value.startswith(src_origin):
                    value = f"{gateway_parsed.scheme}://{gateway_parsed.netloc}{value[len(src_origin):]}"
                    break
        headers[key] = value
    return headers


def _to_ws_url(http_base: str, full_path: str, query_string: str) -> str:
    """Convert an HTTP collector URL + path/query into a ws:// or wss:// upstream URL."""
    parsed = urlparse(http_base)
    ws_scheme = "wss" if parsed.scheme == "https" else "ws"
    path = f"/{full_path.lstrip('/')}" if full_path else "/"
    suffix = f"?{query_string}" if query_string else ""
    return f"{ws_scheme}://{parsed.netloc}{path}{suffix}"


def create_app() -> FastAPI:
    """Construct and configure the Trailytics FastAPI gateway application."""
    cfg = get_config()
    upstream_base = cfg.endpoint.rstrip("/")

    @asynccontextmanager
    async def _lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        async with httpx.AsyncClient(
            base_url=upstream_base,
            follow_redirects=False,
            timeout=httpx.Timeout(60.0, connect=5.0),
        ) as client:
            fastapi_app.state.http_client = client
            yield

    gateway_app = FastAPI(
        title="Trailytics Gateway",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
    )

    @gateway_app.get("/_trailytics/{filename:path}")
    async def serve_static(filename: str) -> FileResponse:
        """Serve Trailytics branding assets from gateway/static/."""
        target = (_STATIC_DIR / filename).resolve()
        if not str(target).startswith(str(_STATIC_DIR.resolve())) or not target.is_file():
            raise HTTPException(status_code=404, detail="Static asset not found")
        media_type = _STATIC_MEDIA_TYPES.get(target.suffix.lower())
        return FileResponse(target, media_type=media_type)

    @gateway_app.websocket("/{full_path:path}")
    async def proxy_websocket(websocket: WebSocket, full_path: str) -> None:
        """Bridge browser WebSocket subscriptions to the upstream collector."""
        query = websocket.url.query
        upstream_ws_url = _to_ws_url(upstream_base, full_path, query)
        requested_protocols = [
            p.strip()
            for p in websocket.headers.get("sec-websocket-protocol", "").split(",")
            if p.strip()
        ]

        try:
            async with websockets.connect(
                upstream_ws_url,
                subprotocols=requested_protocols or None,  # type: ignore[arg-type]
            ) as upstream_ws:
                await websocket.accept(subprotocol=upstream_ws.subprotocol)

                async def _client_to_upstream() -> None:
                    while True:
                        msg = await websocket.receive()
                        if msg["type"] == "websocket.disconnect":
                            break
                        if "text" in msg and msg["text"] is not None:
                            await upstream_ws.send(msg["text"])
                        elif "bytes" in msg and msg["bytes"] is not None:
                            await upstream_ws.send(msg["bytes"])

                async def _upstream_to_client() -> None:
                    async for data in upstream_ws:
                        if isinstance(data, bytes):
                            await websocket.send_bytes(data)
                        else:
                            await websocket.send_text(data)

                tasks = [
                    asyncio.create_task(_client_to_upstream()),
                    asyncio.create_task(_upstream_to_client()),
                ]
                _done, pending = await asyncio.wait(
                    tasks, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
        except (WebSocketDisconnect, Exception):
            try:
                await websocket.close()
            except Exception:
                pass

    @gateway_app.api_route(
        "/{full_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    )
    async def proxy_http(request: Request, full_path: str) -> Response:
        """Forward HTTP requests to the collector and rewrite HTML responses."""
        client: httpx.AsyncClient = request.app.state.http_client
        target_path = f"/{full_path}" if full_path else "/"
        if request.url.query:
            target_path = f"{target_path}?{request.url.query}"

        body = await request.body()
        upstream_headers = _build_upstream_headers(request)

        try:
            upstream_resp = await client.request(
                method=request.method,
                url=target_path,
                headers=upstream_headers,
                content=body,
            )
        except httpx.RequestError as exc:
            return Response(
                content=f"Trailytics Telemetry Collector unavailable at {upstream_base}: {exc}",
                status_code=503,
                media_type="text/plain",
            )

        resp_headers = _rewrite_response_headers(upstream_resp.headers, upstream_base, request)
        content_type = upstream_resp.headers.get("content-type", "")

        if content_type.lower().startswith("text/html"):
            branded_html = inject_branding(upstream_resp.text)
            return Response(
                content=branded_html,
                status_code=upstream_resp.status_code,
                headers=resp_headers,
                media_type="text/html",
            )

        return Response(
            content=upstream_resp.content,
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type=content_type or None,
        )

    return gateway_app


app = create_app()
