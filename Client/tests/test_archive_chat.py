"""Exercise archive retry and catch-up with real keys and temporary SQLite."""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict, cast, override
from uuid import uuid4

import httpx
import pytest

from Client.networking.api_client import ApiHttpError, ApiMalformedResponseError, ApiTransportError
from Inspector.backend.capture import CapturedPair
from Client.tests.test_membership import Relay, _accept  # pyright: ignore[reportPrivateUsage]


class Envelope(TypedDict):
    epoch: int
    ciphertext: str
    encrypted_sender_data: str


class ChatRelay(Relay):
    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.archive: dict[str, tuple[int, Envelope]] = {}
        self.uploads: list[tuple[str, bytes]] = []
        self.hidden: set[str] = set()
        self.corrupt: set[str] = set()
        self.lose_response: bool = False
        self.bad_receipt: bool = False
        self.before_upload: Callable[[], None] | None = None

    @override
    def handle(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        if len(parts) < 5 or parts[4] != "messages":
            return super().handle(request)
        assert request.headers["Authorization"] in {"Bearer alice", "Bearer bob", "Bearer charlie"}
        gid = parts[3]
        active = max(self.publications, default=0)
        if parts[-1] == "status":
            epoch = int(request.url.params["epoch"])
            accepted = sum(packet["epoch"] == epoch for _, packet in self.archive.values())
            return httpx.Response(200, json={"group_id": gid, "epoch": epoch, "active_epoch": active,
                                             "accepted": accepted})
        if request.method == "PUT":
            mid = parts[5]
            packet = cast(Envelope, json.loads(request.content))
            assert set(packet) == {"epoch", "ciphertext", "encrypted_sender_data"}
            self.uploads.append((mid, request.content))
            if self.before_upload is not None:
                hook, self.before_upload = self.before_upload, None
                hook()
                active = max(self.publications, default=0)
            if mid not in self.archive:
                if packet["epoch"] != active:
                    return httpx.Response(409, headers={"X-Archive-Rejection": "epoch-closed"})
            idx, envelope = self.archive.setdefault(mid, (len(self.archive) + 1, packet))
            assert envelope == packet
            if self.lose_response:
                self.lose_response = False
                raise httpx.ReadTimeout("Response lost", request=request)
            return httpx.Response(200, json={"group_id": gid, "message_id": str(uuid4()) if self.bad_receipt else mid,
                                             "transcript_index": idx})
        if len(parts) == 5:
            return httpx.Response(200, json=[
                {"transcript_index": idx, "message_id": mid, "epoch": packet["epoch"]}
                for mid, (idx, packet) in self.archive.items() if mid not in self.hidden
            ])
        index = int(parts[5])
        mid, packet = next((mid, packet) for mid, (idx, packet) in self.archive.items() if idx == index)
        body = {**packet, "transcript_index": index, "message_id": mid, "group_id": gid}
        if mid in self.corrupt:
            body["ciphertext"] = "YQ=="
        return httpx.Response(200, json=body)


def joined(relay: ChatRelay, *members: str) -> str:
    with relay.open("alice") as (alice, _):
        gid = alice.create_group("Study").id
        for user in members:
            alice.complete_join(_accept(relay, gid, user))
    for user in members:
        with relay.open(user) as (client, _):
            _ = client.sync_membership()
    return gid


def test_lost_receipt_restart_and_next_send(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")
    with relay.open("alice") as (alice, store):
        relay.lose_response = True
        with pytest.raises(ApiTransportError):
            _ = alice.send_chat(gid, "one")
        pending, = alice.chat_history(gid)
        assert pending.index is None
        before = store.load_group(gid)

    with relay.open("alice") as (alice, store):
        assert alice.retry_chat(gid, pending.id).index == 1
        assert relay.uploads[0] == relay.uploads[1]
        assert alice.sync_chat(gid).received == 0
        assert store.load_group(gid) == before
        assert [m.body for m in alice.chat_history(gid)] == ["one"]

    with relay.open("bob") as (bob, _):
        assert bob.sync_chat(gid).received == 1
    with relay.open("bob") as (bob, _), relay.open("alice") as (alice, _):
        assert bob.sync_chat(gid).received == 0
        assert [m.body for m in bob.chat_history(gid)] == ["one"]
        assert alice.send_chat(gid, "two").index == 2
        assert bob.sync_chat(gid).received == 1
        assert [m.body for m in bob.chat_history(gid)] == ["one", "two"]


def test_gap_corruption_and_unapplied_roster(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob", "charlie")
    with relay.open("alice") as (alice, _), relay.open("charlie") as (charlie, _), relay.open("bob") as (bob, store):
        first = alice.send_chat(gid, "one")
        _ = alice.send_chat(gid, "two")
        _ = charlie.send_chat(gid, "independent")
        relay.hidden.add(str(first.id))
        later = uuid4()
        relay.archive[str(later)] = (4, {"epoch": 3, "ciphertext": "YQ==", "encrypted_sender_data": "YQ=="})
        result = bob.sync_chat(gid)
        assert result.received == 2
        assert result.other_epoch == (later,)
        before = store.load_group(gid)
        relay.hidden.clear()
        relay.corrupt.add(str(first.id))
        assert bob.sync_chat(gid).invalid == (first.id,)
        assert store.load_group(gid) == before
        relay.corrupt.clear()
        assert bob.sync_chat(gid).received == 1
        assert bob.sync_chat(gid).other_epoch == (later,)
        assert [m.body for m in bob.chat_history(gid)] == ["one", "two", "independent"]


def test_transaction_failure_and_bad_receipt(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")
    with relay.open("alice") as (alice, _), sqlite3.connect(tmp_path / "alice" / "client.sqlite") as db:
        _ = db.execute("""CREATE TRIGGER fail_chat BEFORE INSERT ON chat_entry
            BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            _ = alice.send_chat(gid, "one")
        assert not relay.uploads and not alice.chat_history(gid)
        _ = db.execute("DROP TRIGGER fail_chat")
        relay.bad_receipt = True
        with pytest.raises(ApiMalformedResponseError):
            _ = alice.send_chat(gid, "one")
        entry, = alice.chat_history(gid)
        assert entry.index is None
        assert alice.sync_chat(gid).received == 0
        assert alice.chat_history(gid)[0].index == 1

    with relay.open("bob") as (bob, _), sqlite3.connect(tmp_path / "bob" / "client.sqlite") as db:
        _ = db.execute("""CREATE TRIGGER fail_chat BEFORE INSERT ON chat_entry
            BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            _ = bob.sync_chat(gid)
        assert not bob.chat_history(gid)
        _ = db.execute("DROP TRIGGER fail_chat")
        assert bob.sync_chat(gid).received == 1


def test_migrate_v4_keeps_staged_membership_and_private_package(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    with relay.open("alice") as (alice, store):
        gid = alice.create_group("Study").id
        invitation_id = _accept(relay, gid, "bob")
        relay.fail_publication = True
        with pytest.raises(ApiTransportError):
            alice.complete_join(invitation_id)
        staged = store.load_staged_membership(gid)
        assert staged is not None
    for user in ("alice", "bob"):
        with sqlite3.connect(tmp_path / user / "client.sqlite") as db:
            _ = db.execute("DROP TABLE chat_entry")
            _ = db.execute("DROP TABLE membership_roster")
            _ = db.execute("ALTER TABLE local_invitation_package ADD COLUMN leaf_private_key BLOB")
            _ = db.execute("PRAGMA user_version = 4")
    with relay.open("alice") as (alice, store):
        assert store.load_staged_membership(gid) == staged
        alice.complete_join(invitation_id)
    with relay.open("bob") as (bob, _):
        assert bob.sync_membership().applied == 1
        assert bob.chat_history(gid) == ()
    with sqlite3.connect(tmp_path / "bob" / "client.sqlite") as db:
        assert db.execute("SELECT name FROM pragma_table_info('local_invitation_package') "
                          + "WHERE name = 'leaf_private_key'").fetchone() is None


def test_pending_recovery_across_roster_change_keeps_one_logical_message(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")
    with relay.open("alice") as (alice, _), relay.open("bob") as (bob, _):
        _ = alice.send_chat(gid, "before addition")

        def add_member() -> None:
            alice.complete_join(_accept(relay, gid, "charlie"))

        relay.before_upload = add_member
        with pytest.raises(ApiHttpError) as error:
            _ = bob.send_chat(gid, "recover me")
        assert error.value.archive_rejection == "epoch-closed"
        rejected, = bob.chat_history(gid)
        assert str(rejected.id) not in relay.archive

    with relay.open("bob") as (bob, _):
        with pytest.raises(ValueError, match="Apply the newer roster"):
            _ = bob.recover_chat(gid, rejected.id)
        assert bob.sync_chat(gid).received == 1
        result = bob.recover_chat(gid, rejected.id)
        assert result.id != rejected.id and result.replaces == rejected.id
        assert result.packet.epoch == 2 and result.index == 2
        assert bob.recover_chat(gid, rejected.id) == result
        assert [item.body for item in bob.chat_history(gid)] == ["before addition", "recover me"]
    with relay.open("alice") as (alice, _):
        assert alice.sync_chat(gid).received == 1
        assert alice.chat_history(gid)[-1].body == "recover me"


def test_v5_migration_keeps_pending_envelope_and_discards_ratchet_state(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay)
    with relay.open("alice") as (alice, _):
        relay.lose_response = True
        with pytest.raises(ApiTransportError):
            _ = alice.send_chat(gid, "before migration")
        pending, = alice.chat_history(gid)
    with sqlite3.connect(tmp_path / "alice" / "client.sqlite") as db:
        _ = db.execute("DROP INDEX chat_replacement")
        _ = db.execute("ALTER TABLE chat_entry DROP COLUMN replaces")
        _ = db.execute("CREATE UNIQUE INDEX pending_chat ON chat_entry(gid) WHERE idx IS NULL")
        _ = db.execute("DROP TABLE membership_roster")
        _ = db.execute("CREATE TABLE chat_epoch (snapshot BLOB)")
        _ = db.execute("PRAGMA user_version = 5")
    with relay.open("alice") as (alice, _):
        assert alice.chat_history(gid) == (pending,)
        assert alice.retry_chat(gid, pending.id).index == 1
        assert relay.uploads[0] == relay.uploads[1]
    with sqlite3.connect(tmp_path / "alice" / "client.sqlite") as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name = 'chat_epoch'").fetchone() is None


def test_demo_capture_two_clients_and_group_independence(tmp_path: Path) -> None:
    relay = ChatRelay(tmp_path)
    gid = joined(relay, "bob")
    with relay.open("alice", True) as (alice, _):
        first = alice.restore_group_state(gid).cipher
        second = alice.restore_group_state(alice.create_group("Study").id).cipher
        assert first.key != second.key and first.nonce != second.nonce
        for count in range(12):
            _ = alice.send_chat(gid, str(count))
        assert alice.chat_epoch(gid) == 1
    for member in ("alice", "bob"):
        with relay.open(member, True) as (backend, _):
            _ = backend.sync_chat(gid)
            raw, _ = backend.capture_chat(gid)
            assert set(cast(dict[str, object], json.loads(raw))) == {"key", "nonce"}
            assert CapturedPair.model_validate_json(raw).cipher() == first
    with relay.open("alice") as (alice, _):
        with pytest.raises(ValueError, match="disabled"):
            _ = alice.capture_chat(gid)
