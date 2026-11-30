import json

import pytest

from typing import cast

from Client.inspection.demo_capture import encode_capture
from Inspector.backend.capture import CapturedPair
from Security.models.group_models.group_state import GroupCipher


def test_capture_only_contains_the_group_pair() -> None:
    cipher = GroupCipher(bytes(32), bytes(12))
    encoded = encode_capture(cipher)
    assert set(cast(dict[str, object], json.loads(encoded))) == {"key", "nonce"}
    assert CapturedPair.model_validate_json(encoded).cipher() == cipher


@pytest.mark.parametrize(("field", "value"), [("key", "bad"), ("nonce", "YQ=="), ("key", "é")])
def test_invalid_base64_or_length_has_a_safe_error(field: str, value: str) -> None:
    pair = CapturedPair.model_validate_json(encode_capture(GroupCipher(bytes(32), bytes(12))))
    invalid = CapturedPair.model_validate({**pair.model_dump(), field: value})
    with pytest.raises(ValueError, match=field):
        _ = invalid.cipher()
