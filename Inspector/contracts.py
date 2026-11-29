"""Wire types shared by the isolated demo reader and local inspector."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from Server.schemas.archived_message_response import ArchivedMessageResponse


class DemoGroup(BaseModel):
    group_id: str
    group_name: str
    active_epoch: int
    last_transcript_index: int


DemoEnvelope = ArchivedMessageResponse
Relation = Literal["Before T", "After T"]
Outcome = Literal["Decrypted", "Authentication failed", "Could not test"]


class CaptureMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    run_id: str
    group_id: str
    capturing_member: str
    epoch: int = Field(ge=0)
    captured_at: datetime
    cutoff: int = Field(ge=0)

    def relation(self, transcript_index: int) -> Relation:
        return "Before T" if transcript_index <= self.cutoff else "After T"


class InspectionRow(BaseModel):
    transcript_index: int
    message_id: UUID | None = None
    epoch: int | None = None
    relation: Relation
    result: Outcome
    plaintext: str | None = None


class InspectionResponse(BaseModel):
    capture: CaptureMetadata
    rows: list[InspectionRow]
