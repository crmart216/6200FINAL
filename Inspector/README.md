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
