from collections.abc import Generator
from threading import Thread
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from websockets.sync.server import ServerConnection, serve

from Inspector.backend.protocol_directory import ProtocolDirectory
from Inspector.backend.service import Inspector, create_app

REGISTER = "/internal/protocol/register"
CLIENTS = "/inspector/protocol/clients"
FEED = "ws://localhost/inspector/protocol/feed"
KEY = "registration-fixture-key"
AUTH = {"X-Demo-Registration-Key": KEY}
ALICE = {"alias": "alice", "display_name": "Alice"}


@pytest.fixture
def archive() -> Generator[Inspector, None, None]:
    with httpx.Client() as client:
        yield Inspector(client)


def test_registration_requires_credential_and_configured_alias(archive: Inspector) -> None:
    directory = ProtocolDirectory({"alice": "ws://alice:8767/"}, KEY)
    with TestClient(create_app(archive, directory), base_url="http://localhost") as browser:
        for headers in ({}, {"X-Demo-Registration-Key": "incorrect"}):
            response = browser.post(REGISTER, json=ALICE, headers=headers)
            assert response.status_code == 403
            assert KEY not in response.text
        assert browser.post(REGISTER, json={**ALICE, "alias": "other"}, headers=AUTH).status_code == 404
        assert browser.get(CLIENTS).json() == []
    with TestClient(create_app(archive), base_url="http://localhost") as disabled:
        assert disabled.post(REGISTER, json=ALICE, headers=AUTH).status_code == 403


def test_renewal_extends_one_lease_and_public_list_expires_it(archive: Inspector) -> None:
    now = 0.0
    directory = ProtocolDirectory({"alice": "ws://alice:8767/"}, KEY, clock=lambda: now)
    with TestClient(create_app(archive, directory), base_url="http://localhost") as browser:
        assert browser.post(REGISTER, json=ALICE, headers=AUTH).status_code == 204
        now = 19
        assert browser.post(REGISTER, json=ALICE, headers=AUTH).status_code == 204
        now = 20
        response = browser.get(CLIENTS)
        assert response.json() == [{**ALICE, "websocket_path": "/inspector/protocol/feed/alice"}]
        assert response.headers["Cache-Control"] == "no-store"
        assert KEY not in response.text
        assert "8767" not in response.text
        now = 39
        assert browser.get(CLIENTS).json() == []


def test_socket_uses_only_configured_upstream_and_rejects_unknown_alias(archive: Inspector) -> None:
    def echo(socket: ServerConnection) -> None:
        socket.send(socket.recv())

    with serve(echo, "127.0.0.1", 0, close_timeout=1) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            port = cast(tuple[str, int], server.socket.getsockname())[1]
            directory = ProtocolDirectory({"alice": f"ws://127.0.0.1:{port}/"}, KEY)
            with TestClient(create_app(archive, directory), base_url="http://localhost") as browser:
                for field in ("upstream", "hostname", "port", "url"):
                    response = browser.post(REGISTER, json={**ALICE, field: "invalid-input"}, headers=AUTH)
                    assert response.status_code == 422
                    assert "invalid-input" not in response.text
                assert browser.post(REGISTER, json=ALICE, headers=AUTH).status_code == 204
                with pytest.raises(WebSocketDenialResponse) as denied, browser.websocket_connect(f"{FEED}/other"):
                    pytest.fail("Unknown alias accepted.")
                assert denied.value.status_code == 404
                with pytest.raises(WebSocketDenialResponse) as denied, browser.websocket_connect(
                    f"{FEED}/alice", headers={"Origin": "http://other.example"},
                ):
                    pytest.fail("Foreign origin accepted.")
                assert denied.value.status_code == 403
                with browser.websocket_connect(f"{FEED}/alice?url=ws://127.0.0.1:1",
                                               headers={"Origin": "http://localhost"}) as socket:
                    socket.send_text("group subscription")
                    assert socket.receive_text() == "group subscription"
        finally:
            server.shutdown()
            thread.join()
