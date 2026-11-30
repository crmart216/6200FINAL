"""Observe durable chat and membership operations through actual WebSockets."""

from collections.abc import Generator
from concurrent.futures import Future
from contextlib import contextmanager
from json import loads
from pathlib import Path
from queue import Queue
from typing import cast

import pytest
from websockets.sync.connection import Connection

from Client.networking.api_client import ApiTransportError
from Client.ui.chat_controls import ChatRequest, ChatResult
from Client.backend.client_backend import ClientBackend
from Client.inspection.protocol_events import DerivationTrace, ProtocolFeed, SnapshotStart
from Client.inspection.protocol_snapshot import ProtocolSnapshot
from Client.inspection.protocol_ws import ProtocolWsSettings, listen_protocol
from Client.ui.signup_frontend import MembershipRequest, SignupWorker
from Client.tests.test_archive_chat import ChatRelay, joined
from Client.tests.test_chat_live import wait_for_chat
from Client.tests.test_protocol_ws import _connect, _database_dump, _request, _subscribe  # pyright: ignore[reportPrivateUsage]
from Inspector.backend.capture import decode_message_key
from Security.services.message_services.message_service import RatchetStep


@contextmanager
def _worker(relay: ChatRelay, user: str, feed: ProtocolFeed | None) -> Generator[SignupWorker, None, None]:
    @contextmanager
    def open_backend() -> Generator[ClientBackend, None, None]:
        with relay.open(user, protocol_feed=feed) as (backend, _):
            yield backend

    worker = SignupWorker(open_backend, protocol_feed=feed)
    try:
        yield worker
    finally:
        worker.close()
        worker.join()


@contextmanager
def _observer(worker: SignupWorker, feed: ProtocolFeed) -> Generator[Connection, None, None]:
    with listen_protocol(ProtocolWsSettings(port=0), worker.request_protocol_snapshot, feed) as port:
        assert port is not None
        with _connect(port) as socket:
            yield socket


def _receive(socket: Connection) -> tuple[str, dict[str, object]]:
    text = socket.recv(timeout=3)
    assert isinstance(text, str)
    return text, cast(dict[str, object], loads(text))


def _chat(worker: SignupWorker, request: ChatRequest, count: int) -> ChatResult:
    worker.request_chat(request)
    return wait_for_chat(worker, request.action, count)


def _snapshot(socket: Connection, group_id: str) -> dict[str, object]:
    _, frame = _request(socket, _subscribe(group_id))
    assert frame["type"] == "snapshot"
    return frame


def _no_event(socket: Connection) -> None:
    with pytest.raises(TimeoutError):
        _ = socket.recv(timeout=0.15)


@pytest.mark.parametrize("capture_steps", [False, True])
def test_correlated_success_trace_failed_receive_and_replay(tmp_path: Path, capture_steps: bool) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")
    body = "Private observer test payload"
    bob_db = tmp_path / "bob" / "client.sqlite"
    alice_feed = ProtocolFeed(capture_ratchet_steps=capture_steps)
    bob_feed = ProtocolFeed(capture_ratchet_steps=capture_steps)
    with (
        _worker(relay, "alice", alice_feed) as alice, _worker(relay, "bob", bob_feed) as bob,
        _observer(alice, alice_feed) as sender, _observer(bob, bob_feed) as receiver,
    ):
        sender_start, receiver_start = _snapshot(sender, gid), _snapshot(receiver, gid)
        assert sender_start["stream_id"] != receiver_start["stream_id"]

        relay.lose_response = True
        pending = _chat(alice, ChatRequest(gid, "send", body), 1).history
        assert pending is not None and pending[0].index is None
        _no_event(sender)
        mid = pending[0].id
        retry = ChatRequest(gid, "retry", message_id=mid)
        _ = _chat(alice, retry, 1)
        sent_text, sent = _receive(sender)
        assert sent["type"] == "message_sent"
        assert sent["stream_id"] == sender_start["stream_id"] and sent["sequence"] == 2
        assert (sent["group_id"], sent["message_id"], sent["epoch"], sent["sender_leaf"],
                sent["generation"], sent["transcript_index"]) == (gid, str(mid), 1, 0, 0, 1)
        _ = _chat(alice, retry, 1)
        _no_event(sender)

        before = _database_dump(bob_db)
        relay.corrupt.add(str(mid))
        _ = _chat(bob, ChatRequest(gid, "sync"), 0)
        _no_event(receiver)
        assert _database_dump(bob_db) == before
        relay.corrupt.clear()
        _ = _chat(bob, ChatRequest(gid, "sync"), 1)
        after = _database_dump(bob_db)
        received_text, received = _receive(receiver)
        assert _database_dump(bob_db) == after
        assert received["type"] == "message_received"
        assert received["stream_id"] == receiver_start["stream_id"] and received["sequence"] == 2
        shared = {"group_id", "message_id", "epoch", "sender_leaf", "generation", "transcript_index", "trace"}
        if capture_steps:
            shared.add("demo_message_key")
            token = sent["demo_message_key"]
            assert isinstance(token, str)
            material = decode_message_key(token)
            trace = cast(DerivationTrace, sent["trace"])
            assert trace["kind"] == "real"
            assert trace["input_chain"]["generation"] == 0 and trace["next_chain"]["generation"] == 1
            assert len(trace["input_chain"]["value"]) == len(trace["next_chain"]["value"]) == 64
            bundle_matches_trace = (
                trace["message_key"] == material.key.hex() and trace["effective_nonce"] == material.nonce.hex()
            )
            assert bundle_matches_trace
            for db in (bob_db, tmp_path / "alice" / "client.sqlite"):
                dump = "\n".join(_database_dump(db))
                capture_persisted = any(value in dump.lower() for value in (material.key.hex(), material.nonce.hex()))
                capture_persisted |= token in dump
                assert not capture_persisted
        else:
            assert sent["trace"] is received["trace"] is None
            assert "demo_message_key" not in sent and "demo_message_key" not in received
        assert set(sent) == set(received) == shared | {"type", "version", "stream_id", "sequence"}
        observations_match = all(sent[key] == received[key] for key in shared)
        assert observations_match
        no_message_body = body not in sent_text and body not in received_text
        assert no_message_body

        _ = _chat(bob, ChatRequest(gid, "sync"), 1)
        _no_event(receiver)
        assert _database_dump(bob_db) == after


def test_seven_messages_rotate_independently_and_keep_original_epoch(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")
    alice_feed, bob_feed = (ProtocolFeed(capture_ratchet_steps=True) for _ in range(2))
    with (
        _worker(relay, "alice", alice_feed) as alice, _worker(relay, "bob", bob_feed) as bob,
        _observer(alice, alice_feed) as sender, _observer(bob, bob_feed) as receiver,
    ):
        _ = _snapshot(sender, gid)
        _ = _snapshot(receiver, gid)
        ids: list[object] = []
        previous_chain: object = None
        for generation in range(7):
            _ = _chat(alice, ChatRequest(gid, "send", f"message {generation}"), generation + 1)
            _, event = _receive(sender)
            assert (event["type"], event["epoch"], event["generation"], event["sequence"]) == (
                "message_sent", 1, generation, generation + 2,
            )
            trace = cast(DerivationTrace, event["trace"])
            if previous_chain is not None:
                consecutive_chains_match = trace["input_chain"] == previous_chain
                assert consecutive_chains_match
            previous_chain = trace["next_chain"]
            ids.append(event["message_id"])

        _, alice_epoch = _receive(sender)
        assert (alice_epoch["type"], alice_epoch["previous_epoch"], alice_epoch["epoch"],
                alice_epoch["sequence"]) == ("epoch_applied", 1, 2, 9)
        snapshot = cast(ProtocolSnapshot, alice_epoch["snapshot"])
        assert snapshot["epoch"] == 2 and snapshot["nodes"][0]["next_generation"] == 0
        assert alice_epoch["changed_public_node_ids"]
        assert alice_epoch["membership_changes"] == []

        waiting = bob.request_protocol_snapshot(gid).result(timeout=3)
        assert waiting is not None and waiting.snapshot["epoch"] == 1
        _no_event(receiver)

        _ = _chat(bob, ChatRequest(gid, "sync"), 7)
        for generation, mid in enumerate(ids):
            _, event = _receive(receiver)
            assert (event["type"], event["epoch"], event["message_id"], event["generation"],
                    event["sequence"]) == ("message_received", 1, mid, generation, generation + 2)
        _, bob_epoch = _receive(receiver)
        assert (bob_epoch["type"], bob_epoch["previous_epoch"], bob_epoch["epoch"],
                bob_epoch["sequence"]) == ("epoch_applied", 1, 2, 9)
        assert bob_epoch["changed_public_node_ids"] == alice_epoch["changed_public_node_ids"]
        assert bob_epoch["membership_changes"] == []
        snapshot = cast(ProtocolSnapshot, bob_epoch["snapshot"])
        assert snapshot["client"]["id"] == "bob" and snapshot["nodes"][0]["next_generation"] == 0
        _ = _chat(bob, ChatRequest(gid, "sync"), 7)
        _no_event(receiver)

        alice.change_membership(MembershipRequest("remove", gid, user_id="bob"))
        _, removed = _receive(sender)
        assert removed["type"] == "epoch_applied"
        assert (removed["previous_epoch"], removed["epoch"]) == (2, 3)
        changes = [{"leaf_index": 1, "previous_member_id": "bob", "member_id": None}]
        assert removed["membership_changes"] == changes
        assert cast(ProtocolSnapshot, removed["snapshot"])["nodes"][2]["occupied"] is False
        bob.change_membership(MembershipRequest("sync", gid))
        _, removed_peer = _receive(receiver)
        assert removed_peer["type"] == "epoch_applied" and removed_peer["epoch"] == 3
        assert removed_peer["membership_changes"] == changes
        assert removed_peer["snapshot"] is None and removed_peer["changed_public_node_ids"] is None


def test_archive_sync_confirms_a_pending_send_once_after_restart(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay)
    with relay.open("alice", protocol_feed=ProtocolFeed(capture_ratchet_steps=True)) as (alice, _):
        relay.lose_response = True
        with pytest.raises(ApiTransportError):
            _ = alice.send_chat(gid, "saved before restart")
        pending, = alice.chat_history(gid)

    feed = ProtocolFeed(capture_ratchet_steps=True)
    with _worker(relay, "alice", feed) as alice_worker, _observer(alice_worker, feed) as observer:
        _ = _snapshot(observer, gid)
        _ = _chat(alice_worker, ChatRequest(gid, "sync"), 1)
        _, event = _receive(observer)
        assert (event["type"], event["message_id"], event["generation"], event["transcript_index"]) == (
            "message_sent", str(pending.id), 0, 1,
        )
        assert event["trace"] is None and "demo_message_key" not in event
        _ = _chat(alice_worker, ChatRequest(gid, "retry", message_id=pending.id), 1)
        _ = _chat(alice_worker, ChatRequest(gid, "sync"), 1)
        _no_event(observer)
    assert len(relay.uploads) == 1


def test_handoff_gap_and_reconnect(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay)
    feed = ProtocolFeed(capacity=2)
    pending: Queue[Future[SnapshotStart | None]] = Queue()

    def hold_snapshot(group_id: str) -> Future[SnapshotStart | None]:
        assert group_id == gid
        response: Future[SnapshotStart | None] = Future()
        pending.put(response)
        return response

    with _worker(relay, "alice", feed) as worker, listen_protocol(
        ProtocolWsSettings(port=0), hold_snapshot, feed,
    ) as port:
        assert port is not None
        with _connect(port) as observer:
            observer.send(_subscribe(gid))
            response = pending.get(timeout=3)
            start = worker.request_protocol_snapshot(gid).result(timeout=3)
            assert start is not None and start.snapshot["nodes"][0]["next_generation"] == 0
            _ = _chat(worker, ChatRequest(gid, "send", "during snapshot handoff"), 1)
            response.set_result(start)
            _, first = _receive(observer)
            _, event = _receive(observer)
            assert (first["type"], first["sequence"], event["type"], event["sequence"],
                    event["generation"]) == ("snapshot", 1, "message_sent", 2, 0)

            observer.send(_subscribe(gid))
            response = pending.get(timeout=3)
            start = worker.request_protocol_snapshot(gid).result(timeout=3)
            for count in range(2, 5):
                _ = _chat(worker, ChatRequest(gid, "send", "overrun"), count)
            response.set_result(start)
            _, older = _receive(observer)
            _, gap = _receive(observer)
            assert (older["type"], older["sequence"], gap["code"], gap["sequence"]) == (
                "snapshot", 3, "event_gap", 4,
            )
            _ = _chat(worker, ChatRequest(gid, "send", "while unsubscribed"), 5)
            _no_event(observer)
        with _connect(port) as reconnected:
            reconnected.send(_subscribe(gid))
            response = pending.get(timeout=3)
            response.set_result(worker.request_protocol_snapshot(gid).result(timeout=3))
            _, fresh = _receive(reconnected)
            assert fresh["stream_id"] != first["stream_id"] and fresh["sequence"] == 1
            assert cast(ProtocolSnapshot, fresh["snapshot"])["nodes"][0]["next_generation"] == 5
            _ = _chat(worker, ChatRequest(gid, "send", "after reconnect"), 6)
            _, event = _receive(reconnected)
            assert (event["sequence"], event["generation"]) == (2, 5)


def test_disabled_chat_never_builds_event_payloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")

    def unexpected(*args: object) -> None:
        raise AssertionError(args)

    monkeypatch.setattr("Client.messaging.chat_service.message_event", unexpected)
    monkeypatch.setattr("Client.membership.membership_service.epoch_event", unexpected)
    monkeypatch.setattr(RatchetStep, "capture", unexpected)
    with _worker(relay, "alice", None) as alice, _worker(relay, "bob", None) as bob:
        with listen_protocol(None, alice.request_protocol_snapshot) as port:
            assert port is None
            for count in range(1, 8):
                result = _chat(alice, ChatRequest(gid, "send", "chat still works"), count)
                assert result.history is not None and result.history[-1].index == count
            result = _chat(bob, ChatRequest(gid, "sync"), 7)
            assert result.status == "Up to date."
            for worker in (alice, bob):
                start = worker.request_protocol_snapshot(gid).result(timeout=3)
                assert start is not None and start.snapshot["epoch"] == 2
