"""Local web server: serves the view and pushes changes to plans via SSE."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .inventory import find_inventory
from .layout import compute
from .parser import load

WEB_DIR = Path(__file__).parent / "web"
POLL_SECONDS = 0.25
HEARTBEAT_SECONDS = 15
SCAN_SECONDS = 2
SKIPPED_FOLDERS = {"node_modules", "__pycache__"}
R_LAYOUT_LINE = re.compile(r'^\s*layout\b(?:\s*"([^"]*)")?', re.MULTILINE)
PAGES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/labels.js": ("labels.js", "text/javascript"),
    "/sheet.js": ("sheet.js", "text/javascript"),
    "/svg.js": ("svg.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


class PlanWatcher:
    """Watches all files of a plan and holds its current state.

    If the inventory is a folder, the one for the track system of the plan is used.
    """

    def __init__(
        self,
        path: Path,
        condition: threading.Condition,
        inventory: Path | None = None,
        max_size: tuple[float, float] | None = None,
    ):
        self.path = path.resolve()
        self.condition = condition
        self.inventory, self.max_size = inventory, max_size
        self.version = 0
        self.data = ""
        self._last_valid: dict | None = None
        self._files: set[Path] = {self.path}
        self.update()

    def update(self) -> None:
        # The state is captured before reading so that no change is lost.
        self._state = self._signature()
        try:
            inventory, watched = self.inventory, {self.path}
            if inventory and inventory.is_dir():
                watched |= {inventory, *inventory.glob("*.inventory")}
                inventory = find_inventory(inventory, load(self.path).settings.system)
            plan = compute(self.path, inventory, self.max_size)
            data = plan.to_dict()
            self._files = plan.files | watched
        except Exception as error:  # The view must survive every intermediate state.
            message = {"severity": "error", "text": f"Internal error: {error!r}", "source": None, "point": None}
            data = {"messages": [message], "syntaxError": True, "pieces": []}
        self._state = {p: self._state.get(p, s) for p, s in self._signature().items()}

        # The last valid drawing is kept on syntax errors.
        if data["syntaxError"] and self._last_valid:
            data = {**self._last_valid, "messages": data["messages"], "syntaxError": True}
        elif not data["syntaxError"]:
            self._last_valid = data
        data["file"] = self.path.name
        with self.condition:
            self.version += 1
            self.data = json.dumps(data, ensure_ascii=False)
            self.condition.notify_all()

    def poll(self) -> None:
        if self._signature() != self._state:
            self.update()

    def _signature(self) -> dict[Path, tuple[int, int] | None]:
        signature = {}
        for path in self._files:
            try:
                s = path.stat()
                signature[path] = (s.st_mtime_ns, s.st_size)
            except OSError:
                signature[path] = None
        return signature


class LayoutLibrary:
    """The layouts on offer: a single file or all main files in a folder.

    Main files are .track files with a layout block. Plans are computed when
    they are first requested.
    """

    def __init__(self, path: Path, inventory: Path | None = None, max_size: tuple[float, float] | None = None):
        self.path = path.resolve()
        self.options = (inventory, max_size)
        self.condition = threading.Condition()
        self.version = 1
        self._lock = threading.Lock()
        self._watchers: dict[str, PlanWatcher] = {}
        self._titles: dict[Path, tuple[tuple[int, int], str | None]] = {}
        self.layouts = self._scan() if self.path.is_dir() else {self.path.name: self.path.stem}

    def watcher(self, name: str | None) -> tuple[str, PlanWatcher] | None:
        """Watcher for a listed layout, or for the first one if the name is unknown."""
        with self._lock:
            if name not in self._watchers:
                if name not in self.layouts:
                    name = next(iter(self.layouts), None)
                if name is None:
                    return None
                if name not in self._watchers:
                    path = self.path / name if self.path.is_dir() else self.path
                    self._watchers[name] = PlanWatcher(path, self.condition, *self.options)
            return name, self._watchers[name]

    def watch(self) -> None:
        next_scan = time.monotonic() + SCAN_SECONDS
        while True:
            time.sleep(POLL_SECONDS)
            for watcher in list(self._watchers.values()):
                watcher.poll()
            if self.path.is_dir() and time.monotonic() >= next_scan:
                layouts = self._scan()
                if layouts != self.layouts:
                    with self.condition:
                        self.layouts = layouts
                        self.version += 1
                        self.condition.notify_all()
                next_scan = time.monotonic() + SCAN_SECONDS

    def _scan(self) -> dict[str, str]:
        layouts = {}
        for folder, folders, files in os.walk(self.path):
            folders[:] = [f for f in folders if not f.startswith(".") and f not in SKIPPED_FOLDERS]
            for file in files:
                if file.endswith(".track") and (title := self._title(Path(folder, file))) is not None:
                    layouts[Path(folder, file).relative_to(self.path).as_posix()] = title
        return dict(sorted(layouts.items()))

    def _title(self, path: Path) -> str | None:
        """Title of a main file, None for other files. Read only after a change."""
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
            if self._titles.get(path, (None,))[0] != signature:
                match = R_LAYOUT_LINE.search(path.read_text(encoding="utf-8"))
                self._titles[path] = (signature, (match[1] or path.stem) if match else None)
            return self._titles[path][1]
        except (OSError, UnicodeDecodeError):
            return None


def create_server(
    path: Path,
    host: str,
    port: int,
    inventory: Path | None = None,
    max_size: tuple[float, float] | None = None,
) -> ThreadingHTTPServer:
    library = LayoutLibrary(path, inventory, max_size)
    if not library.layouts:
        raise ValueError(f"No .track file with a layout block found in {path}")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            target, name = url.path, parse_qs(url.query).get("layout", [None])[0]
            if target in PAGES:
                file, content_type = PAGES[target]
                self._respond(200, content_type, (WEB_DIR / file).read_bytes())
            elif target == "/api/plan":
                found = library.watcher(name)
                self._respond(200 if found else 404, "application/json", found[1].data.encode() if found else b"null")
            elif target == "/api/layouts":
                self._respond(200, "application/json", json.dumps(library.layouts, ensure_ascii=False).encode())
            elif target == "/api/live":
                self._live(name)
            else:
                self._respond(404, "text/plain", b"Not found")

        def _respond(self, status: int, content_type: str, content: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _live(self, name: str | None) -> None:
            found = library.watcher(name)
            if found is None:
                self._respond(404, "text/plain", b"No layouts")
                return
            current, watcher = found
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            known = (0, 0)
            try:
                while True:
                    with library.condition:
                        library.condition.wait_for(
                            lambda: (library.version, watcher.version) != known, HEARTBEAT_SECONDS
                        )
                        versions = (library.version, watcher.version)
                        layouts, data = library.layouts, watcher.data
                    events = "" if versions != known else ": heartbeat\n\n"
                    if versions[0] != known[0]:
                        content = json.dumps({"current": current, "layouts": layouts}, ensure_ascii=False)
                        events += f"event: layouts\ndata: {content}\n\n"
                    if versions[1] != known[1]:
                        events += f"data: {data}\n\n"
                    self.wfile.write(events.encode())
                    self.wfile.flush()
                    known = versions
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=library.watch, daemon=True).start()
    return server
