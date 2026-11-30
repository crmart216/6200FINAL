# Forward-Secure Group Messaging Protocol

## Run the demo

Use Python 3.10 or newer, a running Docker Engine with Linux container
support, and Docker Compose 2.24.4 or newer. Run as your desktop user with
Docker access. With Docker Desktop, allow access to the checkout. The
first build may need internet access.

### Enable the demo in `.env`

From the repository root on `Final-Insecure-State`, copy `.env.example` to
`.env` if it does not already exist. On Linux or macOS, run
`cp .env.example .env`. In PowerShell, run
`Copy-Item .env.example .env`.

Open a Python shell by running `python`, then enter these lines. Each call
prints a separate URL-safe value generated from 32 random bytes.

```python
import secrets
print(secrets.token_urlsafe(32))  # POSTGRES_PASSWORD
print(secrets.token_urlsafe(32))  # CHAT_APP_PASSWORD
print(secrets.token_urlsafe(32))  # DEMO_KEY
```

Exit the Python shell with `exit()`. Edit `.env` in the repository root,
replace the placeholder values with the generated values, and **set
`ENABLE_DEMO=true`**. Keep the existing database passwords if the demo
database has already been initialized.

```dotenv
POSTGRES_PASSWORD=<first generated value>
CHAT_APP_PASSWORD=<second generated value>
ENABLE_DEMO=true
DEMO_KEY=<third generated value>
```

Save `.env`, then run the demo from the repository root:

```sh
python run_demo.py
```

### What the `.env` settings do

| Setting | Purpose |
| --- | --- |
| `POSTGRES_PASSWORD` | Password for the PostgreSQL administrator used to initialize the demo database. |
| `CHAT_APP_PASSWORD` | Password for the application database user. Compose uses it to build the server's database URL. |
| `ENABLE_DEMO` | Set to `true` to enable the Inspector and client capture controls. |
| `DEMO_KEY` | Shared secret used by the demo services for Inspector access. Use a separate value for each branch's isolated demo. |
| `SERVER_PUBLIC_SIGNUP_ENABLED` | The launcher enables signup for this run so the five clients can register. |
| `SERVER_DEMO_IDENTITIES` | Optional preconfigured identities. Leave the template entry alone for a normal launcher run, which defaults to an empty list of preconfigured identities. |

The launcher starts five clients: Alice, Bob, Edith, Fred, and Greg. On
Linux it tries native X11 or XWayland when `xauth` and `xdpyinfo` are available
and the clients can access the display. It falls back to a browser desktop
when the native check fails. On macOS and Windows it uses the browser
desktop. Open the URL printed in the terminal and enter the printed password
if prompted. You can explicitly select the browser desktop with
`python run_demo.py --mode browser`.

Use disposable demo data. The capture control intentionally exposes the group's
key and nonce for the demonstration. Keep captures out of Git and logs, and clear the clipboard
when finished. Press Ctrl+C in the launcher terminal to stop the demo.

The default Compose project is `6200-insecure`. Use fresh volumes for
this build and a separate Compose project for the secure comparison.

### Demo endpoints

| Endpoint | Purpose |
| --- | --- |
| [http://127.0.0.1:8766/](http://127.0.0.1:8766/) | **Malory's Message Decryption Tool**. Loads a group's archived ciphertext by group ID and decrypts it with the captured group key and nonce. |
| [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | Interactive documentation for the chat API. The clients use this API service for registration, discovery, invitations, membership, and the ciphertext archive. |
| [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json) | Machine-readable API schema. Docker Compose also uses it to check API readiness. |
| `127.0.0.1:15432` | PostgreSQL port published by Compose. It serves the API's database and takes PostgreSQL connections. |
| `http://127.0.0.1:<port>/vnc.html` | Browser desktop for the five client windows. The launcher prints the full URL and chooses a free loopback port by default. |

## Instructor walkthrough

### Mandatory failure case on `Final-Insecure-State`

Each group uses **one AES-256-GCM key and one fixed nonce** for its entire
lifetime. All members use that pair for every chat message. At time **T**,
simulate disclosing the group's key and nonce from Greg's client to a
passive observer who has recorded the ciphertext.

1. Launch the demo and create a group as Alice. Invite Bob, Edith, Fred,
   and Greg. For each invitation, have the invitee click **Accept**, then
   have Alice click **Complete join**. Sync membership and confirm all
   five members are active.
2. Send one message at a time as Alice, Bob, Edith, Fred, Greg, Alice,
   and Bob. Confirm the first seven messages have transcript indices
   **#1–#7**.
3. At **T**, after #7 and before #8, open
   [Malory's Message Decryption Tool](http://127.0.0.1:8766/). Use
   **Copy group ID** in chat, paste it into the tool, and click
   **Inspect Encrypted Messages**. In Greg's chat, click **Copy demo
   capture**, then paste the copied JSON into the tool's **Group key**
   field. This fills both **Group key** and **Nonce**. Click **Decrypt**
   and confirm that #1–#7 display plaintext.
4. Send five more messages, one from each member in the same order as
   the first five. Click **Inspect Encrypted Messages** again to reload
   the transcript. Use the **same captured key and nonce** and click
   **Decrypt**. Confirm that every row from **#1 through #12** decrypts.

| Transcript indices | Time relative to T | Result with the single captured group key and nonce |
| --- | --- | --- |
| #1–#7 | Before T | All messages decrypt. |
| #8–#12 | After T | All messages decrypt using the same pair. |

Stop the insecure launcher with Ctrl+C to free the shared host ports.
Continue with the [ratcheted walkthrough on `Final-Secure-State`](https://github.com/crmart216/6200FINAL/blob/Final-Secure-State/README.md#2-ratcheted-build-on-final-secure-state)
in its separate checkout and Compose project. Take the secure capture
after the rotation at #7. It opens the post-T messages in the captured
epoch while the pre-T messages remain encrypted under the earlier epoch.

## Reset the demo

Run this command from the same checkout with the same Compose project configuration.

```sh
python reset_demo.py
```

Type the Compose project name shown by the script to confirm. Reset stops and
removes the demo containers, including any generated browser desktop container.
It removes the project's PostgreSQL volume and the five clients' SQLite
volumes, erasing demo accounts, groups, and chat history. It preserves `.env`,
images, source and other bind-mounted files, and other volumes such as the
browser display socket. Other Compose projects keep their resources.
The next launch creates fresh demo data. Use `python reset_demo.py --dry-run`
to review the data volumes before resetting.

## Run all tests

Use a Python 3.12 or newer project environment with Tkinter installed,
and Node.js 20.19+ in the 20.x series or Node.js 22.12 or newer with npm.
Run these commands from the repository root.

```sh
python -m pip install -r requirements.txt -r Client/requirements.txt -r Server/requirements-dev.txt -r Inspector/backend/requirements.txt basedpyright
npm ci --prefix Inspector/frontend
python run_all_tests.py
```

The runner also needs Docker Compose and access to a local Linux-container
engine for the required Server and Inspector PostgreSQL integration tests.
It starts only PostgreSQL under a unique Compose project, publishes a free
loopback port, and removes the test containers, network, and volumes after
the run. A failure to start PostgreSQL leaves the live tests blocked and
returns a nonzero exit status. The live demo does not need to be running.
Tk window tests use a graphical display when one is available. Set
`RUN_INSPECTOR_TK=1` with a graphical display to also exercise the
Inspector rehearsal through its Tk capture button.

The runner runs the root, Client, Server, Security, and Inspector Python
suites, the Inspector frontend tests and production build with TypeScript
checking, and repository-wide BasedPyright. Any failed check makes the run
exit nonzero.

## Project overview

This branch is the intentionally insecure coursework build. Each group
uses one fixed key and nonce for its lifetime. Disclosing the pair at T
allows the Inspector to open archived messages from before and after T,
including ciphertext sent after a member's removal.

- `Client/` contains the desktop client, local state, and demo capture.
- `Inspector/` contains the browser tool for inspecting and decrypting archived ciphertext.
- `Security/` contains the fixed-pair cipher and authenticated invitation packaging.
- `Server/` contains the FastAPI service and PostgreSQL migrations for
  registration, membership delivery, and ciphertext archives.
