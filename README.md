# Forward-Secure Group Messaging Protocol

## Run the demo

Run the demo from the repository root on `Final-Secure-State`.

```sh
python run_demo.py
```

The launcher requires Python 3.10 or newer, a running Docker Engine that can
run Linux containers, and Docker Compose 2.24.4 or newer. Run it as your
desktop user with access to Docker. If you use Docker Desktop, allow Docker
to access the checkout. The first build may need internet access to download
images and packages.

Before the first launch, copy `.env.example` to `.env`. Set
`POSTGRES_PASSWORD` and `CHAT_APP_PASSWORD` to separate random hexadecimal
values. Set `ENABLE_DEMO=true` and give `DEMO_KEY` its own random hexadecimal
value. These settings enable the inspector, the live protocol view, and the
client capture controls. If you already have a demo database, keep its
existing database credentials.

The launcher starts five clients: Alice, Bob, Edith, Fred, and Greg. On
Linux it tries native X11 or XWayland when `xauth` and `xdpyinfo` are available
and the clients can access the display. It falls back to a browser desktop
when the native check fails. On macOS and Windows it uses the browser
desktop. Open the URL printed in the terminal and enter the printed password
if prompted. You can explicitly select the browser desktop with
`python run_demo.py --mode browser`.

Use disposable demo data. The live protocol view and capture controls
intentionally expose decryption material for the demonstration. Keep
captures and message keys out of Git and logs, and clear the clipboard
when finished. Press Ctrl+C in the launcher terminal to stop the demo.

### Demo endpoints

| Endpoint | Purpose |
| --- | --- |
| [http://127.0.0.1:8766/](http://127.0.0.1:8766/) | **Malory's Message Decryption Tool**. Loads the archived transcript from a demo capture and tests captured state or an individual message key against archived messages. |
| [http://127.0.0.1:8766/visual](http://127.0.0.1:8766/visual) | Live protocol view. Shows each connected client's tree, applied epoch, sender generations, and observed message-key derivations. |
| [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | Interactive documentation for the chat API. The clients use this API service for registration, discovery, invitations, membership, and the ciphertext archive. |
| [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json) | Machine-readable API schema. Docker Compose also uses it to check API readiness. |
| `127.0.0.1:15432` | PostgreSQL port published by Compose. It serves the API's database and takes PostgreSQL connections. |
| `http://127.0.0.1:<port>/vnc.html` | Browser desktop for the five client windows. The launcher prints the full URL and chooses a free loopback port by default. |

## Instructor walkthrough

### System and threat model

The launcher provides five clients. The main compromise exercise uses two
active members, Alice and Bob, so message indices and epoch transitions are
easy to follow. The membership exercise expands the same group using the
other demo clients. The group creator can invite or remove members during
a conversation. An invitee accepts before the creator completes the join.
Clients can sync membership to apply the resulting epoch.

Consider a passive network observer who records ciphertext and visible
metadata and later obtains Bob's long-term identity signing key at time T.
Ciphertext and metadata alone do not supply message keys. Bob's signing key
can produce signatures as Bob, subject to the protocol's other authorization
and cryptographic checks. It cannot produce Alice's signatures or derive
Bob's sender chains, so a signing-key-only compromise does not decrypt past
or future messages.

The live decryption exercise models an additional disclosure at the same
time T. **Copy demo capture** exports Bob's active-epoch decryption context,
including his current per-sender receive state. We take the capture
immediately after the first rotation. That capture cannot recover the
earlier epoch. It can decrypt subsequent messages whose generations are
reachable from the captured chains in the captured epoch. The exercise
tests those messages before the next epoch change. Earlier message keys
recorded separately by the live visualizer are used only for the
individual-key test.

### Live comparison

#### 1. Fixed-key build on `Final-Insecure-State`

This part requires the fixed-key implementation on `Final-Insecure-State`.
Use a separate checkout and a fresh Compose project for that branch, and
stop its launcher before starting the secure branch because both use the
same host ports.

1. Launch the insecure build, create a group as Alice, and invite Bob.
   Accept in Bob's client, complete the join in Alice's client, and sync
   Bob. Send messages from both clients and record their transcript indices.
2. Open **Malory's Message Decryption Tool**. Enter the group ID and click
   **Inspect Encrypted Messages** to load the ciphertext.
3. At time T, use the group-state capture control to copy the group key and
   nonce. Enter them in the tool and click **Decrypt**. Confirm that the
   messages sent before T decrypt.
4. Send more messages from Alice and Bob. Reload the transcript and decrypt
   it with the same captured key and nonce. Confirm that the rows on both
   sides of T decrypt without a second capture.
5. Stop the insecure build and start the secure build with fresh demo data.

#### 2. Ratcheted build on `Final-Secure-State`

1. In Alice's client, click **Create group**. In **Directory**, refresh the
   list if needed, select Bob, and click **Invite selected user**. In Bob's
   **Invitations** tab, select the invitation and click **Accept**. Complete
   the join in Alice's client and sync membership in Bob's client. Confirm
   that both clients show the group and its roster.
2. Open the [live protocol view](http://127.0.0.1:8766/visual) before sending
   any messages. In chat, click **Copy group ID**, paste it into the live
   view, and click **Connect**. Use **View as** to switch between Alice and
   Bob and check that they show the same applied epoch.
3. Send the first message as Alice. Select it in the live view and compare
   Alice's sender trace with Bob's receiver trace after Bob receives it.
   Look at the epoch, sender generation, message key, effective nonce, and
   next chain state. Pin the current **Trace epoch** if you want to keep
   this derivation visible during rotation.
4. Send six more messages as Alice. Pause after message **#7** and sync both
   clients until both show the new epoch. If the capture reports a stale
   epoch, sync Bob again.
5. In Bob's chat, click **Copy demo capture**. The cutoff should be **#7**.
   Paste the capture into **Demo capture JSON** in
   [Malory's Message Decryption Tool](http://127.0.0.1:8766/). Keep this
   capture for the rest of the comparison.
6. Send messages **#8** and **#9** as Alice in the new epoch. In the tool,
   click **Inspect Encrypted Messages** with Bob's cutoff-#7 capture still
   in the input. Compare the result with the fixed-key build.

| Transcript indices | Time relative to the capture | Expected result with Bob's cutoff-#7 capture |
| --- | --- | --- |
| #1–#7 | Before T, including the cutoff | **Authentication failed**. The archived ciphertext remains visible. |
| #8–#9 | After T | **Decrypted**. The tool displays the authenticated plaintext. |

### TA-selected message and key test

Keep `/visual` open while the chat runs so it can retain live derivation
traces. Ask the TA to choose a transcript index, then focus its row in
**Malory's Message Decryption Tool**. Identify the row's epoch and its
result under the cutoff-#7 capture.

For an exact-key test, use a capture from the selected row's epoch. If the
TA wants to choose from either epoch, take a separate **Copy demo capture**
after message **#6** and before the seventh send. Keep that capture separate
from the main cutoff-#7 capture. It supplies the earlier epoch context for
the key test. Reload the main cutoff-#7 capture afterward to restore the
before-and-after comparison.

1. In `/visual`, select the TA's message and copy the full **Message key**
   value, including its `v1.` prefix. The value contains the actual AES-GCM
   key and effective nonce from the observed ratchet step.
2. In the transcript tool, load the capture from the selected row's epoch
   and click **Inspect Encrypted Messages**. Paste the copied value into
   **Message key** on the selected row and click **Try key**. The matching
   key and nonce should produce **Decrypted** and show the verified
   plaintext.
3. Copy the key from a different message in the same epoch and try it
   against the selected row. It should report **Authentication failed**.
   For example, use the #8 key on #9, or the #9 key on #8.
4. Repeat the selected-row test using a capture from the other epoch. The
   tool reports **Missing capture context**. This means it lacks the
   epoch context needed to authenticate that row.

### Membership changes and message authentication

After the key test, return `/visual` to the live epoch and continue in the
same secure group.

1. Have Alice invite Edith. Accept in Edith's client, complete the join in
   Alice's client, and sync all three clients. Compare the roster and epoch
   before and after the join in `/visual`. Send a new message and confirm
   Edith receives it. Her new epoch state provides no keys for the
   pre-join ciphertext.
2. In Alice's **Members** tab, select Edith and click
   **Remove selected member**. Sync the clients and send another message.
   Alice and Bob should receive it in the new epoch. Edith is outside that
   epoch and her retained old state cannot decrypt its messages. Any
   plaintext she received while authorized remains known to her.
3. Inspect a successfully decrypted row. **Verified plaintext** means the
   tool authenticated the ciphertext and checked the sender's signature.
   Possession of group decryption material does not supply another
   member's signing key.

Membership updates establish fresh epochs for the resulting roster.
Existing archived ciphertext keeps its original epoch and message index.
The live view shows sender chains advancing within an epoch and fresh
chains appearing after rotation or a membership change.

## Reset the demo

From the same checkout and with the same Compose project configuration, run:

```sh
python reset_demo.py
```

Type the Compose project name shown by the script to confirm. Reset removes
the demo containers and the project's PostgreSQL and client SQLite volumes.
It erases demo accounts, groups, and chat history while preserving `.env`,
source files, and images. Use `python reset_demo.py --dry-run` to review the
volumes first. The next launch creates fresh demo data.

## Run all tests

Use Python 3.12 or newer with Tkinter, and Node.js 20.19+ in the 20.x series
or Node.js 22.12 or newer with npm. From the repository root, run:

```sh
python -m pip install -r requirements.txt -r Client/requirements.txt -r Server/requirements-dev.txt -r Inspector/backend/requirements.txt basedpyright
npm ci --prefix Inspector/frontend
python run_all_tests.py
```

The runner checks the Python suites, Inspector frontend tests and production
build, TypeScript, and repository-wide BasedPyright. Docker Compose and a
local Linux-container engine are required for the Server and Inspector
PostgreSQL integration tests. The runner starts PostgreSQL in a separate
Compose project and cleans up its resources afterward. The live demo can
remain stopped. Set `RUN_INSPECTOR_TK=1` with a graphical display to include
the rehearsal that exercises the Tk capture button.

## Project overview

- `Client/` contains the desktop client, local state, and live protocol feed.
- `Inspector/` contains the transcript tool and live protocol visualizer.
- `Security/` contains the group key schedule, tree updates, and message ratchets.
- `Server/` contains the FastAPI service and PostgreSQL migrations for
  registration, membership delivery, and ciphertext archives.
