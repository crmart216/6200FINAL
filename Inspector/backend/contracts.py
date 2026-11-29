"""Wire types shared by the isolated demo reader and local inspector."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from .capture import Metadata, Relation
from Server.schemas.archived_message_response import ArchivedMessageResponse


from Server.schemas.demo_group import DemoGroup as DemoGroup


DemoEnvelope = ArchivedMessageResponse

Outcome = Literal["Decrypted", "Authentication failed", "Could not test"]


class InspectionRow(BaseModel):
    transcript_index: int
    message_id: UUID | None = None
    epoch: int | None = None
    relation: Relation
    result: Outcome
    ciphertext: str | None = None
    plaintext: str | None = None


class InspectionResponse(BaseModel):
    capture: Metadata
    rows: list[InspectionRow]
