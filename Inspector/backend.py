from collections.abc import Iterator
from contextlib import contextmanager
from os import environ
from pathlib import Path
from socket import socket
from threading import Thread
from urllib.parse import quote

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import TypeAdapter
from starlette.middleware.trustedhost import TrustedHostMiddleware

from Security.models.group_models.managed_group_state import ManagedGroupState
from .contracts import DemoGroup, InspectionResponse
from .inspection import Attempt, inspect
from .registry import CaptureMismatch, InvalidCapture, Registry


class Inspector:
    def __init__(self, upstream: httpx.Client):
        self.upstream = upstream
        self.registry = Registry()

    def read(self, path: str):
        try:
            response = self.upstream.get(path)
            if response.status_code == 404:
                raise HTTPException(404, "Unknown demo group.")
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "Could not read the demo archive. Check the server and demo key.") from None

    def groups(self) -> list[DemoGroup]:
        try:
            return TypeAdapter(list[DemoGroup]).validate_python(self.read("/api/groups/"))
        except ValueError:
            raise HTTPException(502, "Invalid group list from the archive.") from None

    def capture(self, state: ManagedGroupState, member: str) -> tuple[str, str]:
        group = next((g for g in self.groups() if g.group_id == state.group_id), None)
        if group is None:
            raise ValueError("Group missing from the demo archive.")
        token, summary = self.registry.register(state, member, group)
        return token, f"{group.group_name} · {member} · epoch {summary.epoch} · T at #{summary.cutoff}"


def create_app(inspector: Inspector) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Local inspector origin required."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/inspector/groups")
    def groups():
        return {"run_id": inspector.registry.run_id, "groups": inspector.groups()}

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({"detail": "Invalid inspection request."}, status_code=422)

    @app.post("/inspector/attempt")
    def attempt(body: Attempt) -> InspectionResponse:
        try:
            capture = inspector.registry.resolve(body.token.get_secret_value(), body.group_id, body.run_id)
        except InvalidCapture as exc:
            raise HTTPException(401, str(exc)) from None
        except CaptureMismatch as exc:
            raise HTTPException(409, str(exc)) from None
        group = quote(capture.metadata.group_id, safe="")
        if group in ("", ".", ".."):
            raise HTTPException(422, "Invalid group ID.")
        archive = inspector.read(f"/api/groups/{group}/messages")
        if not isinstance(archive, list):
            raise HTTPException(502, "Invalid transcript from the archive.")
        try:
            return inspect(capture, archive, body.transcript_index)
        except ValueError:
            raise HTTPException(502, "Invalid transcript indexes from the archive.") from None

    dist = Path(__file__).parent / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="inspector-page")
    return app


@contextmanager
def serve(server_url: str) -> Iterator[Inspector]:
    key = environ.get("SERVER_INSPECTOR_KEY")
    if not key:
        raise ValueError("Set SERVER_INSPECTOR_KEY for this demo.")
    with httpx.Client(base_url=server_url, headers={"X-Demo-Key": key}, trust_env=False) as upstream, socket() as sock:
        inspector = Inspector(upstream)
        sock.bind(("127.0.0.1", 8766))
        server = uvicorn.Server(uvicorn.Config(create_app(inspector), access_log=False, proxy_headers=False))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            yield inspector
        finally:
            server.should_exit = True
            thread.join()
