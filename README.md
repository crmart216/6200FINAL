# Forward-Secure Group Messaging Protocol

## Run the demo

Run this command from the repository root.

```sh
python run_demo.py
```

Use Python 3.10 or newer and a running local Docker Engine that can run Linux
containers, with Docker Compose 2.24.4 or newer. Run as your desktop user with
access to Docker. On Docker Desktop, allow Docker to access the checkout.
The demo uses host ports 8000, 8766, and 15432. The first build may need Internet
access to download images and packages.

For a new checkout, copy `.env.example` to `.env` and replace
`POSTGRES_PASSWORD` and `CHAT_APP_PASSWORD` with separate random hexadecimal
passwords. Set `ENABLE_DEMO=true` and set `DEMO_KEY` to a separate random
hexadecimal value to enable the Inspector and client capture controls.
Keep existing credentials for an existing demo database. The launcher
enables signup for the five demo clients.

On Linux the launcher tries native X11 or XWayland when `xauth` and
`xdpyinfo` are available and the clients can access the display. It falls
back to the browser desktop when the native check fails. On macOS and Windows
it uses the browser desktop. Open the printed desktop URL and use the printed
password if prompted. With the Inspector enabled, open
`http://127.0.0.1:8766/` for the transcript inspector or
`http://127.0.0.1:8766/visual` for the live protocol view. Press Ctrl+C in the
launcher terminal to stop the demo.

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

This course project demonstrates forward-secure group messaging. Clients
apply authenticated membership changes to establish new epochs and advance
sender chains as they exchange encrypted messages.

- `Client/` contains the desktop client, local state, and demo protocol feed.
- `Inspector/` contains the browser tools for inspecting ciphertext and
  visualizing recorded protocol operations.
- `Security/` contains the group key schedule, tree updates, and message ratchets.
- `Server/` contains the FastAPI service and PostgreSQL migrations for
  registration, membership delivery, and ciphertext archives.
