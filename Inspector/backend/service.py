from os import environ
from pathlib import Path
from typing import cast
from urllib.parse import quote

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import TypeAdapter, ValidationError
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .capture import DemoCapture
from .contracts import DemoGroup, InspectionResponse
from .inspection import inspect
from .protocol_directory import ProtocolDirectory, protocol_routes


class Inspector:
    def __init__(self, upstream: httpx.Client):
        self.upstream: httpx.Client = upstream

    def read(self, path: str) -> object:
        try:
            response = self.upstream.get(path)
            if response.status_code == 404:
                raise HTTPException(404, "Unknown demo group.")
            _ = response.raise_for_status()
            return cast(object, response.json())
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "Could not read the demo archive. Check the server and demo key.") from None

    def groups(self) -> list[DemoGroup]:
        try:
            return TypeAdapter(list[DemoGroup]).validate_python(self.read("/api/groups/"))
        except ValueError:
            raise HTTPException(502, "Invalid group list from the archive.") from None

    def inspect_capture(self, capture: DemoCapture) -> InspectionResponse:
        gid = capture.metadata.group_id
        if not any(group.group_id == gid for group in self.groups()):
            raise HTTPException(404, "Unknown demo group. Check the capture and deployment.")
        if gid in (".", ".."):
            raise HTTPException(422, "Invalid group ID.")
        archive = self.read(f"/api/groups/{quote(gid, safe='')}/messages")
        if not isinstance(archive, list):
            raise HTTPException(502, "Invalid transcript from the archive.")
        try:
            return inspect(capture, cast(list[object], archive))
        except ValueError:
            raise HTTPException(502, "Invalid transcript from the archive.") from None


def create_app(inspector: Inspector, directory: ProtocolDirectory | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "inspector-backend"])

    @app.middleware("http")
    async def local_only(request: Request, call_next: RequestResponseEndpoint) -> Response:
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Local inspector origin required."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/inspector/attempt")
    async def attempt(request: Request) -> InspectionResponse:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > 1024 * 1024:
                raise HTTPException(413, "Capture exceeds the 1 MiB limit.")
            data.extend(chunk)
        try:
            capture = DemoCapture.model_validate_json(data)
        except ValidationError:
            raise HTTPException(422, "Invalid capture. Paste the complete version 1 demo JSON.") from None
        return await run_in_threadpool(inspector.inspect_capture, capture)

    app.include_router(protocol_routes(directory or ProtocolDirectory({})))

    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="inspector-page")
    return app


def main() -> None:
    upstreams = TypeAdapter(dict[str, str]).validate_json(environ.get("INSPECTOR_PROTOCOL_UPSTREAMS", "{}"))
    directory = ProtocolDirectory(upstreams, environ.get("DEMO_PROTOCOL_REGISTRATION_KEY", ""))
    key = environ.get("SERVER_INSPECTOR_KEY")
    with httpx.Client(base_url=environ.get("INSPECTOR_SERVER_URL", "http://api:8000"),
                      headers={"X-Demo-Key": key or ""}, trust_env=False) as upstream:
        uvicorn.run(create_app(Inspector(upstream), directory), host="0.0.0.0", port=8766,
                    access_log=False, proxy_headers=False, ws_max_size=1024)
