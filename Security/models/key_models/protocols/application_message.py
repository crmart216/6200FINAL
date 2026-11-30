from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ApplicationMessage:
    """An encrypted body and authenticated header for one roster revision."""

    group_id: str
    epoch: int
    # Retain the archive field name for wire and database compatibility.
    encrypted_sender_data: bytes
    ciphertext: bytes
