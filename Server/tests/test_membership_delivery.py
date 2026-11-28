from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from Security.models.user import User
from Server.models import GroupEpoch, GroupInvitation, MembershipDelivery

from .test_group_invitations import claimed_invitation, new_group
from .test_user_directory_and_key_packages import (
    alice as alice, auth, bob as bob, client as client, engine as engine,
)

pytestmark = pytest.mark.parametrize("engine", ["postgres"], indirect=True)


def test_inbox_is_atomic_recipient_scoped_and_replayable(client: TestClient, bob: User, engine: Engine) -> None:
    inbox = "/api/membership-inbox"
    new_group(client)
    invitation = claimed_invitation(client, "demo", bob)
    delivery_id = str(uuid4())
    artifact = {
        "delivery_id": delivery_id, "recipient_user_id": "bob", "kind": "welcome", "payload": "YWJj",
    }
    base = {"member_user_ids": ["alice", "bob"], "invitation_id": str(invitation)}
    epoch = "/api/groups/demo/epochs/1"

    def publish(item: dict[str, str]) -> int:
        return client.put(epoch, headers=auth("alice"), json={
            **base, "membership": {"leaf_user_ids": ["alice", "bob"], "deliveries": [item]},
        }).status_code

    assert publish({**artifact, "recipient_user_id": "alice"}) == 422
    with Session(engine) as db:
        assert db.get(GroupEpoch, ("demo", 1)) is None
        approved = db.get(GroupInvitation, invitation)
        assert approved is not None and approved.status == "claimed"
        assert db.scalar(select(func.count()).select_from(MembershipDelivery)) == 0

    assert publish(artifact) == 200
    assert publish(artifact) == 200
    assert publish({**artifact, "payload": "ZGVm"}) == 409
    with Session(engine) as db:
        assert db.get(GroupEpoch, ("demo", 1)) is not None
        completed = db.get(GroupInvitation, invitation)
        assert completed is not None and completed.status == "completed"

    expected = [{
        **artifact, "leaf_user_ids": ["alice", "bob"], "epoch": 1, "group_id": "demo",
        "group_name": "demo", "founder_user_id": "alice", "invitation_id": str(invitation),
        "package_id": completed.package_id,
    }]
    assert client.get(inbox).status_code == 401
    assert client.get(inbox, headers=auth("alice")).json() == []
    assert client.get(inbox, headers=auth("bob")).json() == expected
    assert client.get(inbox, headers=auth("bob")).json() == expected
    ack = f"{inbox}/{delivery_id}/ack"
    assert client.put(ack, headers=auth("alice")).status_code == 404
    assert client.put(ack, headers=auth("bob")).status_code == 204
    assert client.put(ack, headers=auth("bob")).status_code == 204
    assert client.get(inbox, headers=auth("bob")).json() == []
    assert publish(artifact) == 200
    assert client.get(inbox, headers=auth("bob")).json() == []

    removal = {"delivery_id": str(uuid4()), "recipient_user_id": "bob", "kind": "removed", "payload": ""}
    next_epoch = "/api/groups/demo/epochs/2"

    def remove(item: dict[str, str]) -> int:
        return client.put(next_epoch, headers=auth("alice"), json={
            "member_user_ids": ["alice"],
            "membership": {"leaf_user_ids": ["alice", None], "deliveries": [item]},
        }).status_code

    assert remove({**removal, "payload": "YWJj"}) == 422
    assert remove({**removal, "delivery_id": delivery_id}) == 409
    assert remove(removal) == 200
    assert client.get(inbox, headers=auth("bob")).json() == [{
        **removal, "leaf_user_ids": ["alice", None], "epoch": 2, "group_id": "demo",
        "group_name": "demo", "founder_user_id": "alice", "invitation_id": None, "package_id": None,
    }]
