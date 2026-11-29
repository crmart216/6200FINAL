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

## Smoke test

1. Register Alice and Bob. Have Alice create a group, invite Bob, and
   complete the join after Bob accepts. Open that group in **Chat** for both
   accounts. Send one message as Alice. Verify Bob sees it automatically.
2. Close Bob's client. Starting with that first message, send six more from
   Alice to reach seven archived messages in the epoch. Alice's client
   syncs after acknowledged sends so the founder can publish rotation.
   Send one more in the next epoch. Relaunch Bob with the same directory
   and URL. Both clients should show eight messages in the same order.
   Click **Sync** again and check that the transcript does not grow.
3. Simulate a failed or lost archive upload response after the local outbox
   write, for example by using a local test proxy that interrupts the
   message PUT response. Confirm that the chat shows a pending row and try
   **Retry** once the API is reachable. If sync has already found the
   receipt, the pending row will already be confirmed. If an exact retry
   reports that its epoch closed, sync the new epoch and use **Recover**.
   Check that only one logical send appears in the transcript.
4. Switch groups while a send or sync is pending. Its result should appear
   only in the conversation that requested it.

The listener accepts one bounded `sync:<group-id>` text frame per connection.
It schedules sync only for locally active groups and coalesces repeated hints.
The authenticated HTTP archive and membership inbox determine which
messages are retrieved. Startup and periodic reconciliation cover missed
hints and reconnects. **Sync** can also be requested manually.

## Protocol visualizer WebSocket

Real-mode clients can serve read-only snapshots on a dedicated WebSocket
at `ws://<bind-host>:<bind-port>/`. Set these variables in the client
process environment.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DEMO_PROTOCOL_WS_ENABLED` | `false` | Set to `true` to start the listener with the real client. Case and surrounding whitespace are ignored. |
| `DEMO_PROTOCOL_WS_BIND_HOST` | `127.0.0.1` | Listener bind host. Use loopback for local observation. |
| `DEMO_PROTOCOL_WS_BIND_PORT` | `8767` | Listener bind port, from 1 through 65535. Give each client a distinct port on the same host. |

The socket accepts native observers and browser origins served from
`localhost`, `127.0.0.1`, or `[::1]` over HTTP or HTTPS. It has no
authentication or TLS, so a non-loopback bind makes the snapshot metadata
available to reachable network clients. Closing the client also closes
the listener and its observer connections.

For example, run Alice from the project root.

```sh
env DEMO_PROTOCOL_WS_ENABLED=true DEMO_PROTOCOL_WS_BIND_HOST=127.0.0.1 DEMO_PROTOCOL_WS_BIND_PORT=8767 \
  python -m Client.client_runner --mode real --server-url http://127.0.0.1:8000 \
  --websocket-url ws://127.0.0.1:8765/chat --data-dir ./client-data/step4c-alice
```

To observe Bob at the same time, use his existing launch arguments above
and set `DEMO_PROTOCOL_WS_ENABLED=true DEMO_PROTOCOL_WS_BIND_PORT=8768`.

### Version 1 frames

Send a UTF-8 JSON text message containing exactly these fields. Use the
group ID shown by **Copy group ID** in the client.

```json
{"version":1,"type":"subscribe","group_id":"GROUP_ID"}
```

The listener serves confirmed groups with active, locally applied state.
Each subscription reads the current local state on the client worker and
returns one snapshot. Send another subscription on the same connection or
after reconnecting to refresh. Version 1 sends replies only in response to
requests.

Every reply includes `version` (integer `1`), `type` (`snapshot` or
`error`), `stream_id` (a UUID unique to the connection), and `sequence`
(an integer starting at 1 and incrementing for every reply, including
errors). A new connection gets a new stream ID and sequence. Resubscribing
on an open connection continues its sequence.

A `snapshot` reply adds the following fields under `snapshot`.

| Field | Meaning |
| --- | --- |
| `client`, `group` | Objects with string `id` and `display_name` fields. |
| `epoch` | Locally applied epoch. |
| `root_id` | Root node ID, or `null` for an empty tree. |
| `nodes` | Tree nodes sorted by numeric node ID, with vacant leaf positions preserved. |

Each node contains exactly these fields.

| Field | Meaning |
| --- | --- |
| `id` | Ratchet tree node index, stable for that position within the group. |
| `parent_id`, `left_id`, `right_id` | Related node IDs, or `null` where the link is absent. |
| `leaf_index` | Zero-based leaf position, or `null` for an internal node. |
| `occupied` | `true` for an occupied leaf, `false` for a vacant leaf, or `null` for an internal node. |
| `member_id` | Roster user ID at an occupied leaf, or `null`. |
| `public_key_fingerprint` | Lowercase SHA-256 hex digest of the public tree key bytes, or `null` for a blank key. |
| `has_private_key` | Boolean recording whether this client holds private tree material at this node. |
| `next_generation` | Local sender ratchet's next generation for an occupied leaf. It is `0` for an unused ratchet with an initialized epoch, or `null` when unavailable or inapplicable. |

An `error` reply adds `code` and `message` strings. Codes are
`invalid_request` for malformed or invalid input, `unsupported_version`,
`unsupported_request`, `unknown_group` for an unavailable local group,
and `snapshot_unavailable` when a local read fails or times out.
Messages over 1 KiB are closed by the WebSocket transport with code 1009.

## Five-client Linux demo

From the project root, keep the existing `.env` database credentials.
For a new checkout, copy `.env.example` to `.env` and set unique,
URL-safe values for `POSTGRES_PASSWORD` and `CHAT_APP_PASSWORD`.
The following fish commands use the current X11 or XWayland session.
Run them as the signed-in desktop user from a graphical terminal.
They assume `xauth` is installed.

```fish
set -gx DEMO_CLIENT_UID (id -u)
set -gx DEMO_CLIENT_GID (id -g)
set -gx DEMO_XAUTHORITY (mktemp /tmp/6200-demo.Xauthority.XXXXXX)
xauth nlist "$DISPLAY" | sed 's/^..../ffff/' | xauth -f "$DEMO_XAUTHORITY" nmerge -
xauth -f "$DEMO_XAUTHORITY" list | count
```

The last command must print at least one entry. If it prints zero, check
`DISPLAY` and `XAUTHORITY` in your graphical session and repeat the
cookie extraction. The dedicated file uses your session cookie, with an
address-family wildcard so the container hostname can differ from the
host. Compose mounts the file and the X11 socket read-only. Run the setup
again after changing desktop sessions if the display or cookie changes.
Keep the same host UID and GID when reusing named volumes.

Enable the demo's public signup and launch the stack from the same terminal.

```fish
set -gx SERVER_PUBLIC_SIGNUP_ENABLED true
set -gx SERVER_DEMO_IDENTITIES '[]'
docker compose config --quiet
docker compose up --build
```

Once the images are built, `docker compose up` launches the same services.
The API waits for migrations, and the clients wait for the API readiness
check. All five clients listen on container port 8765 and reach one another
by service name. Each service has its own named SQLite volume. A fresh
volume automatically registers the configured name. An existing volume
restores its saved account and history. If initial signup fails, the
window shows the error and offers manual retry under the saved pending
name. Ordinary real-mode launches without `--display-name` still offer
manual signup.

### Demo checklist

1. Confirm that Alice, Bob, Edith, Fred, and Greg each have a window and
   that the signed-in name matches the window.
2. As Alice, create a group and invite the others. Accept in each invitee's
   window. In Alice's **Outgoing** invitations, select each accepted
   invitation and click **Complete join**. If needed, click **Sync membership**
   in the invitee's window. Use **Copy group ID** to see the full identifier
   even at the compact window size.
3. Exchange seven messages in the same epoch and send another after the
   founder rotates. Stop a client with `docker compose stop bob` while the
   others continue sending. Bring Bob back with `docker compose up -d bob`
   and check that his chat catches up without duplicate entries.
4. Recreate Bob with `docker compose up -d --force-recreate bob`. Confirm
   that his account and chat history return. Keep the named volumes across
   restarts. `docker compose down -v` would delete them.
