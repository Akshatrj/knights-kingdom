"""macOS Desktop Command Center launcher wrapping the local dashboard in WKWebView."""

from __future__ import annotations

import argparse
import atexit
import json
import signal
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from edge.adb_util import get_resource_root
from edge.config import Config, get_output_dir, read_key
from edge.dashboard import build_server


def find_open_port(start_port: int = 8090) -> int:
    for port in range(start_port, 65536):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No open localhost TCP port found")


def wait_for_server(port: int, timeout: float = 10.0) -> dict:
    url = f"http://127.0.0.1:{port}/api/cluster"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return json.loads(resp.read())
        except (OSError, urllib.error.URLError, ValueError) as err:
            last_err = err
        time.sleep(0.1)
    raise RuntimeError(f"Dashboard server did not become ready on {url}: {last_err}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Junkyard Edge AI — Desktop Command Center")
    parser.add_argument(
        "--headless-smoke",
        action="store_true",
        help="Start local server, verify GET /api/cluster, run teardown, and exit 0.",
    )
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args(argv)

    # Ensure resource root and writable output dir are resolvable in both source and frozen bundles.
    _ = get_resource_root()
    _ = get_output_dir()
    read_key(create=True)

    port = find_open_port(args.port)
    server = build_server(Config.env(), port=port)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    cleaned_up = threading.Event()

    def cleanup(*_):
        if cleaned_up.is_set():
            return
        cleaned_up.set()
        try:
            server.router.stop_active_inference()
        except Exception:
            pass
        try:
            server.cluster.teardown_all()
        except Exception:
            pass
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass

    atexit.register(cleanup)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: (cleanup(), sys.exit(0)))
        except (ValueError, OSError):
            pass

    try:
        wait_for_server(port, timeout=10.0)
        if args.headless_smoke:
            return 0

        try:
            import webview
        except ImportError as err:
            print(
                f"error: pywebview is required for GUI mode ({err}). "
                "Install with: pip install -r requirements-desktop.txt",
                file=sys.stderr,
            )
            return 1

        window = webview.create_window(
            "Junkyard Edge AI — Command Center",
            f"http://127.0.0.1:{port}",
            width=1280,
            height=840,
            min_size=(960, 640),
            resizable=True,
        )

        def _pick_gguf():
            result = window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("GGUF Models (*.gguf)",),
            )
            return result[0] if result else None

        server.pick_gguf_callback = _pick_gguf
        window.events.closing += cleanup
        webview.start()
        return 0
    finally:
        cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
