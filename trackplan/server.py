"""Local preview: keeps the static pages up to date and tells the browser about changes via SSE."""

from __future__ import annotations

import json
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .site import Site, web_version

POLL_SECONDS = 0.25
HEARTBEAT_SECONDS = 15
SCAN_SECONDS = 2


class Preview:
    """Writes the pages again after every change to a layout or to the view."""

    def __init__(self, site: Site, output: Path):
        self.site, self.output = site, output
        self.condition = threading.Condition()
        self.version = 0
        self.web = ""
        self._publish(web_version())

    def watch(self) -> None:
        next_scan = time.monotonic() + SCAN_SECONDS
        while True:
            time.sleep(POLL_SECONDS)
            scan = time.monotonic() >= next_scan
            if scan:
                next_scan = time.monotonic() + SCAN_SECONDS
            try:
                self.poll(scan)
            except OSError as error:  # A file can disappear while it is read; the next round tries again.
                print(f"Pages not updated: {error}", flush=True)

    def poll(self, scan: bool = True) -> None:
        web = web_version()
        changed = [web != self.web, self.site.refresh(), scan and self.site.scan()]
        if any(changed):
            self._publish(web)

    def _publish(self, web: str) -> None:
        self.site.write(self.output)
        with self.condition:
            self.web = web
            self.version += 1
            self.condition.notify_all()


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/live":
            self._live()
        else:
            super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _live(self) -> None:
        """Send an event at the start and after every change. The page then loads its data itself."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        preview, known = self.server.preview, 0
        try:
            while True:
                with preview.condition:
                    changed = preview.condition.wait_for(lambda: preview.version != known, HEARTBEAT_SECONDS)
                    known, web = preview.version, preview.web
                event = f"data: {json.dumps({'web': web})}\n\n" if changed else ": heartbeat\n\n"
                self.wfile.write(event.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *_: object) -> None:
        pass


def create_server(
    path: Path,
    host: str,
    port: int,
    output: Path,
    inventory: Path | None = None,
    max_size: tuple[float, float] | None = None,
) -> ThreadingHTTPServer:
    site = Site(path, inventory, max_size, live=True)
    # The port is claimed first, so that a second start does not write into the folder of a running preview.
    server = ThreadingHTTPServer((host, port), partial(Handler, directory=str(output)))
    server.daemon_threads = True
    try:
        server.preview = Preview(site, output)
    except OSError as error:
        server.server_close()
        raise ValueError(f"The pages cannot be written to {output}: {error.strerror}") from error
    threading.Thread(target=server.preview.watch, daemon=True).start()
    return server
