"""Run unittest using local socket pairs in environments without TCP listeners.

This is an optional test transport, never imported from the application.
Run from the root with python3 tests/connected_suite.py.
"""
import http.client
import itertools
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mm_next.web_server import MovieMasterHTTPServer


def main():
    servers = {}
    ports = itertools.count(14000)

    def bind(server):
        port = next(ports)
        server.server_address = ("127.0.0.1", port)
        servers[port] = server
        server.done = threading.Event()

    def connect(client):
        if client.host != "127.0.0.1" or client.port not in servers:
            raise AssertionError("Unexpected HTTP destination")
        client.sock, peer = socket.socketpair()
        client.sock.settimeout(8)
        servers[client.port].process_request(peer, ("127.0.0.1", 9999))

    with patch.multiple(MovieMasterHTTPServer, server_bind=bind,
                        server_activate=lambda s: None,
                        serve_forever=lambda s: s.done.wait(),
                        shutdown=lambda s: s.done.set()), \
            patch.object(http.client.HTTPConnection, "connect", connect):
        suite = unittest.defaultTestLoader.discover("tests")
        return 0 if unittest.TextTestRunner().run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
