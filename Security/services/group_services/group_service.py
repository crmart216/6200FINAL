"""Create fixed-key groups and deliver their pair to approved recipients."""

from secrets import token_bytes
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite

from ...models.group_models.group_state import GroupCipher, GroupState
from ...models.key_models.key_package import PrivateKeyPackage, PublicKeyPackage
from ...models.user import User

_WELCOME = Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_128_GCM)
_WELCOME_LABEL = b"6200 fixed group welcome v1/"


class GroupService:
    @staticmethod
    def create_group(creator: User, title: str) -> GroupState:
        return GroupState(uuid4().hex, title, 0, creator.user_id, GroupCipher(token_bytes(32), token_bytes(12)))

    @staticmethod
    def seal_welcome(
        cipher: GroupCipher, founder: Ed25519PrivateKey, recipient: PublicKeyPackage, context: bytes,
    ) -> bytes:
        info = _WELCOME_LABEL + context
        pair = cipher.key + cipher.nonce
        return _WELCOME.encrypt(founder.sign(info + pair) + pair,
                                X25519PublicKey.from_public_bytes(recipient.init_public_key), info=info)

    @staticmethod
    def open_welcome(
        package: PrivateKeyPackage, founder_key: bytes, context: bytes, envelope: bytes,
    ) -> GroupCipher:
        info = _WELCOME_LABEL + context
        signed: bytes = _WELCOME.decrypt(envelope, package.init_private_key, info=info)
        if len(signed) != 64 + 32 + 12:
            raise ValueError("Invalid group key package length.")
        signature, pair = signed[:64], signed[64:]
        Ed25519PublicKey.from_public_bytes(founder_key).verify(signature, info + pair)
        return GroupCipher(pair[:32], pair[32:])
