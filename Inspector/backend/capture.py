"""Decode the copyable fixed key and nonce used by the coursework capture."""

from base64 import b64decode, b64encode
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from Security.models.group_models.group_state import GroupCipher


def _decode(value: str, label: str, length: int) -> bytes:
    try:
        raw = b64decode(value, validate=True)
        if len(raw) == length and b64encode(raw).decode("ascii") == value:
            return raw
    except ValueError:
        pass
    raise ValueError(f"Enter a standard Base64 {label} encoding {length} bytes.")


class CapturedPair(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    key: str = Field(repr=False)
    nonce: str = Field(repr=False)

    def cipher(self) -> GroupCipher:
        return GroupCipher(_decode(self.key.strip(), "key", 32), _decode(self.nonce.strip(), "nonce", 12))
