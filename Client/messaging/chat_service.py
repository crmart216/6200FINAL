"""Read and write application messages through the durable ciphertext archive."""

from dataclasses import replace
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from Security.models.user import User
from Security.services.message_services.message_service import MessageService

from ..membership.membership_service import MembershipService
from ..models.accounts.local_identity import LocalIdentity
from ..models.messaging.chat import ChatEntry, ChatSync
from ..networking.api_client import ApiClient, ApiHttpError, ApiMalformedResponseError
from ..storage.state_store import ClientStateStore


class ChatService:
    def __init__(self, store: ClientStateStore, api: ApiClient, membership: MembershipService) -> None:
        self._store: ClientStateStore = store
        self._api: ApiClient = api
        self._membership: MembershipService = membership

    def send(self, identity: LocalIdentity, token: str, group_id: str, body: str) -> ChatEntry:
        if not body.strip():
            raise ValueError("Enter a message.")
        return self._send(identity, token, group_id, body)

    def _send(self, identity: LocalIdentity, token: str, group_id: str, body: str, replaces: UUID | None = None) -> ChatEntry:
        _, state, _ = self._membership.load(identity, group_id)
        if self._api.archive_status(token, group_id, state.epoch).active_epoch != state.epoch:
            raise ValueError("A newer roster is published. Sync before sending.")
        signer = User(identity.profile.id, identity.profile.display_name,
                      Ed25519PrivateKey.from_private_bytes(identity.signing_private_key))
        mid = uuid4()
        packet = MessageService.encrypt(signer, state, mid, body)
        entry = ChatEntry(mid, packet, identity.profile.id, body, None, replaces)
        _ = self._store.save_chat(entry, state.epoch)
        return self._upload(token, entry)

    def retry(self, identity: LocalIdentity, token: str, group_id: str, message_id: UUID) -> ChatEntry:
        _ = self._membership.load(identity, group_id)
        for entry in self._store.chat_entries(group_id, include_replaced=True):
            if entry.id == message_id and entry.sender == identity.profile.id:
                return entry if entry.index is not None else self._upload(token, entry)
        raise ValueError("Unknown outgoing message.")

    def recover(self, identity: LocalIdentity, token: str, group_id: str, message_id: UUID) -> ChatEntry:
        # Resolve ambiguous receipts using the immutable old envelope first.
        entries = self._store.chat_entries(group_id, include_replaced=True)
        successors = {entry.replaces: entry.id for entry in entries if entry.replaces is not None}
        while message_id in successors:
            message_id = successors[message_id]
        try:
            return self.retry(identity, token, group_id, message_id)
        except ApiHttpError as error:
            if error.archive_rejection != "epoch-closed":
                raise
        for entry in entries:
            if entry.id == message_id and entry.sender == identity.profile.id and entry.index is None:
                _, state, _ = self._membership.load(identity, group_id)
                if state.epoch <= entry.packet.epoch:
                    raise ValueError("Apply the newer roster before recovering this send.")
                return self._send(identity, token, group_id, entry.body, entry.id)
        raise ValueError("The pending message was already replaced.")

    def _upload(self, token: str, entry: ChatEntry) -> ChatEntry:
        receipt = self._api.upload_message(token, entry.id, entry.packet)
        _ = self._store.confirm_chat(entry, receipt.index)
        return replace(entry, index=receipt.index)

    def history(self, identity: LocalIdentity, group_id: str) -> tuple[ChatEntry, ...]:
        _ = self._membership.load(identity, group_id)
        return tuple(self._store.chat_entries(group_id))

    def sync(self, identity: LocalIdentity, token: str, group_id: str) -> ChatSync:
        membership = self._membership.sync(identity, token)
        group, state, _ = self._membership.load(identity, group_id)
        known = {entry.id: entry for entry in self._store.chat_entries(group_id, include_replaced=True)}
        received = 0
        other_epoch: list[UUID] = []
        invalid: list[UUID] = []
        missing_packet: list[UUID] = []
        directory: dict[str, bytes] | None = None

        for ref in self._api.transcript(token, group_id):
            saved = known.get(ref.id)
            if saved is not None and saved.index is not None:
                if saved.index != ref.index or saved.packet.epoch != ref.epoch:
                    invalid.append(ref.id)
                continue
            roster = self._store.roster_at(group.summary, ref.epoch)
            if roster is None or identity.profile.id not in roster or ref.epoch > state.epoch:
                other_epoch.append(ref.id)
                continue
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
            if saved is not None:
                if saved.packet == packet:
                    _ = self._store.confirm_chat(saved, ref.index)
                else:
                    invalid.append(ref.id)
                continue
            if directory is None:
                directory = {user.profile.id: user.signing_public_key for user in self._api.list_users(token)}
            try:
                sender, body = MessageService.decrypt(state.cipher, packet, ref.id, directory.__getitem__)
                if sender not in roster:
                    raise ValueError("Message sender was outside the archived roster.")
            except (KeyError, ValueError, InvalidSignature, InvalidTag):
                invalid.append(ref.id)
                continue
            if self._store.save_chat(ChatEntry(ref.id, packet, sender, body, ref.index), state.epoch):
                received += sender != identity.profile.id

        return ChatSync(received, tuple(other_epoch), tuple(invalid), tuple(missing_packet), membership.deferred)
