from uuid import UUID

from pydantic import BaseModel


class DecryptedRow(BaseModel):
    transcript_index: int
    message_id: UUID
    sender: str | None = None
    plaintext: str | None = None
    error: str | None = None
