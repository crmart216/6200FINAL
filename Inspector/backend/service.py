from os import environ
from pathlib import Path
from typing import Annotated, cast
from urllib.parse import quote

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Path as PathParameter, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from demo_config import get_demo_key
from Server.schemas.archived_message_response import ArchivedMessageResponse

from .capture import CapturedPair
from .contracts import DecryptedRow
from .inspection import decrypt_transcript

GroupId = Annotated[str, PathParameter(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
_ARCHIVE = TypeAdapter(list[ArchivedMessageResponse])


class Inspector:
    def __init__(self, upstream: httpx.Client):
        self.upstream: httpx.Client = upstream

    def archive(self, group_id: str) -> list[ArchivedMessageResponse]:
        try:
            response = self.upstream.get(f"/api/groups/{quote(group_id, safe='')}/messages")
            if response.status_code == 404:
                raise HTTPException(404, "Unknown group chat ID.")
            _ = response.raise_for_status()
            rows = _ARCHIVE.validate_python(cast(object, response.json()))
        except httpx.HTTPError:
            raise HTTPException(502, "Could not read the demo archive. Check the server and demo key.") from None
        except ValueError:
            raise HTTPException(502, "Invalid transcript from the archive.") from None
        if (any(row.group_id != group_id for row in rows)
                or len({row.transcript_index for row in rows}) != len(rows)
                or len({row.message_id for row in rows}) != len(rows)):
            raise HTTPException(502, "Invalid transcript from the archive.")
        return sorted(rows, key=lambda row: row.transcript_index)


def create_app(inspector: Inspector) -> FastAPI:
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

    @app.get("/inspector/groups/{group_id}/transcript")
    def transcript(group_id: GroupId) -> list[ArchivedMessageResponse]:
        return inspector.archive(group_id)

    @app.post("/inspector/groups/{group_id}/decrypt")
    async def decrypt(
        group_id: GroupId, request: Request, through: Annotated[int, Query(gt=0, le=2**63 - 1)],
    ) -> list[DecryptedRow]:
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                raise HTTPException(413, "The key and nonce request is too large.")
            body.extend(chunk)
        try:
            pair = CapturedPair.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Enter one group key and one nonce.") from None
        try:
            cipher = pair.cipher()
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        archive = await run_in_threadpool(inspector.archive, group_id)
        return decrypt_transcript(cipher, (row for row in archive if row.transcript_index <= through))

    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="inspector-page")
    return app


def main() -> None:
    key = get_demo_key(environ)
    with httpx.Client(base_url=environ.get("INSPECTOR_SERVER_URL", "http://api:8000"),
                      headers={"X-Demo-Key": key} if key is not None else None, trust_env=False) as upstream:
        uvicorn.run(create_app(Inspector(upstream)), host="0.0.0.0", port=8766, access_log=False, proxy_headers=False)
