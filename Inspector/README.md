# Local transcript inspector

Use a dedicated demo database and one inspector process per run. The local backend
sends the environment-configured demo key in X-Demo-Key only to GET /api/groups/
and GET /api/groups/{group_id}/messages. The group list carries display names,
active epochs and committed high-water marks. The second read returns archived
envelopes ordered by transcript_index. Ordinary bearer reads keep their
membership-scoped list of transcript indexes, UUIDs and epochs.

With senders paused, Bob's worker registers the current epoch's receive state.
The local service issues a random token referencing an immutable in-memory capture.
The browser submits the token in a request body. Restarting the service discards
all captures. The capture cutoff includes the last committed index at T. For a
cutoff of seven, #7 is Before T and #8 is After T.

Each row records its boundary label independently of the authenticated result.
Only Decrypted carries recovered text. Authentication failed records a failed
cryptographic check. Could not test covers missing packets or chain context.
Malformed local requests return 422, invalid or expired tokens 401, run/group
mismatches or stale epochs 409, unknown groups 404 and upstream failures 502.

## Launch on CachyOS

From the repository root in Bash, with Docker Compose 2.24.4+, Node 22.12+
(or a newer supported LTS), Python with Tk, and a working desktop display:

```bash
python -m venv /tmp/6200-inspector-venv
source /tmp/6200-inspector-venv/bin/activate
python -m pip install -r Server/requirements-dev.txt -r Client/requirements.txt
npm --prefix Inspector/web ci
npm --prefix Inspector/web run build

export COMPOSE_PROJECT_NAME="inspector-$(date +%s)"
export CHAT_APP_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
export POSTGRES_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
export SERVER_INSPECTOR_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SERVER_INSPECTOR_ENABLED=true SERVER_PUBLIC_SIGNUP_ENABLED=true SERVER_DEMO_IDENTITIES='[]'
compose=(docker compose --env-file /dev/null -f compose.yaml -f Inspector/compose.local.yaml)
"${compose[@]}" up --build -d --wait api
demo_dir="$(mktemp -d)"
env -u SERVER_INSPECTOR_KEY python -m Client.client_runner --mode real --display-name Alice \
  --data-dir "$demo_dir/alice" --server-url http://127.0.0.1:18000 \
  --websocket-url ws://127.0.0.1:18761 &
python -m Client.client_runner --mode real --display-name Bob --inspector-demo \
  --data-dir "$demo_dir/bob" --server-url http://127.0.0.1:18000 \
  --websocket-url ws://127.0.0.1:18762 &
until curl -fsS -o /dev/null http://127.0.0.1:8766/; do sleep 1; done
env -u SERVER_INSPECTOR_KEY xdg-open http://127.0.0.1:8766/
```

Open the page once Bob's window appears. The two desktop clients use fresh local
SQLite stores. Bob hosts the inspector on loopback for the lifetime of his window.
The separate Compose project owns its demo database. The chat API listens on
loopback port 18000. The demo key is generated in the shell and used by the API
and Bob's local inspector. The React bundle uses same-origin requests.

1. In Alice's Groups tab, create a group. Refresh the directory, select Bob and
   invite him. Bob refreshes invitations and accepts. Alice completes the join.
   Bob syncs membership and opens the same group's chat.
2. Alice sends seven messages. Pause both senders. Sync Alice, then Bob, until
   both have applied the rotation. In Bob's chat, click **Capture current
   decryption state**. Verify the summary shows epoch 2 and cutoff #7, then
   click **Copy capture token**.
3. Alice sends two more messages. In the browser choose the group, paste the
   token and click **Try all messages**. Expect #1–#7 Before T with
   **Authentication failed**, and #8–#9 After T with **Decrypted** and their
   original text. Enter 9 and click **Try index** twice. Both attempts should
   return the same message even after Bob syncs his chat.
4. Close the two Tk windows and run `"${compose[@]}" down` in the launching shell
   to stop this rehearsal's services. Bob's capture expires when his process ends.

## Checks

```bash
python -m Server.tools.run_tests
python Client/run_tests.py
python -m pytest -q Security/tests Inspector/tests
npm --prefix Inspector/web test
npm --prefix Inspector/web run build
```

The server runner creates the disposable `chat_demo_migration_test` database in
the repository's default Compose project. From a fresh shell using that project
and the Python environment above, run the PostgreSQL rehearsal with a real
withdrawn Tk window as follows. Omit `RUN_INSPECTOR_TK=1` for headless capture.

```bash
export RUN_POSTGRES_TESTS=1
export SERVER_MIGRATION_TEST_URL="$(python - <<'PY'
import subprocess
from sqlalchemy import URL
def compose(*args):
    return subprocess.check_output(["docker", "compose", *args], text=True).strip()
port = int(compose("port", "db", "5432").rsplit(":", 1)[1])
password = compose("exec", "-T", "db", "printenv", "CHAT_APP_PASSWORD")
print(URL.create("postgresql+psycopg", username="chat_demo_app", password=password,
                 host="127.0.0.1", port=port, database="chat_demo_migration_test").render_as_string(hide_password=False))
PY
)"
RUN_INSPECTOR_TK=1 python -m pytest -q Inspector/tests/test_rehearsal.py
unset SERVER_MIGRATION_TEST_URL RUN_POSTGRES_TESTS
```
