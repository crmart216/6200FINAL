"""Use the ciphertext archive with the currently applied local epoch."""

from uuid import UUID, uuid4

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from Security.models.group_models.managed_group_state import ManagedGroupState
from Security.models.user import User
from Security.services.message_services.message_service import MessageService, MissingSenderGeneration

from .api_client import ApiClient, ApiHttpError, ApiMalformedResponseError
from .chat import ArchiveEntry, ChatEntry, ChatSync
from .membership_codec import decode_state, encode_state
from .membership_service import MembershipService
from .models.local_identity import LocalIdentity
from .models.membership import LeafRoster
from .state_store import ClientStateStore


class ChatService:
    def __init__(self, store: ClientStateStore, api: ApiClient, membership: MembershipService) -> None:
        self._store: ClientStateStore = store
        self._api: ApiClient = api
        self._membership: MembershipService = membership
        self._messages: MessageService = MessageService()

    def _load(
        self, identity: LocalIdentity, group_id: str
    ) -> tuple[ManagedGroupState, LeafRoster, bytes | None]:
        _, state, roster = self._membership.load(identity, group_id)
        saved = self._store.chat_snapshot(group_id, state.epoch)
        if saved is None:
            return state, roster, None
        restored, saved_roster = decode_state(saved)
        if (restored.group_id, restored.epoch, restored.own_leaf_index, restored.transcript_hash, saved_roster) != (
            state.group_id, state.epoch, state.own_leaf_index, state.transcript_hash, roster,
        ):
            raise ValueError("Stored ratchets do not match the applied group state.")
        return restored, roster, saved

    def send(self, identity: LocalIdentity, token: str, group_id: str, body: str) -> ChatEntry:
        state, roster, before = self._load(identity, group_id)
        if not body.strip():
            raise ValueError("Enter a message.")
        if any(entry.index is None for entry in self._store.chat_entries(group_id)):
            raise ValueError("Retry the pending message before sending another.")
        if state.rotation_due:
            raise ValueError("Epoch rotation is required before sending another message.")
        signer = User(identity.profile.id, identity.profile.display_name,
                      Ed25519PrivateKey.from_private_bytes(identity.signing_private_key))
        packet = self._messages.encrypt(signer, state, body)
        entry = ChatEntry(uuid4(), packet, identity.profile.id, body, None)
        self._store.save_chat(entry, before, encode_state(state, roster))
        return self._upload(token, entry)

    def retry(self, identity: LocalIdentity, token: str, group_id: str, message_id: UUID) -> ChatEntry:
        state, _, _ = self._load(identity, group_id)
        for entry in self._store.chat_entries(group_id):
            if entry.id == message_id and entry.sender == identity.profile.id:
                if entry.index is not None:
                    return entry
                if entry.packet.epoch != state.epoch:
                    raise ValueError("The pending message requires an earlier epoch.")
                return self._upload(token, entry)
        raise ValueError("Unknown outgoing message.")

    def _upload(self, token: str, entry: ChatEntry) -> ChatEntry:
        receipt = self._api.upload_message(token, entry.id, entry.packet)
        self._store.confirm_chat(entry, receipt.index)
        return ChatEntry(entry.id, entry.packet, entry.sender, entry.body, receipt.index)

    def history(self, identity: LocalIdentity, group_id: str) -> tuple[ChatEntry, ...]:
        _ = self._membership.load(identity, group_id)
        return tuple(self._store.chat_entries(group_id))

    def sync(self, identity: LocalIdentity, token: str, group_id: str) -> ChatSync:
        state, _, _ = self._load(identity, group_id)
        known = {entry.id: entry for entry in self._store.chat_entries(group_id)}
        pending: list[ArchiveEntry] = []
        other_epoch: list[UUID] = []
        invalid: list[UUID] = []
        missing_packet: list[UUID] = []
        for ref in self._api.transcript(token, group_id):
            saved = known.get(ref.id)
            if saved is not None and saved.index is not None:
                if saved.index != ref.index or saved.packet.epoch != ref.epoch:
                    invalid.append(ref.id)
            elif ref.epoch == state.epoch:
                pending.append(ref)
            else:
                other_epoch.append(ref.id)

        received = 0
        while pending:
            deferred: list[ArchiveEntry] = []
            for ref in pending:
                try:
                    packet = self._api.retrieve_message(token, group_id, ref)
                except ApiMalformedResponseError:
                    invalid.append(ref.id)
                    continue
                except ApiHttpError as error:
                    if error.status_code != 404:
                        raise
                    missing_packet.append(ref.id)
                    continue
                saved = known.get(ref.id)
                if saved is not None:
                    if saved.packet == packet:
                        self._store.confirm_chat(saved, ref.index)
                    else:
                        invalid.append(ref.id)
                    continue
                state, roster, before = self._load(identity, group_id)
                if ref.epoch != state.epoch:
                    other_epoch.append(ref.id)
                    continue
                try:
                    leaf, body = self._messages.decrypt_with_sender(state, packet)
                except MissingSenderGeneration:
                    deferred.append(ref)
                    continue
                except (ValueError, InvalidSignature, InvalidTag):
                    invalid.append(ref.id)
                    continue
                sender = roster[leaf]
                if sender is None:
                    invalid.append(ref.id)
                    continue
                entry = ChatEntry(ref.id, packet, sender, body, ref.index)
                self._store.save_chat(entry, before, encode_state(state, roster))
                received += 1
            stalled = len(deferred) == len(pending)
            pending = deferred
            if stalled:
                break
        return ChatSync(received, tuple(ref.id for ref in pending),
                        tuple(other_epoch), tuple(invalid), tuple(missing_packet))
