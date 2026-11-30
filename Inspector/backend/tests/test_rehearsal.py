"""Exercise the real client, server and inspector against disposable PostgreSQL."""

import os
import tkinter as tk
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic, sleep

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from Client.backend.client_backend import ClientBackend
from Client.identity.service import IdentityService
from Client.networking.api_client import ApiClient, ApiHttpError
from Client.storage.state_store import ClientStateStore
from Client.ui.signup_frontend import SignupFrontend, SignupWorker
from Inspector.backend.capture import CapturedPair
from Inspector.backend.contracts import DecryptedRow
from Inspector.backend.service import Inspector, create_app
from Server.schemas.archived_message_response import ArchivedMessageResponse
from Server.tests.test_public_registration import client as client, engine as engine


_ENVELOPES = TypeAdapter(list[ArchivedMessageResponse])
_ROWS = TypeAdapter(list[DecryptedRow])


def capture_with_button(group_id: str, open_backend: Callable[[], AbstractContextManager[ClientBackend]]) -> str:
    root = tk.Tk()
    root.withdraw()
    worker = SignupWorker(open_backend)
    view = SignupFrontend(root, worker, demo=True)

    def wait_for(predicate: Callable[[], bool]) -> None:
        deadline = monotonic() + 5
        while not predicate():
            if monotonic() > deadline:
                pytest.fail("Timed out waiting for Tkinter capture.")
            root.update()
            sleep(0.01)

    try:
        wait_for(lambda: group_id in view._chat_group_ids)  # pyright: ignore[reportPrivateUsage]
        view._controller.select_group(group_id)  # pyright: ignore[reportPrivateUsage]
        root.clipboard_clear()
        root.clipboard_append("waiting")
        view._chat_buttons["capture"].invoke()  # pyright: ignore[reportPrivateUsage]
        wait_for(lambda: root.clipboard_get() != "waiting")
        return root.clipboard_get()
    finally:
        view.close()
        worker.join()


@pytest.mark.parametrize("engine", ["postgres"], indirect=True)
def test_disclosed_pair_reads_messages_before_and_after_capture(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = token_urlsafe()
    monkeypatch.setenv("ENABLE_DEMO", "true")
    monkeypatch.setenv("DEMO_KEY", key)
    demo_reads: list[str] = []

    def forward(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Demo-Key"):
            demo_reads.append(request.url.path)
        response = client.request(request.method, request.url.raw_path.decode(),
                                  headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, content=response.content, headers=dict(response.headers))

    transport = httpx.MockTransport(forward)

    @contextmanager
    def open_client(name: str) -> Generator[ClientBackend]:
        with closing(ClientStateStore(tmp_path / name)) as store, closing(ApiClient(
            "http://demo", transport=transport,
        )) as api:
            yield ClientBackend(store, IdentityService(), api, f"ws://{name.lower()}:8765", demo_capture=True)

    with ExitStack() as stack:
        alice = stack.enter_context(open_client("Alice"))
        bob = stack.enter_context(open_client("Bob"))
        _ = alice.register("Alice")
        bob_id = bob.register("Bob").id
        assert [profile.id for profile in alice.list_users()] == [bob_id]
        gid = alice.create_group("Study").id
        other = alice.create_group("Empty").id
        assert alice.restore_group_state(gid).cipher != alice.restore_group_state(other).cipher
        invite = alice.invite_user(gid, bob_id)
        _ = bob.respond_to_invitation(invite.invitation_id, "accept")
        alice.complete_join(invite.invitation_id)
        assert bob.sync_membership().applied == 1
        upstream = stack.enter_context(httpx.Client(base_url="http://demo", transport=transport,
                                                    headers={"X-Demo-Key": key}))
        browser = stack.enter_context(TestClient(create_app(Inspector(upstream)), base_url="http://localhost"))
        path = f"/inspector/groups/{gid}"
        assert browser.get(f"/inspector/groups/{other}/transcript").json() == []

        labels = [f"message {n}" for n in range(1, 13)]
        for index in range(4):
            assert (alice if index % 2 == 0 else bob).send_chat(gid, labels[index]).index == index + 1
        loaded = _ENVELOPES.validate_json(browser.get(path + "/transcript").content)
        assert len(loaded) == 4

        if os.getenv("RUN_INSPECTOR_TK") == "1":
            capture = capture_with_button(gid, lambda: open_client("Bob"))
        else:
            capture, _ = bob.capture_chat(gid)
        pair = CapturedPair.model_validate_json(capture)
        assert set(pair.model_dump()) == {"key", "nonce"}
        first = browser.post(path + "/decrypt?through=4", content=capture)
        assert first.status_code == 200
        assert [row.plaintext for row in _ROWS.validate_json(first.content)] == labels[:4]

        with open_client("Bob") as reopened:
            assert reopened.get_registered_profile() == bob.get_registered_profile()
            assert reopened.restore_group_state(gid).cipher == pair.cipher()
            for index in range(4, 12):
                assert (alice if index % 2 == 0 else reopened).send_chat(gid, labels[index]).index == index + 1
            assert reopened.sync_chat(gid).received == 6
            assert [entry.body for entry in reopened.chat_history(gid)] == labels
            assert reopened.chat_epoch(gid) == alice.chat_epoch(gid) == 1

        assert len(_ENVELOPES.validate_json(browser.get(path + "/transcript").content)) == 12
        after = _ROWS.validate_json(browser.post(path + "/decrypt?through=12", content=capture).content)
        assert [row.plaintext for row in after] == labels
        assert [row.transcript_index for row in after] == list(range(1, 13))

        alice.remove_member(gid, bob_id)
        assert bob.sync_membership().applied == 1
        with pytest.raises(ValueError, match="no longer a member"):
            _ = bob.capture_chat(gid)
        with closing(ClientStateStore(tmp_path / "Bob")) as bob_store, closing(ApiClient(
            "http://demo", transport=transport,
        )) as bob_api:
            identity = bob_store.load_identity()
            assert identity is not None and identity.api_token is not None
            with pytest.raises(ApiHttpError) as rejected:
                _ = bob_api.transcript(identity.api_token, gid)
            assert rejected.value.status_code == 403
        assert alice.send_chat(gid, "post-removal").index == 13
        result = browser.post(path + "/decrypt?through=13", content=capture)
        assert _ROWS.validate_json(result.content)[-1].plaintext == "post-removal"
        assert set(demo_reads) == {f"/api/groups/{gid}/messages", f"/api/groups/{other}/messages"}
