# Local transcript inspector

Use a fresh, throwaway deployment. Enabling demo archive reads makes all groups
in that deployment available to the local inspector. Each client with
`DEMO_CAPTURE_ENABLED=true` can copy a capture from its active group. The JSON
contains decryption material. Keep it out of files, logs, Git and clipboard
history. Clear the clipboard and close the inspector tab after the demo.

## Launch on CachyOS

Run these commands in Bash from the repository root in a graphical session with
Docker Compose, Python, OpenSSL, xauth and X11 or XWayland. The launcher uses
the existing project .env file. The shell exports below supply fresh credentials
and a new Compose project for this run.

```bash
test -f .env || cp .env.example .env
export COMPOSE_PROJECT_NAME="capture-demo-$(date +%s)"
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
export CHAT_APP_PASSWORD="$(openssl rand -hex 24)"
export SERVER_INSPECTOR_KEY="$(openssl rand -hex 32)"
export SERVER_INSPECTOR_ENABLED=true DEMO_CAPTURE_ENABLED=true
python run_demo.py --mode native
```

In a second terminal, open the inspector with `xdg-open http://127.0.0.1:8766/`.
The web container serves React and proxies requests to the backend. Only the
backend and chat API receive the archive key. Clients read the transcript index
and active epoch with their ordinary membership credentials. Capture also works
with both inspector containers stopped.

## Live protocol view

Open `http://127.0.0.1:8766/visual` in the Inspector container. The
navigation links connect it to the transcript inspector at `/`.
The browser opens two direct WebSocket connections to the demo listeners,
separate from the chat notification sockets. The default addresses are
`ws://127.0.0.1:8767/` and `ws://127.0.0.1:8768/`. Use the loopback URL
for the Inspector page so its browser origin matches the client feed.
When the clients run in containers, publish each enabled demo listener
on a distinct host loopback port and use those addresses in the browser.

For a local rehearsal, run these commands from the repository root on
the same host as the browser, using a fresh demo deployment and the
project Python environment.

```bash
SERVER_PUBLIC_SIGNUP_ENABLED=true docker compose up --build --wait inspector
```

Run Alice and Bob in separate graphical terminals.

```bash
env DEMO_PROTOCOL_WS_ENABLED=true DEMO_PROTOCOL_WS_BIND_PORT=8767 \
  python -m Client.client_runner --mode real --server-url http://127.0.0.1:8000 \
  --display-name Alice --websocket-url ws://127.0.0.1:8770/chat --data-dir "$(mktemp -d)"
```

```bash
env DEMO_PROTOCOL_WS_ENABLED=true DEMO_PROTOCOL_WS_BIND_PORT=8768 \
  python -m Client.client_runner --mode real --server-url http://127.0.0.1:8000 \
  --display-name Bob --websocket-url ws://127.0.0.1:8771/chat --data-dir "$(mktemp -d)"
```

1. Have Alice create a group and add Bob. Let Bob apply the join, then
   use **Copy group ID** and enter that ID in **Live protocol view**.
   The feed supports subscription by ID. Click **Connect** and wait for
   both client rows to show **Live**.
2. Send a message from Alice. The sender trace appears as the archive
   receipt is saved. The receiver card shows **Awaiting receipt** until
   Bob applies the message, and then shows the matching synthetic key.
3. Send six more messages from Alice. To make the independent epoch
   changes easy to see, briefly suspend Bob's native process with
   Ctrl+Z in his terminal before the seventh send. Alice applies the
   new epoch while Bob still shows the old one. Resume Bob with `fg`
   and use **Sync** if needed. The seventh message's trace keeps its
   original epoch while both trees advance. Use **View from** to switch
   between the two local trees.

The browser requests a fresh snapshot on reconnect or after a stream gap.
The feed starts at that snapshot and streams new events. Earlier
messages can be selected from the messages observed during the current
connection session. The key, nonce, and chain display values are synthetic.

## Development and verification

The browser application and its Nginx configuration live in `Inspector/frontend/`.
The Python service and capture contract live in `Inspector/backend/`.
From the repository root, use the project Python environment with the
server, client, and inspector dependencies installed.

```bash
python -m pip install -r requirements.txt -r Client/requirements.txt -r Inspector/backend/requirements.txt
python -m pytest -q -rs Inspector/backend/tests
(cd Inspector/frontend && npm ci && npm test && npm run build)
basedpyright Inspector
docker compose config --quiet
docker compose build inspector inspector-backend
```

The backend can also run directly from the repository root with
`python -m Inspector.backend`. Set `INSPECTOR_SERVER_URL` to the reachable
chat API origin and supply the deployment's `SERVER_INSPECTOR_KEY` for
archive reads. The local Python entry point serves the browser build
from `Inspector/frontend/dist/` when that directory exists.

The automated rotation rehearsal needs a disposable PostgreSQL database
named `chat_demo_migration_test`. Set `RUN_POSTGRES_TESTS=1` and
`SERVER_MIGRATION_TEST_URL` to its SQLAlchemy URL before running the backend
tests. With a graphical display, setting `RUN_INSPECTOR_TK=1` also exercises
the Tk capture button.

## Rehearse the rotation

1. Create a new group in Alice’s client. Invite Bob, accept in Bob’s client,
   complete the join in Alice’s client, then sync membership in Bob’s client.
2. Send seven messages from Alice. Pause sends and sync Alice and Bob until
   both apply the rotation. In Bob’s chat, click **Copy demo capture**. The
   status should show cutoff #7. A stale-epoch message means Bob needs to sync.
3. Send messages eight and nine in the new epoch. Paste the JSON in the
   inspector and click **Inspect transcript**. Rows #1–#7 should show Before T,
   Authentication failed and the archived ciphertext. Rows #8–#9 should show
   After T, Decrypted and the exact text you sent. Click a row to focus its index.
4. Sync Bob and click **Inspect transcript** again with the same JSON. The rows
   should match. Stop the foreground launcher with Ctrl+C.

## Interpreting the report

The cutoff labels every index at or below T as Before T. Authentication decides
the result independently of that label. Every request starts from a fresh copy
of the captured sender chains. A missing generation or unusable envelope can
produce **Could not test**. Both unsuccessful outcomes show the ciphertext string
from the archive when available. Only authenticated messages show plaintext.

Version 1 carries the capturing user, group, applied epoch, timestamp, cutoff,
epoch transcript hash, sender-data secret and per-leaf receive state. Vacancies
are JSON nulls and keys use standard Base64. Treat submitted names, cutoff and
other metadata as claims by the person supplying the capture. There is no shared
deployment identifier. The backend resolves the submitted group ID through its
configured demo archive. The browser keeps the capture and report in page memory.

An invalid or unsupported capture returns HTTP 422, a request over 1 MiB returns
413, an unknown demo group returns 404, and archive access or response failures
return 502. Check the archive key and API availability for a 502.
