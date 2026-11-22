"""Executable llama-server stand-in for lifecycle tests. Never used by the runbook."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from edge.mock import Handler, build_server  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    for flag in ("model", "host", "port", "ctx-size", "threads", "n-gpu-layers", "api-key-file"):
        p.add_argument("--" + flag)
    p.add_argument("--metrics", action="store_true")
    p.add_argument("--log-disable", action="store_true")
    args = p.parse_args()
    if os.environ.get("EDGE_FAKE_EXIT"):
        sys.exit(9)
    server = build_server(Path(args.api_key_file).read_text().strip(), port=int(args.port))
    if os.environ.get("EDGE_FAKE_NO_AUTH"):
        server.RequestHandlerClass = type("NoAuth", (Handler,), {"authorized": lambda self: True})
    server.serve_forever()


if __name__ == "__main__":
    main()
