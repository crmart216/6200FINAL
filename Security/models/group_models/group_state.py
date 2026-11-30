"""Local state for a fixed-key coursework group."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True, repr=False)
class GroupCipher:
    key: bytes
    nonce: bytes

    def __post_init__(self) -> None:
        if len(self.key) != 32 or len(self.nonce) != 12:
            raise ValueError("Expected a 32-byte group key and a 12-byte nonce.")


@dataclass(frozen=True, slots=True)
class GroupState:
    group_id: str
    title: str
    epoch: int  # Roster revision on the wire.
    member_id: str
    cipher: GroupCipher = field(repr=False)
