from collections.abc import Generator
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from Inspector.backend.contracts import DecryptedRow

from Client.inspection.demo_capture import encode_capture
from Inspector.backend.capture import CapturedPair
from Inspector.backend.service import Inspector, create_app
from Security.models.group_models.group_state import GroupCipher
from Security.models.user import User
from Security.services.group_services.group_service import GroupService
from Security.services.message_services.message_service import MessageService
from Server.schemas.archived_message_response import ArchivedMessageResponse


@pytest.fixture
def inspection() -> Generator[tuple[TestClient, str, str]]:
    alice = User("alice", "Alice")
    state = GroupService.create_group(alice, "Study")
    archived: list[ArchivedMessageResponse] = []
    for index in (2, 1, 3):
        mid = uuid4()
        packet = MessageService.encrypt(alice, state, mid, f"message {index}")
        archived.append(ArchivedMessageResponse(group_id=state.group_id, epoch=state.epoch, message_id=mid,
                                                transcript_index=index, encrypted_sender_data=packet.encrypted_sender_data,
                                                ciphertext=packet.ciphertext))

    def archive(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Demo-Key"] == "demo"
        group_id = request.url.path.split("/")[-2]
        if group_id == "empty":
            return httpx.Response(200, json=[])
        if group_id == state.group_id:
            return httpx.Response(200, json=[row.model_dump(mode="json") for row in archived])
        return httpx.Response(404)

    with httpx.Client(
        base_url="http://archive", transport=httpx.MockTransport(archive), headers={"X-Demo-Key": "demo"},
    ) as upstream, TestClient(create_app(Inspector(upstream)), base_url="http://localhost") as client:
        yield client, state.group_id, encode_capture(state.cipher)


_ENVELOPES = TypeAdapter(list[ArchivedMessageResponse])
_ROWS = TypeAdapter(list[DecryptedRow])


def test_archive_orders_entries_and_decrypts_only_the_loaded_indexes(inspection: tuple[TestClient, str, str]) -> None:
    client, group_id, pair = inspection
    path = f"/inspector/groups/{group_id}"
    loaded = client.get(path + "/transcript")
    assert loaded.status_code == 200 and loaded.headers["Cache-Control"] == "no-store"
    assert [row.transcript_index for row in _ENVELOPES.validate_json(loaded.content)] == [1, 2, 3]
    assert "message 1" not in loaded.text
    result = client.post(path + "/decrypt?through=2", content=pair)
    assert result.status_code == 200
    assert [row.plaintext for row in _ROWS.validate_json(result.content)] == ["message 1", "message 2"]

    correct = CapturedPair.model_validate_json(pair).cipher()
    for cipher in (GroupCipher(bytes(32), correct.nonce), GroupCipher(correct.key, bytes(12))):
        denied = client.post(path + "/decrypt?through=3", content=encode_capture(cipher))
        assert all(row.plaintext is None and row.error is not None and "Authentication failed" in row.error
                   for row in _ROWS.validate_json(denied.content))


def test_unknown_empty_malformed_and_old_page(inspection: tuple[TestClient, str, str]) -> None:
    client, group_id, pair = inspection
    assert client.get("/inspector/groups/unknown/transcript").json()["detail"] == "Unknown group chat ID."
    assert client.get("/inspector/groups/empty/transcript").json() == []
    assert client.post("/inspector/groups/empty/decrypt?through=1", content=pair).json() == []
    assert client.get("/visual").status_code == 404
    path = f"/inspector/groups/{group_id}/decrypt?through=3"
    assert client.post(path, json={"key": "malformed", "nonce": "..." }).status_code == 422
    assert client.post(path, content=b"x" * 4097).status_code == 413
    assert client.post(path, content=pair, headers={"Origin": "http://different.test"}).status_code == 403
