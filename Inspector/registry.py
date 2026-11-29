"""Process-local captures for one explicitly enabled demo run."""
from dataclasses import dataclass
from datetime import datetime, timezone
from secrets import token_urlsafe
from threading import Lock
from uuid import uuid4

from Security.models.group_models.managed_group_state import ManagedGroupState
from Security.services.message_services.message_service import MessageService
from .contracts import CaptureMetadata, DemoGroup


class InvalidCapture(ValueError):
    pass


class CaptureMismatch(ValueError):
    pass


@dataclass(frozen=True, repr=False)
class Leaf:
    signing_key: bytes
    chain_secret: bytes
    generation: int


@dataclass(frozen=True, repr=False)
class Capture:
    metadata: CaptureMetadata
    transcript_hash: bytes
    sender_data_secret: bytes
    leaves: tuple[Leaf | None, ...]


class Registry:
    def __init__(self):
        self.run_id = str(uuid4())
        self._captures: dict[str, Capture] = {}
        self._lock = Lock()

    def register(self, state: ManagedGroupState, member: str, group: DemoGroup) -> tuple[str, CaptureMetadata]:
        if state.group_id != group.group_id or state.epoch != group.active_epoch:
            raise CaptureMismatch("Sync the selected group before capturing.")
        secrets = state.epoch_secrets
        if secrets is None:
            raise ValueError("Missing current epoch.")
        metadata = CaptureMetadata(run_id=self.run_id, group_id=group.group_id, capturing_member=member,
                                   epoch=state.epoch, captured_at=datetime.now(timezone.utc),
                                   cutoff=group.last_transcript_index)
        chains = MessageService().current_receive_chains(state)
        leaves = tuple(Leaf(key, chain.chain_secret, chain.next_generation) if key and chain else None
                       for key, chain in zip(state.member_signing_keys, chains, strict=True))
        capture = Capture(metadata, state.transcript_hash, secrets.sender_data_secret, leaves)
        token = token_urlsafe(32)
        with self._lock:
            self._captures[token] = capture
        return token, metadata

    def resolve(self, token: str, group_id: str, run_id: str) -> Capture:
        with self._lock:
            capture = self._captures.get(token)
        if capture is None:
            raise InvalidCapture("Invalid or expired capture token.")
        if (capture.metadata.group_id, capture.metadata.run_id) != (group_id, run_id):
            raise CaptureMismatch("Capture belongs to a different group or run.")
        return capture
