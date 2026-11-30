# Real group chat

Install the client dependencies and run two clients from the project root.
The API must be running and public signup must be enabled for new accounts.
Use separate directories to preserve each user's identity, archive history,
and outbox.

```fish
python -m pip install -r Client/requirements.txt
```

Run Alice and Bob in separate terminals on the same machine.

```fish
python -m Client.client_runner --mode real --server-url http://127.0.0.1:8000 --websocket-url ws://127.0.0.1:8765/chat --data-dir ./client-data/step4c-alice
```

```fish
python -m Client.client_runner --mode real --server-url http://127.0.0.1:8000 --websocket-url ws://127.0.0.1:8766/chat --data-dir ./client-data/step4c-bob
```

The advertised URL tells peers how to contact this client. Real mode listens
on `127.0.0.1` by default and uses the advertised port unless
`--websocket-bind-port` overrides it. The listener expects the advertised
path and query. Keep the launch URL consistent with the address recorded for
the account at signup. A previously registered account can use its existing
URL or update its directory profile before changing addresses.

For separate containers, bind each listener with
`--websocket-bind-host 0.0.0.0` and advertise a hostname reachable by the
other containers, such as `ws://alice:8765/chat` and
`ws://bob:8766/chat` on a shared Docker network. Use the API service's address
in `--server-url`. If port forwarding changes the advertised port, use
`--websocket-bind-port` for the actual container port. A `wss://` advertised
address requires TLS termination in front of the plain WebSocket listener.

## Client package layout

`python -m Client.client_runner` launches the client, and
`python -m Client.run_tests` runs the client test suite. Both entry points
remain at the package root.

| Directory | Purpose |
| --- | --- |
| `backend/` | Real client orchestration and the in-memory prototype backend. |
| `ui/` | Tkinter views, signup worker, and conversation controls. |
| `networking/` | HTTP API client and peer WebSocket sync notifications. |
| `messaging/` | Encrypted chat, archive synchronization, and outbox retries. |
| `membership/` | Group membership transitions and their versioned encodings. |
| `identity/` | Local identity creation and signing of registration proofs. |
| `storage/` | SQLite persistence. |
| `inspection/` | Demo capture of the group key and nonce. |
| `models/` | Account and registration records in `accounts/`, group and roster state in `groups/`, invitation data in `invitations/`, chat and archive records in `messaging/`, and client event types in `events/`. |
| `tests/` | Client unit and integration coverage. |

## Smoke test

1. Register two clients with separate data directories. Have Alice create
   a group and invite Bob. Complete the join after Bob accepts. Open chat in
   both clients and check that each sees messages from the other.
2. Close Bob and send more messages as Alice. Restart Bob with the same
   directory and URL. Compare the ordered histories and click **Sync** again
   to confirm the transcript stays the same.
3. After a lost upload response, use **Retry** to resend the saved envelope.
   If a roster change closed its revision before the server accepted it,
   sync membership and use **Recover**. This leaves one logical send.
4. Enable the demo with `ENABLE_DEMO=true` and a shared `DEMO_KEY` to show
   **Copy demo capture**. Follow the [Inspector rehearsal](../Inspector/README.md).

The peer listener accepts one bounded `sync:<group-id>` text frame per
connection. It schedules sync for locally active groups and coalesces repeated
hints. Authenticated HTTP reads determine which messages are retrieved.
Startup and periodic reconciliation cover missed hints and reconnects.
