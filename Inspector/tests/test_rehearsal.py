"""Rehearse against both real FastAPI apps with fresh client stores and a disposable archive."""
import os
import tkinter as tk
from contextlib import ExitStack, closing, contextmanager
from time import monotonic, sleep
from secrets import token_urlsafe

import httpx
import pytest
from fastapi.testclient import TestClient

from Client.api_client import ApiClient
from Client.client_backend import ClientBackend
from Client.identity import IdentityService
from Client.signup_frontend import SignupFrontend, SignupWorker
from Client.state_store import ClientStateStore
from Inspector.backend import Inspector, create_app
from Server.tests.test_public_registration import client, engine


def capture_with_button(group_id, open_backend):
    root = tk.Tk()
    root.withdraw()
    worker = SignupWorker(open_backend)
    view = SignupFrontend(root, worker, demo=True)

    def wait_for(predicate):
        deadline = monotonic() + 5
        while not predicate():
            if monotonic() > deadline:
                pytest.fail("Timed out waiting for Tkinter capture.")
            root.update()
            sleep(0.01)

    try:
        wait_for(lambda: group_id in view._chat_group_ids)
        view._controller.select_group(group_id)
        view._chat_buttons["capture"].invoke()
        wait_for(lambda: bool(view._capture_value.get()))
        return view._capture_value.get()
    finally:
        view.close()
        worker.join()


@pytest.mark.parametrize("engine", ["postgres"], indirect=True)
def test_live_rehearsal(client, tmp_path, monkeypatch):
    key = token_urlsafe()
    monkeypatch.setenv("SERVER_INSPECTOR_ENABLED", "true")
    monkeypatch.setenv("SERVER_INSPECTOR_KEY", key)
    demo_reads = []

    def forward(request):
        if request.headers.get("X-Demo-Key"):
            demo_reads.append((request.method, request.url.path))
        response = client.request(request.method, request.url.raw_path.decode(),
                                  headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, content=response.content, headers=dict(response.headers))

    with ExitStack() as stack:
        transport = httpx.MockTransport(forward)
        upstream = stack.enter_context(httpx.Client(base_url="http://demo", transport=transport,
                                                    headers={"X-Demo-Key": key}))
        inspector = Inspector(upstream)
        browser = stack.enter_context(TestClient(create_app(inspector), base_url="http://localhost"))
        clients = []
        stores = []
        for name in ("Alice", "Bob"):
            store = stack.enter_context(closing(ClientStateStore(tmp_path / name)))
            api = stack.enter_context(closing(ApiClient("http://demo", transport=transport)))
            backend = ClientBackend(store, IdentityService(), api, f"ws://{name.lower()}:8765",
                                    inspector.capture if name == "Bob" else None)
            backend.register(name)
            clients.append(backend)
            stores.append(store)
        alice, bob = clients
        gid = alice.create_group("Rehearsal").id
        invite = alice.invite_user(gid, bob.get_registered_profile().id)
        bob.respond_to_invitation(invite.invitation_id, "accept")
        alice.complete_join(invite.invitation_id)
        bob.sync_membership()
        for number in range(1, 8):
            assert alice.send_chat(gid, str(number)).index == number
        alice.sync_chat(gid)
        assert alice.chat_epoch(gid) > bob.chat_epoch(gid)
        bob.sync_chat(gid)
        assert alice.chat_epoch(gid) == bob.chat_epoch(gid)
        if os.getenv("RUN_INSPECTOR_TK") == "1":
            @contextmanager
            def worker_backend():
                with closing(ClientStateStore(tmp_path / "Bob")) as store, closing(ApiClient(
                    "http://demo", transport=transport
                )) as api:
                    yield ClientBackend(store, IdentityService(), api, "ws://bob:8765", inspector.capture)

            token = capture_with_button(gid, worker_backend)
        else:
            token, _ = bob.capture_chat(gid)
        for number in (8, 9):
            alice.send_chat(gid, str(number))
        bob.sync_chat(gid)
        epoch = bob.chat_epoch(gid)
        saved = [s.chat_snapshot(gid, epoch) for s in stores]
        assert all(saved)
        directory = browser.get("/inspector/groups").json()
        body = dict(token=token, group_id=gid, run_id=directory["run_id"])
        response = browser.post("/inspector/attempt", json=body)
        assert response.status_code == 200
        data = response.json()
        assert data["capture"]["cutoff"] == 7 and data["capture"]["epoch"] == epoch
        assert [r["result"] for r in data["rows"]] == ["Authentication failed"] * 7 + ["Decrypted"] * 2
        assert [r["plaintext"] for r in data["rows"]] == [None] * 7 + ["8", "9"]
        assert [r["relation"] for r in data["rows"]] == ["Before T"] * 7 + ["After T"] * 2
        for _ in range(2):
            assert browser.post("/inspector/attempt", json=body | {"transcript_index": 9}).json()["rows"] == data["rows"][8:]
        assert saved == [s.chat_snapshot(gid, epoch) for s in stores]
        assert browser.post("/inspector/attempt", json=body | {"token": "invalid"}).status_code == 401
        assert browser.post("/inspector/attempt", json=body | {"run_id": "other"}).status_code == 409
        assert set(demo_reads) == {("GET", "/api/groups/"), ("GET", f"/api/groups/{gid}/messages")}
