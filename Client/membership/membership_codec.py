"""Versioned encodings for membership artifacts and private local snapshots."""

from json import dumps, loads
from typing import cast
from uuid import UUID

from Security.models.group_models.group_state import GroupCipher, GroupState

from ..models.groups.group_summary import GroupSummary
from ..models.groups.membership import LeafRoster, MembershipArtifact, MembershipPublication


def _encode(document: object) -> bytes:
    return dumps(document, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _document(blob: bytes, versions: tuple[int, ...] = (1,)) -> dict[str, object]:
    try:
        data = _object(cast(object, loads(blob.decode("utf-8"))))
        if _index(data.get("version")) in versions:
            return data
    except (ValueError, RecursionError):
        pass
    raise ValueError("Invalid or unsupported membership encoding.")


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("Invalid membership object.")
    return cast(dict[str, object], value)


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("Invalid membership array.")
    return cast(list[object], value)


def _string(value: object) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("Invalid membership text.")
    return value


def _index(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid membership index.")
    return value


def _binary(value: object, *, length: int | None = None, empty: bool = False) -> bytes:
    if isinstance(value, str):
        try:
            decoded = bytes.fromhex(value)
        except ValueError:
            pass
        else:
            if empty and value == "":
                return b""
            if decoded and decoded.hex() == value and (length is None or len(decoded) == length):
                return decoded
    raise ValueError("Invalid membership key or payload encoding.")


def _roster(value: object) -> LeafRoster:
    return tuple(None if item is None else _string(item) for item in _array(value))


def encode_state(state: GroupState, roster: LeafRoster) -> bytes:
    return _encode({
        "version": 3, "group_id": state.group_id, "title": state.title, "epoch": state.epoch,
        "member_id": state.member_id, "roster": roster,
        "key": state.cipher.key.hex(), "nonce": state.cipher.nonce.hex(),
    })


def decode_state(blob: bytes) -> tuple[GroupState, LeafRoster]:
    data = _document(blob, (3,))
    state = GroupState(_string(data.get("group_id")), _string(data.get("title")), _index(data.get("epoch")),
                       _string(data.get("member_id")),
                       GroupCipher(_binary(data.get("key"), length=32), _binary(data.get("nonce"), length=12)))
    roster = _roster(data.get("roster"))
    if not roster or roster[0] is None or state.member_id not in roster:
        raise ValueError("Invalid local group roster.")
    return state, roster


def roster_context(summary: GroupSummary, epoch: int, roster: LeafRoster, invitation: UUID | None) -> bytes:
    return _encode(["6200 fixed roster v1", summary.id, summary.name, summary.founder_id, epoch,
                    roster, str(invitation) if invitation is not None else None])


def welcome_context(
    summary: GroupSummary, epoch: int, roster: LeafRoster, invitation: UUID, recipient: str, package_id: str,
) -> bytes:
    return _encode([roster_context(summary, epoch, roster, invitation).hex(), recipient, package_id])


def encode_publication(publication: MembershipPublication) -> bytes:
    return _encode({
        "version": 1, "group_id": publication.group_id, "epoch": publication.epoch, "roster": publication.roster,
        "invitation_id": str(publication.invitation_id) if publication.invitation_id is not None else None,
        "deliveries": [
            {"id": str(item.delivery_id), "recipient": item.recipient_user_id, "kind": item.kind,
             "payload": item.payload.hex()} for item in publication.deliveries
        ],
    })


def decode_publication(blob: bytes) -> MembershipPublication:
    data = _document(blob)
    items: list[MembershipArtifact] = []
    for value in _array(data.get("deliveries")):
        item = _object(value)
        kind = item.get("kind")
        if kind not in ("commit", "welcome", "removed"):
            raise ValueError("Invalid membership delivery kind.")
        items.append(MembershipArtifact(
            UUID(_string(item.get("id"))), _string(item.get("recipient")), kind,
            _binary(item.get("payload"), empty=kind == "removed"),
        ))
    invitation = data.get("invitation_id")
    return MembershipPublication(
        _string(data.get("group_id")), _index(data.get("epoch")), _roster(data.get("roster")),
        UUID(_string(invitation)) if invitation is not None else None, tuple(items),
    )
