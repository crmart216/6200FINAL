"""Project applied client state onto the public protocol snapshot fields."""

from hashlib import sha256
from typing import TypedDict

from Security.models.group_models.managed_group_state import ManagedGroupState

from ..models.groups.membership import LeafRoster
from ..models.accounts.user_profile import UserProfile


class SnapshotIdentity(TypedDict):
    id: str
    display_name: str


class SnapshotNode(TypedDict):
    id: int
    parent_id: int | None
    left_id: int | None
    right_id: int | None
    leaf_index: int | None
    occupied: bool | None
    member_id: str | None
    public_key_fingerprint: str | None
    has_private_key: bool
    next_generation: int | None


class ProtocolSnapshot(TypedDict):
    client: SnapshotIdentity
    group: SnapshotIdentity
    epoch: int
    root_id: int | None
    nodes: list[SnapshotNode]


def build_snapshot(
    state: ManagedGroupState, roster: LeafRoster, profile: UserProfile,
) -> ProtocolSnapshot:
    root = state.ratchet_tree.root
    stack = [root] if root is not None else []
    private_node_ids = set(state.private_tree_keys_snapshot())
    nodes: list[SnapshotNode] = []
    while stack:
        node = stack.pop()
        if node.left is not None:
            stack.append(node.left)
        if node.right is not None:
            stack.append(node.right)
        leaf_index = node.node_index // 2 if node.is_leaf() else None
        member_id = roster[leaf_index] if leaf_index is not None else None
        generation = None
        if leaf_index is not None and member_id is not None:
            ratchet = state.get_sender_ratchet(leaf_index)
            if ratchet is not None:
                generation = ratchet.next_generation
            elif state.epoch_secrets is not None:
                generation = 0
        nodes.append({
            "id": node.node_index,
            "parent_id": node.parent.node_index if node.parent is not None else None,
            "left_id": node.left.node_index if node.left is not None else None,
            "right_id": node.right.node_index if node.right is not None else None,
            "leaf_index": leaf_index,
            "occupied": member_id is not None if leaf_index is not None else None,
            "member_id": member_id,
            "public_key_fingerprint": sha256(node.public_key).hexdigest() if node.public_key else None,
            "has_private_key": node.node_index in private_node_ids,
            "next_generation": generation,
        })
    nodes.sort(key=lambda item: item["id"])
    return {
        "client": {"id": profile.id, "display_name": profile.display_name},
        "group": {"id": state.group_id, "display_name": state.title},
        "epoch": state.epoch,
        "root_id": root.node_index if root is not None else None,
        "nodes": nodes,
    }
