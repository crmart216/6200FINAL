from copy import deepcopy
from uuid import uuid4

from Inspector.contracts import DemoGroup
from Inspector.inspection import inspect
from Inspector.registry import Registry
from Security.tests.test_epoch_rotation import chat, managed, send, rotate


def test_authenticated_independent_attempts(chat):
    groups, messages, members, gid = chat
    archive = []

    def append(sender, body):
        packet = send(messages, members, gid, sender, body)
        archive.append(dict(group_id=gid, epoch=packet.epoch, ciphertext=packet.ciphertext,
                            encrypted_sender_data=packet.encrypted_sender_data, message_id=uuid4(),
                            transcript_index=len(archive) + 1))

    for _ in range(7):
        append(members[0], "old")
    rotate(groups, members, gid)
    bob = managed(members[1], gid)
    registry = Registry()
    token, meta = registry.register(bob, "bob", DemoGroup(group_id=gid, group_name="Demo",
                                    active_epoch=bob.epoch, last_transcript_index=7))
    frozen = registry.resolve(token, gid, meta.run_id)
    append(members[0], "eight")
    append(members[0], "nine")
    append(members[1], "Bob's own send")
    original = deepcopy(archive)
    before = messages.current_receive_chains(bob)
    results = inspect(frozen, archive, None).rows
    assert [row.result for row in results] == ["Authentication failed"] * 7 + ["Decrypted"] * 3
    assert [row.plaintext for row in results[7:]] == ["eight", "nine", "Bob's own send"]
    for _ in range(2):
        assert inspect(frozen, archive, 9).rows == [results[8]]
    assert archive == original and frozen.leaves[0].generation == 0
    after = messages.current_receive_chains(bob)
    assert [vars(r) for r in before] == [vars(r) for r in after]
    bad = archive[7] | {"ciphertext": archive[7]["ciphertext"] + b"x"}
    assert inspect(frozen, [bad], 8).rows[0].result == "Authentication failed"
    for rows, index in [([], 42), ([archive[8]], 9), ([archive[7] | {"ciphertext": None}], 8)]:
        row, = inspect(frozen, rows, index).rows
        assert row.result == "Could not test" and row.plaintext is None
