"""The fixed-pair application message format for the coursework demo."""

from collections.abc import Callable
from json import dumps, loads
from typing import cast
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ...models.group_models.group_state import GroupCipher, GroupState
from ...models.key_models.protocols.application_message import ApplicationMessage
from ...models.user import User

_FORMAT = "6200 fixed application v1"


def _header(group_id: str, epoch: int, message_id: UUID) -> bytes:
    return dumps([_FORMAT, group_id, epoch, str(message_id)], separators=(",", ":")).encode()


class MessageService:
    @staticmethod
    def encrypt(sender: User, state: GroupState, message_id: UUID, body: str) -> ApplicationMessage:
        if sender.user_id != state.member_id:
            raise ValueError("Sender does not own this local group state.")
        key = sender.signing_key.public_key().public_bytes_raw()
        header = _header(state.group_id, state.epoch, message_id)
        payload = dumps([sender.user_id, key.hex(), body], separators=(",", ":")).encode()
        signed = sender.signing_key.sign(header + payload) + payload
        ciphertext = AESGCM(state.cipher.key).encrypt(state.cipher.nonce, signed, header)
        return ApplicationMessage(state.group_id, state.epoch, header, ciphertext)

    @staticmethod
    def decrypt(
        cipher: GroupCipher, packet: ApplicationMessage, message_id: UUID,
        trusted_signing_key: Callable[[str], bytes] | None = None,
    ) -> tuple[str, str]:
        header = _header(packet.group_id, packet.epoch, message_id)
        if packet.encrypted_sender_data != header:
            raise ValueError("Message header does not match the archive envelope.")
        signed = AESGCM(cipher.key).decrypt(cipher.nonce, packet.ciphertext, header)
        signature, payload = signed[:64], signed[64:]
        decoded = cast(object, loads(payload))
        if not isinstance(decoded, list):
            raise ValueError("Invalid message payload.")
        sender, signing_key, body = cast(list[object], decoded)
        if not isinstance(sender, str) or not sender or not isinstance(signing_key, str) or not isinstance(body, str):
            raise ValueError("Invalid message payload.")
        public_key = bytes.fromhex(signing_key)
        if trusted_signing_key is not None and public_key != trusted_signing_key(sender):
            raise ValueError("Message signing key does not match the sender.")
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, header + payload)
        return sender, body
