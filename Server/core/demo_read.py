from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials

from .config import get_settings
from .dependencies import bearer

DemoKey = Annotated[str | None, Depends(APIKeyHeader(name="X-Demo-Key", auto_error=False))]
OptionalBearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def require_demo(key: str | None) -> None:
    if key:
        settings = get_settings()
        expected = settings.inspector_key
        if settings.inspector_enabled and expected and compare_digest(
            expected.get_secret_value().encode(), key.encode()
        ):
            return
    raise HTTPException(401, "Invalid demo credential")
