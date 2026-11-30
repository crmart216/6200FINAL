"""Open archived envelopes using the supplied group pair."""

from collections.abc import Iterable

from cryptography.exceptions import InvalidSignature, InvalidTag

from Security.models.group_models.group_state import GroupCipher
from Security.models.key_models.protocols.application_message import ApplicationMessage
from Security.services.message_services.message_service import MessageService
from Server.schemas.archived_message_response import ArchivedMessageResponse

from .contracts import DecryptedRow


def decrypt_transcript(cipher: GroupCipher, archive: Iterable[ArchivedMessageResponse]) -> list[DecryptedRow]:
    rows: list[DecryptedRow] = []
    for entry in archive:
        row = DecryptedRow(transcript_index=entry.transcript_index, message_id=entry.message_id)
        packet = ApplicationMessage(entry.group_id, entry.epoch, entry.encrypted_sender_data, entry.ciphertext)
        try:
            row.sender, row.plaintext = MessageService.decrypt(cipher, packet, entry.message_id)
        except (InvalidSignature, InvalidTag):
            row.error = "Authentication failed. Check the group key and nonce."
        except ValueError:
            row.error = "Invalid or unsupported archived envelope."
        rows.append(row)
    return rows
