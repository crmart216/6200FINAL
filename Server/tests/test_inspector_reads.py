from secrets import token_urlsafe
from types import SimpleNamespace
from uuid import uuid4

from pydantic import SecretStr
from Server.core import demo_read
from .test_message_archive import MESSAGES, packet, setup_group
from .test_user_directory_and_key_packages import alice, bob, client, engine, auth


def test_inspector_scope(client, monkeypatch):
    secret = token_urlsafe()
    config = SimpleNamespace(inspector_enabled=True, inspector_key=SecretStr(secret))
    monkeypatch.setattr(demo_read, "get_settings", lambda: config)
    headers = {"X-Demo-Key": secret}
    groups = "/api/groups/"
    assert client.get(groups, headers=headers).json() == []
    setup_group(client)
    assert client.get(MESSAGES, headers=headers).json() == []
    assert client.get(groups + "unknown/messages", headers=headers).status_code == 404
    for index in (1, 2):
        assert client.put(f"{MESSAGES}/{uuid4()}", headers=auth("alice"), json=packet()).status_code == 200
    rows = client.get(MESSAGES, headers=headers).json()
    assert [r["transcript_index"] for r in rows] == [1, 2]
    assert all(set(r) == {"message_id", "transcript_index", "group_id", *packet()} for r in rows)
    assert client.get(groups, headers=headers).json() == [
        dict(group_id="demo", group_name="Chat", active_epoch=0, last_transcript_index=2)]
    assert client.get(MESSAGES, headers=auth("bob")).status_code == 403
    for path in (groups, MESSAGES):
        for invalid in ({}, {"X-Demo-Key": "invalid"}):
            assert client.get(path, headers=invalid).status_code == 401
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        for method, spec in methods.items():
            if spec.get("security") != [{"HTTPBearer": []}]:
                continue
            url = path.replace("{group_id}", "demo").replace("{epoch}", "1")
            for param in spec.get("parameters", []):
                if param["in"] == "path":
                    url = url.replace("{" + param["name"] + "}", str(uuid4()))
            assert client.request(method, url, headers=headers).status_code == 401
    config.inspector_enabled = False
    for path in (groups, MESSAGES):
        assert client.get(path, headers=headers).status_code == 401
