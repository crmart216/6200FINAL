import pytest

from Security.tests.test_epoch_rotation import chat, managed, send
from Inspector.contracts import DemoGroup
from Inspector.registry import CaptureMismatch, InvalidCapture, Registry


def test_frozen_run_and_group(chat):
    _, messages, members, gid = chat
    state = managed(members[1], gid)
    group = DemoGroup(group_id=gid, group_name="demo", active_epoch=state.epoch, last_transcript_index=7)
    registry = Registry()
    token, meta = registry.register(state, "bob", group)
    frozen = registry.resolve(token, gid, meta.run_id)
    send(messages, members, gid, members[0], "after")
    assert state.epoch_message_count == 1 and frozen.leaves[0].generation == 0
    assert registry.resolve(token, gid, meta.run_id) is frozen
    with pytest.raises(InvalidCapture):
        registry.resolve("invalid", gid, meta.run_id)
    for group_id, run in [(gid, "other"), ("other", meta.run_id)]:
        with pytest.raises(CaptureMismatch):
            registry.resolve(token, group_id, run)
    with pytest.raises(CaptureMismatch, match="Sync"):
        registry.register(state, "bob", group.model_copy(update={"active_epoch": state.epoch + 1}))
