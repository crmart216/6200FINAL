from dataclasses import replace
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidSignature, InvalidTag

from Security.models.user import User
from Security.services.group_services.group_service import GroupService
from Security.services.group_services.key_services.key_package_service import KeyPackageService
from Security.services.message_services.message_service import MessageService


def test_one_independent_pair_per_group(monkeypatch: pytest.MonkeyPatch) -> None:
    draws: list[int] = []

    def generate(length: int) -> bytes:
        draws.append(length)
        return bytes([len(draws)]) * length

    monkeypatch.setattr("Security.services.group_services.group_service.token_bytes", generate)
    alice = User("alice", "Alice")
    first, second = [GroupService.create_group(alice, title) for title in ("First", "Second")]
    for index in range(10):
        mid = uuid4()
        packet = MessageService.encrypt(alice, first, mid, str(index))
        assert MessageService.decrypt(first.cipher, packet, mid) == ("alice", str(index))
    assert draws == [32, 12, 32, 12]
    assert first.cipher.key != second.cipher.key
    assert first.cipher.nonce != second.cipher.nonce


def test_welcome_authenticates_founder_and_binds_recipient_and_context() -> None:
    alice, bob, eve = [User(name, name) for name in ("alice", "bob", "eve")]
    packages = KeyPackageService()
    bob_public, = packages.generate_packages(bob, b"bob", 1)
    eve_public, = packages.generate_packages(eve, b"eve", 1)
    bob_private = bob.private_packages[bob_public.package_id]
    eve_private = eve.private_packages[eve_public.package_id]
    pair = GroupService.create_group(alice, "Group").cipher
    context = b"approved invitation for bob in group A"
    founder_key = alice.signing_key.public_key().public_bytes_raw()
    package = GroupService.seal_welcome(pair, alice.signing_key, bob_public, context)
    assert pair.key not in package and pair.nonce not in package
    assert GroupService.open_welcome(bob_private, founder_key, context, package) == pair
    with pytest.raises(InvalidTag):
        _ = GroupService.open_welcome(eve_private, founder_key, context, package)
    with pytest.raises(InvalidTag):
        _ = GroupService.open_welcome(bob_private, founder_key, b"different context", package)
    with pytest.raises(InvalidSignature):
        _ = GroupService.open_welcome(bob_private, eve.signing_key.public_key().public_bytes_raw(), context, package)


def test_ciphertext_authentication_and_signed_metadata() -> None:
    alice, bob = User("alice", "Alice"), User("bob", "Bob")
    state = GroupService.create_group(alice, "Group")
    mid = uuid4()
    packet = MessageService.encrypt(alice, state, mid, "Verified")
    assert b"alice" not in packet.encrypted_sender_data
    assert b"Verified" not in packet.encrypted_sender_data
    with pytest.raises(ValueError, match="archive envelope"):
        _ = MessageService.decrypt(state.cipher, replace(packet, epoch=1), mid)
    with pytest.raises(ValueError, match="archive envelope"):
        _ = MessageService.decrypt(state.cipher, packet, uuid4())
    with pytest.raises(ValueError, match="signing key"):
        _ = MessageService.decrypt(state.cipher, packet, mid, lambda _: bob.signing_key.public_key().public_bytes_raw())
    with pytest.raises(InvalidTag):
        _ = MessageService.decrypt(state.cipher, replace(packet, ciphertext=b"tampered"), mid)
