"""Allowlisted visualization events and a bounded local event history."""

from collections import deque
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice, zip_longest
from json import dumps
from threading import Lock
from typing import Literal, NotRequired, TypedDict
from uuid import UUID

from Inspector.backend.capture import encode_message_key
from Security.services.message_services.message_service import MessageKey

from .models.membership import LeafRoster
from .protocol_snapshot import ProtocolSnapshot, SnapshotNode


class ChainSample(TypedDict):
    generation: int
    value: str


class DerivationTrace(TypedDict):
    kind: Literal["synthetic"]
    input_chain: ChainSample
    message_key: str
    nonce: str
    next_chain: ChainSample


class MessageEvent(TypedDict):
    type: Literal["message_sent", "message_received"]
    group_id: str
    message_id: str
    epoch: int
    sender_leaf: int | None
    generation: int | None
    transcript_index: int | None
    trace: DerivationTrace | None
    demo_message_key: NotRequired[str]


class MembershipChange(TypedDict):
    leaf_index: int
    previous_member_id: str | None
    member_id: str | None


class EpochEvent(TypedDict):
    type: Literal["epoch_applied"]
    group_id: str
    previous_epoch: int | None
    epoch: int
    snapshot: ProtocolSnapshot | None
    changed_public_node_ids: list[int] | None
    membership_changes: list[MembershipChange] | None


type ProtocolEvent = MessageEvent | EpochEvent


def _sample(label: str, group_id: str, epoch: int, leaf: int, generation: int,
            message_id: str | None = None) -> str:
    context = dumps(["6200 visualizer samples v1", label, group_id, epoch, leaf, generation, message_id],
                    ensure_ascii=True, separators=(",", ":"))
    return sha256(context.encode("ascii")).hexdigest()


def message_event(
    kind: Literal["message_sent", "message_received"], group_id: str, message_id: UUID,
    epoch: int, leaf: int | None, generation: int | None, index: int | None,
    material: MessageKey | None = None,
) -> MessageEvent:
    mid = str(message_id)
    trace: DerivationTrace | None = None
    if leaf is not None and generation is not None:
        trace = {
            "kind": "synthetic",
            "input_chain": {"generation": generation, "value": _sample("chain", group_id, epoch, leaf, generation)},
            "message_key": _sample("message_key", group_id, epoch, leaf, generation, mid)[:32],
            "nonce": _sample("nonce", group_id, epoch, leaf, generation, mid)[:24],
            "next_chain": {"generation": generation + 1,
                           "value": _sample("chain", group_id, epoch, leaf, generation + 1)},
        }
    event: MessageEvent = {"type": kind, "group_id": group_id, "message_id": mid, "epoch": epoch,
                           "sender_leaf": leaf, "generation": generation, "transcript_index": index, "trace": trace}
    if material is not None:
        event["demo_message_key"] = encode_message_key(material)
    return event


def _public_nodes(snapshot: ProtocolSnapshot) -> dict[int, tuple[int | str | None, ...]]:
    def public_fields(node: SnapshotNode) -> tuple[int | str | None, ...]:
        return node["parent_id"], node["left_id"], node["right_id"], node["public_key_fingerprint"]

    return {node["id"]: public_fields(node) for node in snapshot["nodes"]}


def epoch_event(
    group_id: str, previous_epoch: int | None, epoch: int,
    previous: ProtocolSnapshot | None, snapshot: ProtocolSnapshot | None,
    previous_roster: LeafRoster | None, roster: LeafRoster,
) -> EpochEvent:
    changed_nodes = None
    if previous is not None and snapshot is not None:
        before, after = _public_nodes(previous), _public_nodes(snapshot)
        changed_nodes = sorted(node_id for node_id in before.keys() | after.keys()
                               if before.get(node_id) != after.get(node_id))
    membership_changes: list[MembershipChange] | None = None
    if previous_roster is not None:
        membership_changes = [
            {"leaf_index": leaf, "previous_member_id": old, "member_id": new}
            for leaf, (old, new) in enumerate(zip_longest(previous_roster, roster))
            if old != new
        ]
    return {"type": "epoch_applied", "group_id": group_id, "previous_epoch": previous_epoch,
            "epoch": epoch, "snapshot": snapshot, "changed_public_node_ids": changed_nodes,
            "membership_changes": membership_changes}


@dataclass(frozen=True, slots=True)
class SnapshotStart:
    snapshot: ProtocolSnapshot
    cursor: int


class ProtocolFeed:
    """One client's bounded event ring. Network I/O never holds its lock."""

    def __init__(self, capacity: int = 64, *, capture_message_keys: bool = False) -> None:
        if capacity < 1:
            raise ValueError("Protocol feed capacity must be positive.")
        self._events: deque[ProtocolEvent] = deque(maxlen=capacity)
        self._cursor: int = 0
        self._lock: Lock = Lock()
        self.capture_message_keys: bool = capture_message_keys

    def publish(self, event: ProtocolEvent) -> None:
        with self._lock:
            self._events.append(event)
            self._cursor += 1

    def cursor(self) -> int:
        with self._lock:
            return self._cursor

    def after(self, cursor: int, group_id: str) -> tuple[int, list[ProtocolEvent] | None]:
        with self._lock:
            end = self._cursor
            if cursor == end:
                return end, []
            start = end - len(self._events)
            if cursor < start:
                return end, None
            events = list(islice(self._events, cursor - start, None))
        return end, [event for event in events if event["group_id"] == group_id]
