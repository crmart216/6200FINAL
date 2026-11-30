"""Copy only the fixed group pair for the coursework inspector."""

from base64 import b64encode
from json import dumps

from Security.models.group_models.group_state import GroupCipher


def encode_capture(cipher: GroupCipher) -> str:
    return dumps({"key": b64encode(cipher.key).decode("ascii"),
                  "nonce": b64encode(cipher.nonce).decode("ascii")}, separators=(",", ":"))
