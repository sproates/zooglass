"""Credential-free Maven gateway restricted to exact reviewed release entries."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread


class ReleaseGateway:
    def __init__(self, entries, download):
        self.entries = entries
        self.download = download
        self.fetched = set()

    def read(self, path):
        if not path.startswith("/") or path[1:] not in self.entries:
            return 404, b""
        name = path[1:]
        try:
            data = self.download(name)
        except Exception:
            return 502, b""
        if data != self.entries[name]:
            return 502, b""
        self.fetched.add(name)
        return 200, data


@contextmanager
def maven_gateway(entries, download):
    """Each request fetches through the bounded Central client and checks signed bytes."""
    gateway = ReleaseGateway(entries, download)

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def do_GET(self):
            self.respond(False)

        def do_HEAD(self):
            self.respond(True)

        def respond(self, head):
            status, data = gateway.read(self.path)
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            if not head:
                self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port), gateway
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=35)
