from typing import TypedDict
from uuid import UUID
from Security.models.user import User
from copy import deepcopy
from uuid import uuid4

from base64 import b64encode
from Client.demo_capture import freeze
from Client.models.user_profile import UserProfile
from Inspector.backend.inspection import inspect
from Security.tests.test_epoch_rotation import Chat, chat as chat, managed, send, rotate


class Envelope(TypedDict):
    group_id: str
    epoch: int
    ciphertext: str | None
    encrypted_sender_data: bytes
    message_id: UUID
    transcript_index: int


def test_authenticated_independent_attempts(chat: Chat) -> None:
    groups, messages, members, gid = chat
    archive: list[Envelope] = []

    def append(sender: User, body: str) -> None:
        packet = send(messages, members, gid, sender, body)
        archive.append(Envelope(group_id=gid, epoch=packet.epoch, ciphertext=b64encode(packet.ciphertext).decode(),
                            encrypted_sender_data=packet.encrypted_sender_data, message_id=uuid4(),
                            transcript_index=len(archive) + 1))

    for _ in range(7):
        append(members[0], "old")
    _ = rotate(groups, members, gid)
    bob = managed(members[1], gid)
    frozen = freeze(bob, UserProfile("bob", "Bob"), 7)
    append(members[0], "eight")
    append(members[0], "nine")
    append(members[1], "Bob's own send")
    original = deepcopy(archive)
    before = messages.current_receive_chains(bob)
    results = inspect(frozen, archive).rows
    assert [row.result for row in results] == ["Authentication failed"] * 7 + ["Decrypted"] * 3
    assert [row.plaintext for row in results[7:]] == ["eight", "nine", "Bob's own send"]
    for _ in range(2):
        assert inspect(frozen, archive).rows == results
    assert frozen.leaves[0] is not None
    assert archive == original and frozen.leaves[0].next_generation == 0
    after = messages.current_receive_chains(bob)
    assert [vars(r) for r in before] == [vars(r) for r in after]
    ciphertext = archive[7]["ciphertext"]
    assert ciphertext is not None
    bad = archive[7].copy()
    bad["ciphertext"] = b64encode(b"invalid").decode()
    assert inspect(frozen, [bad]).rows[0].result == "Authentication failed"
    missing = archive[7].copy()
    missing["ciphertext"] = None
    assert inspect(frozen, [bad]).rows[0].ciphertext == bad["ciphertext"]
    for entry in (archive[8], missing):
        row, = inspect(frozen, [entry]).rows
        assert row.result == "Could not test" and row.ciphertext == entry["ciphertext"]
