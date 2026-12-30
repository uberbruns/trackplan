"""Renders layouts as static HTML pages that need no server."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
from pathlib import Path

from .inventory import find_inventory
from .layout import compute
from .parser import load

WEB_DIR = Path(__file__).parent / "web"
TEMPLATE = "index.html"
LIVE_SCRIPT = "live.js"
ASSETS = ("app.js", "labels.js", "sheet.js", "svg.js", "style.css")
GENERATOR = '<meta name="generator" content="Trackplan">'  # marks the pages that a later build may remove
SKIPPED_FOLDERS = {"node_modules", "__pycache__"}
R_LAYOUT_LINE = re.compile(r'^\s*layout\b(?:\s*"([^"]*)")?', re.MULTILINE)

Signature = tuple[int, int] | None
Titles = dict[Path, tuple[Signature, str | None]]


class LayoutState:
    """Current data of a layout for the view.

    If the inventory is a folder, the one for the track system of the plan is used.
    """

    def __init__(self, path: Path, inventory: Path | None = None, max_size: tuple[float, float] | None = None):
        self.path = path.resolve()
        self.inventory, self.max_size = inventory, max_size
        self.data: dict = {}
        self._last_valid: dict | None = None
        self._files: set[Path] = {self.path}
        self.update()

    @property
    def broken(self) -> bool:
        """The file cannot be read completely, so the drawing is missing or outdated."""
        return self.data["syntaxError"] or not self.data.get("system")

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
        self.data = {**data, "file": self.path.name}

    def refresh(self) -> bool:
        """Update after a change to one of the files. True if there was one."""
        if self._signature() == self._state:
            return False
        self.update()
        return True

    def _signature(self) -> dict[Path, Signature]:
        return {path: file_signature(path) for path in self._files}


class Site:
    """Static pages for a single file or for all main files in a folder.

    Main files are .track files with a layout block. Every layout gets a page
    with its data, and index.html shows the first layout.
    """

    def __init__(
        self,
        path: Path,
        inventory: Path | None = None,
        max_size: tuple[float, float] | None = None,
        live: bool = False,
    ):
        self.path = path.resolve()
        self.live = live
        self._options = (inventory, max_size)
        self._titles: Titles = {}
        self.layouts: dict[str, str] = {}  # titles by file, relative to the folder
        self.states: dict[str, LayoutState] = {}
        self.scan()
        if not self.layouts:
            raise ValueError(f"No .track file with a layout block found in {path}")

    def scan(self) -> bool:
        """Look for added, removed and renamed layouts. True if there are any."""
        layouts = find_layouts(self.path, self._titles) if self.path.is_dir() else {self.path.name: self.path.stem}
        if layouts == self.layouts:
            return False
        folder = self.path if self.path.is_dir() else self.path.parent
        self.states = {name: self.states.get(name) or LayoutState(folder / name, *self._options) for name in layouts}
        self.layouts = layouts
        return True

    def refresh(self) -> bool:
        """Update all layouts whose files have changed. True if there are any."""
        return any([state.refresh() for state in self.states.values()])

    def files(self) -> dict[str, str]:
        """Content of all files of the site by name."""
        pages = page_names(self.layouts)
        menu = [{"page": pages[file], "file": file, "title": title} for file, title in self.layouts.items()]
        template = (WEB_DIR / TEMPLATE).read_text(encoding="utf-8")
        files = {page: self._page(template, file, page, menu) for file, page in pages.items()}
        if files:
            files["index.html"] = files[next(iter(pages.values()))]
        assets = (*ASSETS, LIVE_SCRIPT) if self.live else ASSETS
        return files | {name: (WEB_DIR / name).read_text(encoding="utf-8") for name in assets}

    def write(self, output: Path) -> None:
        """Write changed files and remove pages of layouts that no longer exist."""
        files = self.files()
        output.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            _write(output / name, content)
        for page in output.glob("*.html"):
            if page.name not in files and GENERATOR in page.read_text(encoding="utf-8", errors="replace"):
                page.unlink()

    def _page(self, template: str, file: str, page: str, menu: list[dict]) -> str:
        plan = self.states[file].data
        data = json.dumps({"page": page, "file": file, "layouts": menu, "plan": plan}, ensure_ascii=False)
        scripts = '<script type="module" src="app.js"></script>'
        if self.live:
            scripts += f'\n  <script type="module" src="{LIVE_SCRIPT}"></script>'
        values = {
            "generator": GENERATOR,
            "title": html.escape(plan.get("title") or self.layouts[file]),
            "description": html.escape(plan.get("description") or "", quote=True),
            # No "<" in the data, so that a text can never end the script element.
            "data": data.replace("<", "\\u003c"),
            "scripts": scripts,
        }
        return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1]], template)


def find_layouts(folder: Path, known: Titles | None = None) -> dict[str, str]:
    """Titles of all main files in a folder. Known titles are only read again after a change."""
    known, layouts = {} if known is None else known, {}
    for parent, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in SKIPPED_FOLDERS]
        for file in files:
            path = Path(parent, file)
            if path.suffix != ".track":
                continue
            signature = file_signature(path)
            if path not in known or known[path][0] != signature:
                known[path] = signature, _title(path)
            if (title := known[path][1]) is not None:
                layouts[path.relative_to(folder).as_posix()] = title
    return dict(sorted(layouts.items()))


def _title(path: Path) -> str | None:
    """Title of a main file, None for other files."""
    try:
        match = R_LAYOUT_LINE.search(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    return (match[1] or path.stem) if match else None


def page_names(files: list[str] | dict[str, str]) -> dict[str, str]:
    """Page for every layout: name/layout.track becomes name.html, a/b.track becomes a-b.html."""
    pages, taken = {}, {"index"}
    for file in files:
        *folders, stem = file.removesuffix(".track").split("/")
        name = "-".join(folders if folders and stem == "layout" else [*folders, stem])
        unique, n = name, 1
        while unique.lower() in taken:
            n += 1
            unique = f"{name}-{n}"
        taken.add(unique.lower())
        pages[file] = f"{unique}.html"
    return pages


def web_version() -> str:
    """Changes with every edit to the page itself, its scripts or its style."""
    digest = hashlib.sha256()
    for path in sorted(WEB_DIR.iterdir()):
        if path.is_file():
            digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()[:12]


def file_signature(path: Path) -> Signature:
    try:
        stat = path.stat()
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def _write(path: Path, content: str) -> None:
    """Replace a file in one step, so that a browser never reads half a page."""
    data = content.encode()
    if path.is_file() and path.read_bytes() == data:
        return
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(data)
    temporary.replace(path)
