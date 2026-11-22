"""Single-command Mac demo. Owns and cleans up only its two HTTP servers."""

import threading

from .client import Client
from .config import Config, read_key
from .dashboard import build_server
from .mock import build_server as mock_server


def main():
    key = read_key(create=True)
    mock = mock_server(key, port=8081)
    try:
        dashboard = build_server(Config("http://127.0.0.1:8081", key), 8090)
    except BaseException:
        mock.server_close()
        raise
    thread = threading.Thread(target=mock.serve_forever, daemon=True)
    thread.start()
    print("SIMULATED / MOCKED — no LLM inference, no Realme performance evidence", flush=True)
    print("Open http://127.0.0.1:8090 — Ctrl-C stops both demo servers", flush=True)
    try:
        Client(Config("http://127.0.0.1:8081", key)).auth_check()
        dashboard.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        dashboard.server_close()
        mock.shutdown()
        mock.server_close()
        thread.join(3)


if __name__ == "__main__":
    main()
