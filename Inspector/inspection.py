from uuid import UUID

from cryptography.exceptions import InvalidSignature, InvalidTag
from pydantic import BaseModel, Field, SecretStr, ValidationError

from Security.models.group_models.group_state import SenderRatchet
from Security.models.key_models.protocols.application_message import ApplicationMessage
from Security.services.message_services.message_service import MessageService, MissingSenderGeneration
from .contracts import DemoEnvelope, InspectionResponse, InspectionRow
from .registry import Capture


class Attempt(BaseModel):
    token: SecretStr
    group_id: str
    run_id: str
    transcript_index: int | None = Field(default=None, gt=0, le=2**63 - 1)


class ArchiveEntry(BaseModel):
    transcript_index: int = Field(gt=0)
    epoch: int | None = None
    message_id: UUID | None = None


def inspect(capture: Capture, archive: list, index: int | None) -> InspectionResponse:
    meta = capture.metadata
    chains = {i: SenderRatchet(leaf.chain_secret, leaf.generation)
              for i, leaf in enumerate(capture.leaves) if leaf}
    messages = MessageService()
    rows: dict[int, InspectionRow] = {}
    pending = []

    def sender(leaf: int) -> tuple[bytes, SenderRatchet]:
        chain = chains[leaf]
        return capture.leaves[leaf].signing_key, chain

    for item in archive:
        entry = ArchiveEntry.model_validate(item)
        number = entry.transcript_index
        if number in rows:
            raise ValueError("Duplicate transcript index.")
        rows[number] = InspectionRow(**entry.model_dump(), relation=meta.relation(number), result="Could not test")
        try:
            envelope = DemoEnvelope.model_validate(item)
        except ValidationError:
            continue
        if envelope.group_id == meta.group_id and envelope.ciphertext and envelope.encrypted_sender_data:
            packet = ApplicationMessage(envelope.group_id, envelope.epoch, envelope.encrypted_sender_data,
                                        envelope.ciphertext)
            pending.append((number, packet))

    if index is not None:
        target = rows.get(index)
        replay_epoch = meta.epoch if target and target.epoch == meta.epoch else None
        pending = [(number, packet) for number, packet in pending
                   if number == index or packet.epoch == replay_epoch]

    # Archive order may differ from sender generation order. Retry only gaps
    # when another verified envelope advanced a chain in the previous pass.
    while pending:
        deferred = []
        progressed = False
        for number, packet in pending:
            row = rows[number]
            try:
                leaf, text, chain = messages.open_envelope(packet, capture.transcript_hash,
                                                           capture.sender_data_secret, sender)
            except MissingSenderGeneration:
                deferred.append((number, packet))
            except (InvalidTag, InvalidSignature):
                row.result = "Authentication failed"
            except (KeyError, ValueError):
                continue
            else:
                if packet.epoch == meta.epoch:
                    chains[leaf] = chain
                    row.result, row.plaintext = "Decrypted", text
                    progressed = True
        if not progressed:
            break
        pending = deferred

    if index is None:
        selected = [rows[i] for i in sorted(rows)]
    else:
        selected = [rows.get(index) or InspectionRow(transcript_index=index, relation=meta.relation(index),
                                                     result="Could not test")]
    return InspectionResponse(capture=meta, rows=selected)
