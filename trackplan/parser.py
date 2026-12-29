"""Parser for .track files. The format is described in FORMAT.md.

Each statement occupies one line. Errors are collected so that a check
reports every problem in a file at once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .geometry import Pose


@dataclass(frozen=True)
class Source:
    file: str
    line: int


@dataclass
class Message:
    severity: str  # error | warning | info
    text: str
    source: Source | None = None
    point: tuple[float, float] | None = None


@dataclass(frozen=True)
class Ref:
    """Reference to a port, e.g. T1.diverging."""

    target: str
    port: str

    def __str__(self) -> str:
        return f"{self.target}.{self.port}"


@dataclass
class PieceSpec:
    source: Source
    doc: str
    name: str | None
    count: int
    article: str
    direction: str | None
    route: tuple[str, str] | None


@dataclass
class Track:
    source: Source
    doc: str
    name: str
    start: Pose | None = None
    from_ref: Ref | None = None
    to_ref: Ref | None = None
    to_source: Source | None = None
    level: int = 0
    pieces: list[PieceSpec] = field(default_factory=list)


@dataclass
class Placement:
    source: Source
    doc: str
    name: str
    module: str
    pose: Pose | None = None
    port: str | None = None
    at_ref: Ref | None = None


@dataclass
class Note:
    source: Source
    text: str
    x: float
    y: float


@dataclass
class Scope:
    """Content of a module or of the main file."""

    source: Source
    name: str
    doc: str = ""
    tracks: list[Track] = field(default_factory=list)
    placements: list[Placement] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    ports: dict[str, tuple[Ref, Source]] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (self.tracks or self.placements or self.notes)


@dataclass
class Settings:
    """Content of the layout block."""

    title: str = ""
    description: str = ""
    system: str = "maerklin-c"
    system_source: Source | None = None
    board: tuple[float, float] | None = None
    tolerance: float = 2.0


@dataclass
class Document:
    settings: Settings
    main: Scope
    modules: dict[str, Scope]
    files: set[Path]
    messages: list[Message]


NAME = r"[^\W\d]\w*"
NUMBER = r"-?\d+(?:\.\d+)?"
POINT = rf"\(\s*({NUMBER})\s*,\s*({NUMBER})\s*\)"
REF = rf"({NAME})\.({NAME})"
TEXT = r'"([^"]*)"'

R_LAYOUT = re.compile(rf"layout\s+{TEXT}\s*\{{")
R_MODULE = re.compile(rf"module\s+({NAME})\s*\{{")
R_TRACK = re.compile(rf"track\s+({NAME})\s*\{{")
R_IMPORT = re.compile(rf"import\s+{TEXT}")
R_DESCRIPTION = re.compile(rf"description\s+{TEXT}")
R_SYSTEM = re.compile(rf"system\s+{TEXT}")
R_BOARD = re.compile(rf"board\s+({NUMBER})\s*x\s*({NUMBER})")
R_TOLERANCE = re.compile(rf"tolerance\s+({NUMBER})")
R_START = re.compile(rf"start\s+{POINT}(?:\s+heading\s+({NUMBER}))?")
R_FROM = re.compile(rf"from\s+{REF}")
R_TO = re.compile(rf"to\s+{REF}")
R_LEVEL = re.compile(r"level\s+(-?\d+)")
R_PLACE_POINT = re.compile(rf"place\s+({NAME})\s*=\s*({NAME})\s+at\s+{POINT}(?:\s+rotation\s+({NUMBER}))?")
R_PLACE_PORT = re.compile(rf"place\s+({NAME})\s*=\s*({NAME})\.({NAME})\s+at\s+{REF}")
R_PLACE = re.compile(rf"place\s+({NAME})\s*=\s*({NAME})")
R_PORT = re.compile(rf"port\s+({NAME})\s*=\s*{REF}")
R_NOTE = re.compile(rf"note\s+{TEXT}\s+at\s+{POINT}")
R_PIECE = re.compile(
    rf"(?:({NAME})\s*:\s*)?(?:(\d+)\s*x\s+)?(\d[\w-]*)(?:\s+(left|right))?(?:\s+({NAME})\s*>\s*({NAME}))?"
)

SYNTAX = {
    "layout": 'layout "Title" {',
    "module": "module Name {",
    "track": "track Name {",
    "import": 'import "modules/file.track"',
    "description": 'description "Text"',
    "system": 'system "maerklin-c"',
    "board": "board 2400 x 1200",
    "tolerance": "tolerance 2",
    "start": "start (0, 0) heading 0",
    "from": "from T1.diverging",
    "to": "to T2.diverging",
    "level": "level 1",
    "place": "place Name = Module.port at Target.port  |  place Name = Module at (0, 0) rotation 0",
    "port": "port west = T1.entry",
    "note": 'note "Text" at (0, 0)',
}


def load(path: Path) -> Document:
    """Read the main file and all imported module files."""
    path = path.resolve()
    main = Scope(Source(path.name, 1), "")
    document = Document(Settings(title=path.stem), main, {}, set(), [])
    _Reader(path, path.parent, document, main).read()
    return document


class _Reader:
    def __init__(
        self, path: Path, root: Path, document: Document, main: Scope | None, import_source: Source | None = None
    ):
        self.path, self.root, self.document, self.main = path, root, document, main
        self.import_source = import_source
        try:
            self.label = path.relative_to(root).as_posix()
        except ValueError:
            self.label = path.as_posix()
        self.line = 0
        self.scope = main
        self.track: Track | None = None
        self.stack: list[tuple[str, int]] = []
        self.doc: list[str] = []

    @property
    def source(self) -> Source:
        return Source(self.label, self.line)

    def error(self, text: str, source: Source | None = None) -> None:
        self.document.messages.append(Message("error", text, source or self.source))

    def read(self) -> None:
        self.document.files.add(self.path)
        try:
            content = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            reason = "is not UTF-8" if isinstance(error, UnicodeDecodeError) else "cannot be read"
            self.error(f"File {self.label} {reason}", self.import_source or Source(self.label, 1))
            return
        for self.line, raw in enumerate(content.splitlines(), 1):
            code, comment = split_comment(raw)
            if not code:
                if comment.startswith("##"):
                    self.doc.append(comment.lstrip("#").strip())
                else:
                    self.doc.clear()
                continue
            if comment.startswith("##"):
                self.doc.append(comment.lstrip("#").strip())
            self.statement(code)
            self.doc.clear()
        for block, line in self.stack:
            self.error(f'Block "{block}" is not closed with }}', Source(self.label, line))

    def statement(self, code: str) -> None:
        if code == "}":
            self.close()
            return
        block = self.stack[-1][0] if self.stack else "file"
        word = re.match(r"\w*", code).group()
        if block == "track":
            self.in_track(code, word)
        elif block == "layout":
            self.in_layout(code, word)
        elif block == "unknown":
            return
        else:
            self.in_scope(code, word, block)

    def open(self, block: str) -> None:
        self.stack.append((block, self.line))

    def close(self) -> None:
        if not self.stack:
            self.error("} without a matching block")
            return
        block, _ = self.stack.pop()
        if block == "track":
            self.track = None
        elif block == "module":
            self.scope = self.main

    def invalid(self, code: str, word: str, block: str) -> None:
        if word in SYNTAX:
            self.error(f'"{word}" is malformed or not allowed here. Syntax: {SYNTAX[word]}')
        else:
            self.error(f"Unknown statement in {block}: {code}")
        if code.endswith("{"):
            self.open("unknown")

    # --- Blocks -------------------------------------------------------------

    def in_layout(self, code: str, word: str) -> None:
        settings = self.document.settings
        if m := R_DESCRIPTION.fullmatch(code):
            settings.description = m[1]
        elif m := R_SYSTEM.fullmatch(code):
            settings.system, settings.system_source = m[1], self.source
        elif m := R_BOARD.fullmatch(code):
            settings.board = (float(m[1]), float(m[2]))
            if min(settings.board) <= 0:
                settings.board = None
                self.error("The board needs positive dimensions")
        elif m := R_TOLERANCE.fullmatch(code):
            settings.tolerance = float(m[1])
            if settings.tolerance <= 0:
                settings.tolerance = 2.0
                self.error("The tolerance must be greater than 0")
        else:
            self.invalid(code, word, "layout")

    def in_scope(self, code: str, word: str, block: str) -> None:
        doc = "\n".join(self.doc)
        if block == "file":
            if m := R_LAYOUT.fullmatch(code):
                if self.main is None:
                    self.error('"layout" is only allowed in the main file')
                    self.open("unknown")
                    return
                self.document.settings.title = m[1]
                self.main.doc = doc
                self.open("layout")
                return
            if m := R_IMPORT.fullmatch(code):
                target = (self.path.parent / m[1]).resolve()
                if target not in self.document.files:
                    _Reader(target, self.root, self.document, None, self.source).read()
                return
            if m := R_MODULE.fullmatch(code):
                self.scope = Scope(self.source, m[1], doc)
                if existing := self.document.modules.get(m[1]):
                    self.error(f"Module {m[1]} is already defined in {existing.source.file}:{existing.source.line}")
                else:
                    self.document.modules[m[1]] = self.scope
                self.open("module")
                return
        if self.scope is None:
            if word in ("track", "place", "note"):
                self.error(f'"{word}" is outside a module in an imported file')
                if code.endswith("{"):
                    self.open("unknown")
            else:
                self.invalid(code, word, block)
            return

        scope = self.scope
        if m := R_TRACK.fullmatch(code):
            self.track = Track(self.source, doc, m[1])
            scope.tracks.append(self.track)
            self.open("track")
        elif m := R_PLACE_PORT.fullmatch(code):
            scope.placements.append(Placement(self.source, doc, m[1], m[2], port=m[3], at_ref=Ref(m[4], m[5])))
        elif m := R_PLACE_POINT.fullmatch(code):
            pose = Pose(float(m[3]), float(m[4]), float(m[5] or 0))
            scope.placements.append(Placement(self.source, doc, m[1], m[2], pose))
        elif m := R_PLACE.fullmatch(code):
            scope.placements.append(Placement(self.source, doc, m[1], m[2]))
        elif m := R_NOTE.fullmatch(code):
            scope.notes.append(Note(self.source, m[1], float(m[2]), float(m[3])))
        elif block == "module" and (m := R_PORT.fullmatch(code)):
            if m[1] in scope.ports:
                self.error(f"Port {m[1]} is defined twice")
            scope.ports[m[1]] = (Ref(m[2], m[3]), self.source)
        else:
            self.invalid(code, word, block)

    def in_track(self, code: str, word: str) -> None:
        track = self.track
        if m := R_START.fullmatch(code):
            track.start = Pose(float(m[1]), float(m[2]), float(m[3] or 0))
        elif m := R_FROM.fullmatch(code):
            track.from_ref = Ref(m[1], m[2])
        elif m := R_TO.fullmatch(code):
            track.to_ref, track.to_source = Ref(m[1], m[2]), self.source
        elif m := R_LEVEL.fullmatch(code):
            track.level = int(m[1])
        elif word in SYNTAX:
            self.invalid(code, word, "track")
        else:
            self.pieces(code)
            return
        if word in ("start", "from") and track.pieces:
            self.error(f'"{word}" must come before the first track piece')
        if track.start and track.from_ref:
            self.error('"start" and "from" are mutually exclusive')

    def pieces(self, code: str) -> None:
        doc = "\n".join(self.doc)
        for part in filter(None, (t.strip() for t in code.split(","))):
            m = R_PIECE.fullmatch(part)
            if not m:
                self.error(f'Invalid track piece: "{part}". Examples: 24188 | 2x 24230 left | T1: 24611 entry>diverging')
                continue
            count = int(m[2] or 1)
            if not 1 <= count <= 500:
                self.error("The count must be between 1 and 500")
                continue
            if m[1] and count > 1:
                self.error(f"{m[1]}: a name applies to exactly one track piece, not {count}")
                continue
            if self.track.to_ref:
                self.error('No track piece may follow "to"')
            route = (m[5], m[6]) if m[5] else None
            self.track.pieces.append(PieceSpec(self.source, doc, m[1], count, m[3], m[4], route))


def split_comment(line: str) -> tuple[str, str]:
    """Split a line at the first # outside quotes."""
    in_text = False
    for i, char in enumerate(line):
        if char == '"':
            in_text = not in_text
        elif char == "#" and not in_text:
            return line[:i].strip(), line[i:].strip()
    return line.strip(), ""
