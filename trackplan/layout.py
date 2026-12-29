"""Computes the position of every track piece in a document and checks the plan."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations_with_replacement
from pathlib import Path

from .catalog import Catalog, CatalogError, Piece, load_catalog
from .clearance import find_tight_spots
from .geometry import Point, Pose, angle_difference, intersection, parallel
from .inventory import Inventory, PartsCheck, check_parts, load_inventory
from .parser import Document, Message, Placement, Ref, Scope, Source, Track, load

ANGLE_TOLERANCE = 1.0
GAP_SEARCH_RADIUS = 40.0
GAP_SEARCH_ANGLE = 20.0

End = tuple[int, str]  # track end: index of the piece and name of its port


@dataclass(frozen=True)
class PlacedPiece:
    """Track piece with its position on the layout."""

    id: str
    name: str | None
    piece: Piece
    direction: str | None
    pose: Pose
    level: int
    doc: str
    source: Source
    route: tuple[str, str | None]  # as written in the plan, from entry to exit

    def port(self, name: str) -> Pose:
        return self.pose.compose(self.piece.ports[name])

    def lines(self) -> list[list[Point]]:
        return [[self.pose.transform(p) for p in r.points] for r in self.piece.routes]

    def footprint(self, roadbed_width: float) -> list[Point]:
        """Points on both edges of the roadbed."""
        return [p for line in self.lines() for side in (0.5, -0.5) for p in parallel(line, side * roadbed_width)]

    @property
    def title(self) -> str:
        return f"{self.id} ({self.piece.article})"


@dataclass
class Node:
    """Entry in the structure: a track or a placed module."""

    id: str
    kind: str
    name: str
    module: str | None
    doc: str
    source: Source
    length: float = 0.0
    start: Pose | None = None
    end: Pose | None = None
    children: list[Node] = field(default_factory=list)
    ports: dict[str, Pose] = field(default_factory=dict)  # only for modules

    def moved(self, pose: Pose, prefix: str) -> Node:
        return replace(
            self,
            id=prefix + self.id,
            start=self.start and pose.compose(self.start),
            end=self.end and pose.compose(self.end),
            children=[c.moved(pose, prefix) for c in self.children],
            ports={name: pose.compose(p) for name, p in self.ports.items()},
        )


@dataclass
class BuiltScope:
    """Resolved scope in its own coordinates."""

    pieces: list[PlacedPiece] = field(default_factory=list)
    nodes: list[Node] = field(default_factory=list)
    notes: list[tuple[str, Point, Source]] = field(default_factory=list)
    ports: dict[str, Pose] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)

    def error(self, text: str, source: Source, point: Point | None = None) -> None:
        self.messages.append(Message("error", text, source, point))


@dataclass
class Plan:
    """Computed result for the view and the check."""

    document: Document
    catalog: Catalog | None
    content: BuiltScope
    messages: list[Message]
    joints: list[Point] = field(default_factory=list)
    connections: list[tuple[End, End]] = field(default_factory=list)
    open_ends: list[Point] = field(default_factory=list)
    syntax_error: bool = False
    inventory: Inventory | None = None
    parts_check: PartsCheck | None = None

    @property
    def files(self) -> set[Path]:
        files = self.document.files | ({self.catalog.path} if self.catalog else set())
        return files | (self.inventory.files if self.inventory else set())

    @property
    def valid(self) -> bool:
        return not any(m.severity == "error" for m in self.messages)

    def bounds(self) -> tuple[float, float, float, float] | None:
        points = [p for piece in self.content.pieces for line in piece.lines() for p in line]
        if self.document.settings.board:
            points += [(0.0, 0.0), self.document.settings.board]
        if not points:
            return None
        xs, ys = zip(*points)
        return min(xs), min(ys), max(xs), max(ys)

    def extent(self) -> tuple[float, float, float, float] | None:
        """Outer edges of the track including the roadbed: left, bottom, right, top."""
        points = [p for piece in self.content.pieces for p in piece.footprint(self.catalog.roadbed_width)]
        if not points:
            return None
        xs, ys = zip(*points)
        return min(xs), min(ys), max(xs), max(ys)

    def size(self) -> tuple[float, float] | None:
        """Width and height of the track including the roadbed."""
        extent = self.extent()
        return extent and (extent[2] - extent[0], extent[3] - extent[1])

    def part_counts(self) -> Counter:
        return Counter(p.piece.article for p in self.content.pieces)

    def parts_list(self) -> list[dict]:
        """Needed parts; "available" is None without a usable inventory."""
        names = {p.piece.article: p.piece.name for p in self.content.pieces}
        stock = self.inventory.stock if self.parts_check else None
        return [
            {"article": a, "name": names[a], "count": n, "available": None if stock is None else stock[a]}
            for a, n in sorted(self.part_counts().items())
        ]

    def remaining_stock(self) -> list[dict] | None:
        """Stock left after building, including replacements; None without a usable inventory."""
        if not self.parts_check:
            return None
        rest = self.inventory.stock - self.part_counts()
        for (_, replacement), count in self.parts_check.substitutions.items():
            for article in replacement:
                rest[article] -= count
        articles = self.catalog.articles
        return [
            {"article": a, "name": articles[a]["name"] if a in articles else "Unknown article", "count": n}
            for a, n in sorted(rest.items())
            if n > 0
        ]

    def to_dict(self) -> dict:
        settings = self.document.settings
        return {
            "title": settings.title,
            "description": settings.description,
            "doc": self.document.main.doc,
            "board": settings.board,
            "bounds": self.bounds(),
            "size": self.size(),
            "inventory": self.inventory and self.inventory.title,
            "system": self.catalog
            and {
                "name": self.catalog.name,
                "roadbedWidth": self.catalog.roadbed_width,
                "gauge": self.catalog.gauge,
                "groups": self.catalog.groups,
            },
            "pieces": [_piece_dict(p) for p in self.content.pieces],
            "structure": [_node_dict(n) for n in self.content.nodes],
            "notes": [{"text": t, "point": _rounded(p), "source": _source(s)} for t, p, s in self.content.notes],
            "joints": [_rounded(p) for p in self.joints],
            "openEnds": [_rounded(p) for p in self.open_ends],
            "partsList": self.parts_list(),
            "remainingStock": self.remaining_stock(),
            "messages": [
                {
                    "severity": m.severity,
                    "text": m.text,
                    "source": _source(m.source),
                    "point": m.point and _rounded(m.point),
                }
                for m in self.messages
            ],
            "syntaxError": self.syntax_error,
        }


def compute(path: Path, inventory_path: Path | None = None, max_size: tuple[float, float] | None = None) -> Plan:
    """Load a .track file with its modules and compute the complete plan.

    With an inventory or a maximum size, the plan is also checked against them.
    """
    inventory = load_inventory(inventory_path) if inventory_path else None
    plan = _compute(path, inventory)
    if inventory:
        plan.messages += inventory.messages
    if plan.catalog and not plan.syntax_error:
        if inventory and not inventory.messages:
            _check_inventory(plan, inventory)
        if max_size:
            _check_size(plan, max_size)
    return plan


def _compute(path: Path, inventory: Inventory | None) -> Plan:
    path = path.resolve()
    document = load(path)
    syntax_error = bool(document.messages)
    messages = list(document.messages)
    try:
        catalog = load_catalog(document.settings.system, path.parent)
    except CatalogError as error:
        messages.append(Message("error", str(error), document.settings.system_source))
        return Plan(document, None, BuiltScope(), messages, syntax_error=syntax_error, inventory=inventory)

    builder = _Builder(document, catalog)
    content = builder.build(document.main)
    if document.main.empty:
        content = builder.module_preview(path.name)
    if syntax_error:
        # Follow-up errors of an incompletely read file would only distract.
        return Plan(document, catalog, content, messages, syntax_error=True, inventory=inventory)

    # Modules are always checked, even if the plan does not use them.
    for name in document.modules:
        content.messages += [replace(m, point=None) for m in builder.module(name).messages]
    seen = set()
    for m in content.messages:
        if (m.text, m.source) not in seen:
            seen.add((m.text, m.source))
            messages.append(m)

    plan = Plan(document, catalog, content, messages, inventory=inventory)
    _check(plan)
    return plan


# --- Building ---------------------------------------------------------------


class _Builder:
    def __init__(self, document: Document, catalog: Catalog):
        self.document, self.catalog = document, catalog
        self.built: dict[str, BuiltScope] = {}
        self.in_progress: list[str] = []
        # Heading before each piece of a track, used for suggested fixes
        self.headings: dict[int, list[tuple[float, Source]]] = defaultdict(list)

    def module(self, name: str) -> BuiltScope:
        if name not in self.built:
            self.in_progress.append(name)
            self.built[name] = self.build(self.document.modules[name])
            self.in_progress.pop()
        return self.built[name]

    def module_preview(self, file: str) -> BuiltScope:
        """Show the modules of a module-only file below each other."""
        built, y = BuiltScope(), 0.0
        for module in self.document.modules.values():
            if module.source.file != file:
                continue
            content = self.module(module.name)
            ys = [p[1] for piece in content.pieces for line in piece.lines() for p in line] or [0.0]
            placement = Placement(module.source, module.doc, module.name, module.name)
            self._insert(built, placement, content, Pose(0, y - max(ys), 0))
            y -= max(ys) - min(ys) + 200
        return built

    def build(self, scope: Scope) -> BuiltScope:
        built = BuiltScope(notes=[(n.text, (n.x, n.y), n.source) for n in scope.notes])
        refs: dict[str, dict[str, Pose]] = {}
        names = self._names(scope, built)
        # File order, so that the first unanchored entry becomes the origin
        pending: list[Track | Placement] = sorted([*scope.tracks, *scope.placements], key=lambda e: e.source.line)
        order = {e.name: i for i, e in enumerate(pending)}

        first = None
        if not any(_fixed_pose(e) for e in pending):
            first = next((e for e in pending if _anchor(e) is None), None)

        progress = True
        while pending and progress:
            progress = False
            for entry in list(pending):
                anchor = _anchor(entry)
                if entry is first:
                    pose = Pose()
                elif anchor:
                    pose = refs.get(anchor.target, {}).get(anchor.port)
                else:
                    pose = _fixed_pose(entry)
                if pose is None:
                    continue
                pending.remove(entry)
                progress = True
                if isinstance(entry, Track):
                    self._track(built, entry, pose, refs)
                else:
                    self._placement(built, entry, pose, refs)

        for entry in pending:
            anchor = _anchor(entry)
            if anchor is None:
                options = '"from" or "start"' if isinstance(entry, Track) else '"at"'
                built.error(f"{entry.name} has no position. Add {options}", entry.source)
            else:
                built.error(f"{entry.name}: {_ref_problem(anchor, refs, names)}", entry.source)
        built.nodes.sort(key=lambda n: order[n.name])

        for track in scope.tracks:
            if track.to_ref and "end" in refs.get(track.name, {}):
                self._check_target(built, track, refs, names)
        for name, (ref, source) in scope.ports.items():
            pose = refs.get(ref.target, {}).get(ref.port)
            if pose is None:
                built.error(f"Port {name}: {_ref_problem(ref, refs, names)}", source)
            else:
                built.ports[name] = pose
        return built

    def _names(self, scope: Scope, built: BuiltScope) -> set[str]:
        names: dict[str, Source] = {}
        named = [(e.name, e.source) for e in [*scope.tracks, *scope.placements]]
        named += [(p.name, p.source) for track in scope.tracks for p in track.pieces if p.name]
        for name, source in named:
            if name in names:
                built.error(f"Name {name} is already used in line {names[name].line}", source)
            names.setdefault(name, source)
        return set(names)

    def _track(self, built: BuiltScope, track: Track, pose: Pose, refs: dict) -> None:
        node = Node(track.name, "track", track.name, None, track.doc, track.source, start=pose.reversed())
        built.nodes.append(node)
        ports = refs.setdefault(track.name, {})
        ports["start"] = pose.reversed()
        number = 0
        for spec in track.pieces:
            for _ in range(spec.count):
                number += 1
                if pose is None:
                    built.error("No track piece may follow a bumper", spec.source)
                    return
                try:
                    piece = self.catalog.piece(spec.article, spec.direction)
                    entry, exit_ = spec.route or piece.default_route
                    if exit_ is not None and piece.route(entry, exit_) is None:
                        options = ", ".join(f"{r.start}>{r.end}" for r in piece.routes)
                        raise CatalogError(
                            f"{spec.article} has no route {entry}>{exit_} (available, also reversed: {options})"
                        )
                except CatalogError as error:
                    built.error(str(error), spec.source, (pose.x, pose.y))
                    return
                self.headings[id(track)].append((pose.heading, spec.source))
                placed = PlacedPiece(
                    f"{track.name}/{spec.name or number}",
                    spec.name,
                    piece,
                    spec.direction,
                    _attach(pose, piece.ports[entry]),
                    track.level,
                    spec.doc,
                    spec.source,
                    (entry, exit_),
                )
                built.pieces.append(placed)
                route = piece.route(entry, exit_) if exit_ else piece.routes[0]
                node.length += route.length
                if spec.name:
                    refs.setdefault(spec.name, {}).update({p: placed.port(p) for p in piece.ports})
                pose = placed.port(exit_) if exit_ else None
        if pose:
            ports["end"] = node.end = pose

    def _placement(self, built: BuiltScope, placement: Placement, pose: Pose, refs: dict) -> None:
        if placement.module not in self.document.modules:
            known = ", ".join(sorted(self.document.modules)) or "none"
            built.error(f"Module {placement.module} is unknown (available: {known})", placement.source)
            return
        if placement.module in self.in_progress:
            built.error(f"Module {placement.module} contains itself", placement.source)
            return
        content = self.module(placement.module)
        if placement.port:
            port = content.ports.get(placement.port)
            if port is None:
                known = ", ".join(content.ports) or "none"
                built.error(
                    f"Module {placement.module} has no port {placement.port} (available: {known})", placement.source
                )
                return
            pose = _attach(pose, port)
        refs[placement.name] = self._insert(built, placement, content, pose)

    def _insert(self, built: BuiltScope, placement: Placement, content: BuiltScope, pose: Pose) -> dict[str, Pose]:
        """Copy module content to its position and return its ports."""
        prefix = f"{placement.name}/"
        built.pieces += [replace(p, id=prefix + p.id, pose=pose.compose(p.pose)) for p in content.pieces]
        built.notes += [(t, pose.transform(p), s) for t, p, s in content.notes]
        built.messages += [replace(m, point=m.point and pose.transform(m.point)) for m in content.messages]
        children = [n.moved(pose, prefix) for n in content.nodes]
        ports = {name: pose.compose(p) for name, p in content.ports.items()}
        built.nodes.append(
            Node(
                placement.name,
                "module",
                placement.name,
                placement.module,
                placement.doc or self.document.modules[placement.module].doc,
                placement.source,
                sum(c.length for c in children),
                children=children,
                ports=ports,
            )
        )
        return ports

    def _check_target(self, built: BuiltScope, track: Track, refs: dict, names: set[str]) -> None:
        end = refs[track.name]["end"]
        target = refs.get(track.to_ref.target, {}).get(track.to_ref.port)
        tolerance = self.document.settings.tolerance
        if target is None:
            built.error(f"to {track.to_ref}: {_ref_problem(track.to_ref, refs, names)}", track.to_source)
        elif not fits(end, target, tolerance):
            gap, straights = describe_gap(end, target, self.catalog, tolerance)
            text = f"{track.name} does not reach {track.to_ref}: {gap}"
            if not straights:
                text += self._suggestion(track, end, target, tolerance)
            built.error(text, track.to_source, (end.x, end.y))

    def _suggestion(self, track: Track, end: Pose, target: Pose, tolerance: float) -> str:
        """Find a position in the track where additional straights close the gap."""
        if abs(angle_difference(end.heading + 180, target.heading)) > ANGLE_TOLERANCE:
            return ""
        for heading, source in self.headings[id(track)]:
            offset = Pose(end.x, end.y, heading).inverse().compose(target)
            if abs(offset.y) > tolerance:
                continue
            if offset.x < 0:
                return f". Suggestion: remove {-offset.x:.1f} mm of straight track from line {source.line} on"
            if straights := _matching_straights(offset.x, self.catalog, tolerance):
                return f". Suggestion: insert before the track piece in line {source.line}: {', '.join(straights)}"
        return ""


def _fixed_pose(entry: Track | Placement) -> Pose | None:
    return entry.start if isinstance(entry, Track) else entry.pose


def _anchor(entry: Track | Placement) -> Ref | None:
    return entry.from_ref if isinstance(entry, Track) else entry.at_ref


def _attach(pose: Pose, port: Pose) -> Pose:
    """Position of a part whose port sits on the open pose."""
    return pose.compose(port.reversed().inverse())


def _ref_problem(ref: Ref, refs: dict, names: set[str]) -> str:
    if ref.target not in names:
        return f"{ref.target} is unknown (available: {', '.join(sorted(names))})"
    if ref.target not in refs:
        return f"{ref.target} is not placed because its position is missing or circular"
    return f"{ref.target} has no port {ref.port} (available: {', '.join(refs[ref.target])})"


def fits(a: Pose, b: Pose, tolerance: float) -> bool:
    return a.distance(b) <= tolerance and abs(angle_difference(a.heading + 180, b.heading)) <= ANGLE_TOLERANCE


def describe_gap(end: Pose, target: Pose, catalog: Catalog, tolerance: float) -> tuple[str, list[str] | None]:
    """Describe the offset in the direction of travel, with straights that close it."""
    d = end.inverse().compose(target.reversed())
    angle = angle_difference(d.heading, 0)
    along = f"{d.x:.1f} mm short" if d.x >= 0 else f"{-d.x:.1f} mm too long"
    text = f"{along}, {abs(d.y):.1f} mm to the {'left' if d.y >= 0 else 'right'}, angle {angle:+.1f}°"
    straights = None
    if d.x > 0 and abs(d.y) <= tolerance and abs(angle) <= ANGLE_TOLERANCE:
        if straights := _matching_straights(d.x, catalog, tolerance):
            text += f". Fits: {', '.join(straights)}"
    return text, straights


def _matching_straights(length: float, catalog: Catalog, tolerance: float) -> list[str] | None:
    """Smallest combination of up to four straights for a length."""
    straights: dict[float, str] = {}
    for article, data in catalog.articles.items():
        if data.get("kind") == "straight" and "length" in data and "function" not in data:
            straights.setdefault(data["length"], article)
    for count in range(1, 5):
        combinations = combinations_with_replacement(straights, count)
        best = min(combinations, key=lambda c: abs(sum(c) - length), default=None)
        if best and abs(sum(best) - length) <= tolerance:
            return [straights[l] for l in best]
    return None


# --- Checks on the complete plan --------------------------------------------


def _check(plan: Plan) -> None:
    pieces = plan.content.pieces
    connected = _connect(plan)
    _check_overlaps(plan, pieces, connected)
    _check_clearance(plan, pieces, connected)
    if board := plan.document.settings.board:
        width = plan.catalog.roadbed_width
        outside = [p for p in pieces if any(not (0 <= x <= board[0] and 0 <= y <= board[1]) for x, y in p.footprint(width))]
        if outside:
            text = f"{_plural(len(outside), 'track piece')} outside the board, e.g. {outside[0].title}"
            pose = outside[0].pose
            plan.messages.append(Message("warning", text, outside[0].source, (pose.x, pose.y)))


def _check_inventory(plan: Plan, inventory: Inventory) -> None:
    layout_system = plan.document.settings.system
    if inventory.system and Path(inventory.system).stem != Path(layout_system).stem:
        text = f'Inventory uses track system "{inventory.system}", the layout uses "{layout_system}"'
        plan.messages.append(Message("error", text, inventory.system_source))
        return
    for article in sorted(set(inventory.stock) - set(plan.catalog.articles)):
        text = f"Article {article} is not part of the track system"
        plan.messages.append(Message("warning", text, inventory.sources[article]))

    needed = plan.part_counts()
    plan.parts_check = check = check_parts(needed, inventory, plan.catalog)
    for article, count in sorted(check.missing.items()):
        name = plan.catalog.articles[article]["name"]
        text = f"Inventory lacks {count} x {article} ({name}): {needed[article]} needed, {inventory.stock[article]} available"
        plan.messages.append(Message("error", text))
    for (article, replacement), count in sorted(check.substitutions.items()):
        text = f"Inventory lacks {count} x {article}. Equivalent spare parts for each: {', '.join(replacement)}"
        plan.messages.append(Message("warning", text))


def _check_size(plan: Plan, max_size: tuple[float, float]) -> None:
    limit = f"{max_size[0]:g} x {max_size[1]:g} mm"
    areas = [("Track including roadbed", "error", plan.size()), ("Board", "warning", plan.document.settings.board)]
    for label, severity, size in areas:
        if size is None or _fits_into(size, max_size):
            continue
        text = f"{label} needs {size[0]:.0f} x {size[1]:.0f} mm, "
        if _fits_into(size, max_size[::-1]):
            plan.messages.append(Message("info", f"{text}fits into {limit} only when rotated by 90°"))
            continue
        over = [f"{s - m:.1f} mm too {word}" for s, m, word in zip(size, max_size, ("wide", "deep")) if s > m]
        plan.messages.append(Message(severity, f"{text}exceeds {limit}: {', '.join(over)}"))


def _fits_into(size: tuple[float, float], limit: tuple[float, float]) -> bool:
    return size[0] <= limit[0] and size[1] <= limit[1]


def _connect(plan: Plan) -> set[tuple[int, int]]:
    """Find joints by the position of track ends and report gaps."""
    tolerance = plan.document.settings.tolerance
    pieces = plan.content.pieces
    names = [(i, name) for i, p in enumerate(pieces) for name in p.piece.ports]
    ends = [(i, pieces[i].port(name)) for i, name in names]
    cell = max(GAP_SEARCH_RADIUS, tolerance)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for n, (_, p) in enumerate(ends):
        grid[int(p.x // cell), int(p.y // cell)].append(n)

    pairs = []
    for n, (i, p) in enumerate(ends):
        cx, cy = int(p.x // cell), int(p.y // cell)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for other in grid.get((cx + dx, cy + dy), ()):
                    if other > n and ends[other][0] != i:
                        pairs.append((p.distance(ends[other][1]), n, other))
    pairs.sort()

    used: set[int] = set()
    connected: set[tuple[int, int]] = set()
    for _, a, b in pairs:
        (ia, pa), (ib, pb) = ends[a], ends[b]
        if not fits(pa, pb, tolerance):
            continue
        connected.add((min(ia, ib), max(ia, ib)))
        if a in used or b in used:
            extra = pieces[ib if a in used else ia]
            text = f"Track end is connected more than once, including by {extra.title}"
            plan.messages.append(Message("error", text, extra.source, (pa.x, pa.y)))
            continue
        used |= {a, b}
        plan.joints.append((pa.x, pa.y))
        plan.connections.append((names[a], names[b]))

    plan.open_ends = [(p.x, p.y) for n, (_, p) in enumerate(ends) if n not in used]
    reported = [m.point for m in plan.messages if m.point]
    for distance, a, b in pairs:
        if a in used or b in used or distance > GAP_SEARCH_RADIUS:
            continue
        (ia, pa), (ib, pb) = ends[a], ends[b]
        if abs(angle_difference(pa.heading + 180, pb.heading)) > GAP_SEARCH_ANGLE:
            continue
        if any(Pose(*r).distance(p) < 1 for r in reported for p in (pa, pb)):
            continue
        gap, _ = describe_gap(pa, pb, plan.catalog, tolerance)
        text = f"Almost connected: {pieces[ia].title} and {pieces[ib].title}: {gap}"
        plan.messages.append(Message("warning", text, pieces[ia].source, (pa.x, pa.y)))
    if plan.open_ends:
        plan.messages.append(Message("info", _plural(len(plan.open_ends), "open track end"), None, plan.open_ends[0]))
    return connected


def _check_overlaps(plan: Plan, pieces: list[PlacedPiece], connected: set[tuple[int, int]]) -> None:
    lines = [p.lines() for p in pieces]
    boxes = []
    for piece_lines in lines:
        xs, ys = zip(*(p for line in piece_lines for p in line))
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    order = sorted(range(len(pieces)), key=lambda i: boxes[i][0])
    for n, i in enumerate(order):
        a = boxes[i]
        for j in order[n + 1 :]:
            b = boxes[j]
            if b[0] > a[2]:
                break
            if b[1] > a[3] or b[3] < a[1] or pieces[i].level != pieces[j].level:
                continue
            if (min(i, j), max(i, j)) in connected:
                continue
            if point := _crossing_point(lines[i], lines[j]):
                first, second = pieces[min(i, j)], pieces[max(i, j)]
                text = f"{first.title} and {second.title} overlap on level {first.level}"
                plan.messages.append(Message("error", text, second.source, point))


def _check_clearance(plan: Plan, pieces: list[PlacedPiece], connected: set[tuple[int, int]]) -> None:
    """Warn about tracks side by side with too little spacing."""
    spacing = plan.catalog.min_spacing
    # With errors, positions may be wrong and would cause follow-up warnings.
    if not spacing or any(m.severity == "error" for m in plan.messages):
        return
    reported = [m.point for m in plan.messages if m.point and m.severity == "warning"]
    for spot in find_tight_spots(pieces, connected, spacing):
        if any(Pose(*spot.point).distance(Pose(*p)) < spacing for p in reported):
            continue
        first, second = pieces[spot.first], pieces[spot.second]
        text = f"{first.title} and {second.title} are only {spot.distance:.0f} mm apart, minimum {spacing:g} mm"
        plan.messages.append(Message("warning", text, second.source, spot.point))


def _crossing_point(a: list[list[Point]], b: list[list[Point]]) -> Point | None:
    for la in a:
        for lb in b:
            for p, q in zip(la, la[1:]):
                for r, s in zip(lb, lb[1:]):
                    if point := intersection(p, q, r, s):
                        return point
    return None


# --- Output -----------------------------------------------------------------


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _rounded(p: Point) -> list[float]:
    return [round(p[0], 2), round(p[1], 2)]


def _source(source: Source | None) -> str | None:
    return f"{source.file}:{source.line}" if source else None


def _piece_dict(p: PlacedPiece) -> dict:
    return {
        "id": p.id,
        "article": p.piece.article,
        "kind": p.piece.kind,
        "function": p.piece.function,
        "clipOn": p.piece.clip_on,
        "label": p.piece.name + (f", {p.direction}" if p.direction else ""),
        "name": p.name,
        "group": p.piece.group,
        "level": p.level,
        "doc": p.doc,
        "source": _source(p.source),
        "lines": [[_rounded(point) for point in line] for line in p.lines()],
        "ports": {name: _rounded((p.port(name).x, p.port(name).y)) for name in p.piece.ports},
    }


def _node_dict(n: Node) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "name": n.name,
        "module": n.module,
        "doc": n.doc,
        "source": _source(n.source),
        "length": round(n.length),
        "children": [_node_dict(c) for c in n.children],
    }
