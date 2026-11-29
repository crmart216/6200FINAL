"""Launch the chat prototype or the real signup client."""

import tkinter as tk
from argparse import ArgumentParser, Namespace
from collections.abc import Generator, Sequence
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from typing import Literal

from .api_client import ApiClient
from .chat_live import SyncHints, listen, peer_address
from .client_backend import ClientBackend
from .client_frontend import ClientFrontend
from .identity import IdentityService
from .prototype_backend import PrototypeBackend
from .signup_frontend import SignupFrontend, SignupWorker
from .state_store import ClientStateStore


class _Arguments(Namespace):
    mode: Literal["prototype", "real"] = "prototype"
    server_url: str | None = None
    websocket_url: str | None = None
    data_dir: Path | None = None
    display_name: str | None = None
    websocket_bind_host: str = "127.0.0.1"
    websocket_bind_port: int | None = None


@contextmanager
def _open_backend(
    server_url: str, websocket_url: str, data_dir: Path, capture=None
) -> Generator[ClientBackend, None, None]:
    with closing(ClientStateStore(data_dir)) as store, closing(ApiClient(server_url)) as api:
        yield ClientBackend(store, IdentityService(), api, websocket_url, capture)


def _run_real(
    root: tk.Tk, server_url: str, websocket_url: str, data_dir: Path,
    bind_host: str, bind_port: int, path: str, display_name: str | None, demo: bool = False,
) -> None:
    hints = SyncHints()
    inspector_context = nullcontext(None)
    if demo:
        from Inspector.backend import serve
        inspector_context = serve(server_url)
    with listen(hints, bind_host, bind_port, path), inspector_context as inspector:
        capture = inspector.capture if inspector else None
        worker = SignupWorker(lambda: _open_backend(server_url, websocket_url, data_dir, capture), hints, display_name)
        try:
            _ = SignupFrontend(root, worker, demo)
            root.mainloop()
        finally:
            worker.close()
            worker.join()


def main(argv: Sequence[str] | None = None) -> None:
    parser = ArgumentParser(description=__doc__)
    _ = parser.add_argument("--mode", choices=("prototype", "real"), default="prototype")
    _ = parser.add_argument("--server-url", help="HTTP(S) server origin without /api")
    _ = parser.add_argument("--websocket-url", help="Advertised WebSocket address for signup")
    _ = parser.add_argument("--display-name", help="Register this name on first launch in real mode")
    _ = parser.add_argument("--data-dir", type=Path, help="Directory for this client's SQLite database")
    _ = parser.add_argument("--websocket-bind-host", default="127.0.0.1", help="Listener bind host")
    _ = parser.add_argument("--websocket-bind-port", type=int, help="Listener port, defaults to the advertised port")
    parser.add_argument("--inspector-demo", action="store_true", help="Host the local transcript inspector")
    args = parser.parse_args(argv, namespace=_Arguments())
    if args.mode == "prototype":
        root = tk.Tk()
        _ = ClientFrontend(root, PrototypeBackend(root.after))
        root.mainloop()
        return

    if not args.server_url or not args.websocket_url or args.data_dir is None:
        parser.error("--mode real requires --server-url, --websocket-url, and --data-dir")
    try:
        advertised_port, path = peer_address(args.websocket_url)
    except ValueError as error:
        parser.error(str(error))
    bind_port = args.websocket_bind_port if args.websocket_bind_port is not None else advertised_port
    if not 1 <= bind_port <= 65535:
        parser.error("--websocket-bind-port must be between 1 and 65535")
    _run_real(tk.Tk(), args.server_url, args.websocket_url, args.data_dir,
              args.websocket_bind_host, bind_port, path, args.display_name, args.inspector_demo)


if __name__ == "__main__":
    main()