"""daemon._ProxyEmbedder — the remote embedder talks to a LAN address (the Mac mini's 8400) and must never go
through an HTTP/SOCKS proxy inherited from whatever launched the daemon.

2026-12-08: a daemon started from a shell that carried HTTPS_PROXY=socks5h://… failed every recall with
"query embed fail: unknown url type: socks5h"; urllib's no-proxy matching does not understand the "192.168.*"
wildcard either. The embedder builds its own proxy-free opener instead.
"""
import importlib.util
import json
import socket
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("daemon_embed_proxy_under_test", REPO / "daemon.py")
daemon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(daemon)


class EmbedServer(threading.Thread):
    """Answers POST /embed with one vector per text, the vector being [index, index + 0.5]."""

    def __init__(self):
        super().__init__(daemon=True)
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.server.settimeout(0.2)
        self.port = self.server.getsockname()[1]
        self.stop = threading.Event()

    def run(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.server.accept()
            except OSError:
                continue
            with conn:
                try:
                    head = b""
                    while b"\r\n\r\n" not in head:
                        head += conn.recv(4096)
                    length = int([l for l in head.split(b"\r\n") if l.lower().startswith(b"content-length:")][0].split(b":")[1])
                    body = head.split(b"\r\n\r\n", 1)[1]
                    while len(body) < length:
                        body += conn.recv(4096)
                    texts = json.loads(body.decode("utf-8"))["texts"]
                    payload = json.dumps({"embeddings": [[float(i), i + 0.5] for i in range(len(texts))]}).encode()
                    conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                                 + str(len(payload)).encode() + b"\r\n\r\n" + payload)
                except Exception:
                    pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread_join = self.join(timeout=3)
        self.server.close()


def test_the_embedder_ignores_every_proxy_variable_it_inherited(monkeypatch):
    with EmbedServer() as srv:
        for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, "socks5h://127.0.0.1:1")      # a scheme urllib cannot even open
        monkeypatch.setenv("NO_PROXY", "")
        monkeypatch.setenv("no_proxy", "")
        vectors = daemon._ProxyEmbedder(f"http://127.0.0.1:{srv.port}").encode(["a", "b", "c"])
        assert [[float(x) for x in row] for row in vectors] == [[0.0, 0.5], [1.0, 1.5], [2.0, 2.5]]
