"""POST a stream and close its upstream socket when the downstream disconnects."""

import http.client
import select
import socket
import threading
from contextlib import contextmanager, suppress
from urllib.parse import urlsplit


@contextmanager
def post_stream(url, body, headers, downstream, timeout, interrupted):
    origin = urlsplit(url)
    target = origin.path + ("?" + origin.query if origin.query else "")
    connect = (
        http.client.HTTPSConnection if origin.scheme == "https" else http.client.HTTPConnection
    )
    upstream = connect(origin.hostname, origin.port, timeout=timeout)
    finished = threading.Event()
    watcher = None
    try:
        upstream.connect()
        # Keep a reference through getresponse(), which transfers socket ownership
        # to the HTTPResponse for responses that close the connection.
        transport = upstream.sock

        def watch():
            while not finished.is_set():
                try:
                    readable, _, _ = select.select([downstream], [], [], 0.1)
                    if not readable:
                        continue
                    data = downstream.recv(1, socket.MSG_PEEK)
                    if data:
                        return  # Another HTTP request, not a disconnected peer.
                except OSError:
                    pass
                interrupted.set()
                with suppress(OSError):
                    transport.shutdown(socket.SHUT_RDWR)
                return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        upstream.request("POST", target, body=body, headers={**headers, "Connection": "close"})
        with upstream.getresponse() as response:
            yield response
    finally:
        finished.set()
        if watcher:
            watcher.join()
        upstream.close()
