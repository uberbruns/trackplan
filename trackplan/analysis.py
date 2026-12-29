"""Answers questions about a computed plan: topology, free space, gaps, matching straights."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import count

from .catalog import Catalog
from .clearance import ROUNDING, distance_to_lines
from .geometry import Pose, angle_difference
from .layout import End, Node, PlacedPiece, Plan

STEP = 5.0  # distance between the measured points of a free run
MAX_RUN = 5000.0
OWN_TRACK = 1.5  # a run may be close to its own siding for this multiple of the minimum spacing


# --- Topology ---------------------------------------------------------------


@dataclass
class Section:
    """Track between two junctions, buffer stops or open ends.

    Junctions are pieces with more than two ports. An end is None if the track
    is open there. In a closed ring without a junction, both ends are None.
    """

    start: End | None
    end: End | None
    pieces: list[int] = field(default_factory=list)
    length: float = 0.0  # without junctions and buffer stops
    ring: bool = False


@dataclass
class Topology:
    sections: list[Section]
    networks: int  # number of separate track networks
    reversing: bool  # a train can change its direction of travel without backing up

    def sidings(self, plan: Plan) -> list[Section]:
        """Sections from a junction to a buffer stop or an open end."""
        pieces = plan.content.pieces
        return [
            s
            for s in self.sections
            if s.start and len(pieces[s.start[0]].piece.ports) > 2 and (s.end is None or is_stop(plan, s.end[0]))
        ]


def is_stop(plan: Plan, index: int) -> bool:
    return len(plan.content.pieces[index].piece.ports) == 1


def topology(plan: Plan) -> Topology:
    links = _links(plan)
    ports = [list(p.piece.ports) for p in plan.content.pieces]
    seen: set[int] = set()
    done: set[End] = set()
    sections = []

    def walk(section: Section, end: End) -> Section:
        """Follow the track that leaves a piece at the given end."""
        while link := links.get(end):
            index, port = link
            if len(ports[index]) != 2:
                section.end = link
                return section
            if index in seen:
                section.ring = True
                return section
            seen.add(index)
            _add(plan, section, index)
            end = index, next(p for p in ports[index] if p != port)
        return section

    # Junctions first, so that a siding starts at its junction and ends at the stop
    nodes = [i for i in range(len(ports)) if len(ports[i]) != 2]
    for i in sorted(nodes, key=lambda i: (len(ports[i]) == 1, i)):
        for port in ports[i]:
            if (i, port) not in done:
                section = walk(Section((i, port), None), (i, port))
                done |= {(i, port), section.end}
                sections.append(section)

    # Track without any junction: open track first, the rest are rings
    plain = [i for i in range(len(ports)) if len(ports[i]) == 2]
    for i in sorted(plain, key=lambda i: (all((i, p) in links for p in ports[i]), i)):
        if i not in seen:
            seen.add(i)
            section = Section(None, None)
            _add(plan, section, i)
            far = next((b for a, b in (ports[i], ports[i][::-1]) if (i, a) not in links), ports[i][1])
            sections.append(walk(section, (i, far)))

    return Topology(sections, _count_networks(len(ports), links), _can_reverse(plan, links))


def _add(plan: Plan, section: Section, index: int) -> None:
    section.pieces.append(index)
    section.length += plan.content.pieces[index].piece.routes[0].length


def _links(plan: Plan) -> dict[End, End]:
    return {a: b for pair in plan.connections for a, b in (pair, pair[::-1])}


def _count_networks(pieces: int, links: dict[End, End]) -> int:
    remaining, networks = set(range(pieces)), 0
    neighbours: dict[int, set[int]] = {i: set() for i in remaining}
    for (i, _), (j, _) in links.items():
        neighbours[i].add(j)
    while remaining:
        networks += 1
        pending = [remaining.pop()]
        while pending:
            near = neighbours[pending.pop()] & remaining
            remaining -= near
            pending += near
    return networks


def _can_reverse(plan: Plan, links: dict[End, End]) -> bool:
    """Whether a train can pass some joint again in the opposite direction."""

    def onward(end: End) -> Iterator[End]:
        index, port = links[end]
        for route in plan.content.pieces[index].piece.routes:
            far = route.end if route.start == port else route.start if route.end == port else None
            if far is not None and (index, far) in links:
                yield index, far

    for start in links:
        seen, pending = {start}, [start]
        while pending:
            for end in onward(pending.pop()):
                if end == links[start]:
                    return True
                if end not in seen:
                    seen.add(end)
                    pending.append(end)
    return False


# --- Driving ----------------------------------------------------------------


@dataclass
class Trip:
    """Way of a train while every turnout keeps its position."""

    steps: list[tuple[int, str, str]] = field(default_factory=list)  # piece, entry port, exit port
    length: float = 0.0
    turned: float = 0.0  # sum of all curves in degrees, positive to the left
    closed: bool = False  # the train returns to its start and repeats the trip
    stopped_by: End | None = None  # buffer stop or turnout set against the train

def drive(plan: Plan, start: int, backwards: bool = False) -> Trip:
    """Follow a train from a piece. Turnouts are set as the plan writes their routes.

    Crossings and double slips set to straight ahead let both tracks pass.
    """
    pieces, links = plan.content.pieces, _links(plan)
    entry, exit_ = pieces[start].route
    trip, end = Trip(), (start, exit_ if backwards else entry)
    first = end
    while True:
        index, port = end
        far = port and passage(pieces[index], port)
        if far is None:
            trip.stopped_by = end
            return trip
        piece = pieces[index]
        trip.steps.append((index, port, far))
        trip.length += piece.piece.route(port, far).length
        trip.turned += angle_difference(piece.port(far).heading, piece.port(port).heading + 180)
        end = links.get((index, far))
        if end is None:
            return trip
        if end == first:
            trip.closed = True
            return trip


def passage(placed: PlacedPiece, port: str) -> str | None:
    """Port a train leaves from, None if it cannot pass."""
    a, b = placed.route
    if b is None:
        return None
    if port in (a, b):
        return b if port == a else a
    # On crossings and double slips, the other two ports are connected as well.
    others = [p for p in placed.piece.ports if p not in (a, b)]
    if len(others) == 2 and placed.piece.route(*others):
        return others[0] if port == others[1] else others[1]
    return None


# --- Free space -------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """How far track can continue from a track end."""

    radius: float | None  # None for a straight
    side: str | None
    length: float
    blocker: int | str | None  # index of the piece in the way, "board", or None at the search limit


def room(plan: Plan, section: Section) -> list[Run]:
    """Free length at the end of a siding, straight ahead and for every radius."""
    pieces = plan.content.pieces
    if section.end:
        pose = pieces[section.end[0]].port(section.end[1]).reversed()
    elif section.pieces:
        last = section.pieces[-1]
        connected = _links(plan)
        port = next(p for p in reversed(list(pieces[last].piece.ports)) if (last, p) not in connected)
        pose = pieces[last].port(port)
    else:
        pose = pieces[section.start[0]].port(section.start[1])
    own = set(section.pieces) | {section.start[0]}
    level = pieces[(section.pieces or [section.start[0]])[-1]].level

    others = []
    for i, piece in enumerate(pieces):
        if piece.level == level and not (section.end and i == section.end[0]) and any(r.length for r in piece.piece.routes):
            lines = piece.lines()
            xs, ys = zip(*(p for line in lines for p in line))
            others.append((i, lines, (min(xs), min(ys), max(xs), max(ys))))

    radii = {d["radius"] for d in plan.catalog.articles.values() if d["kind"] == "curve"}
    runs = [_free_run(plan, pose, None, None, others, own)]
    return runs + [_free_run(plan, pose, r, side, others, own) for r in sorted(radii) for side in ("left", "right")]


def _free_run(plan: Plan, start: Pose, radius: float | None, side: str | None, others: list, own: set[int]) -> Run:
    spacing = plan.catalog.min_spacing or plan.catalog.roadbed_width
    limit, half = spacing - ROUNDING, plan.catalog.roadbed_width / 2
    board = plan.document.settings.board
    longest = min(MAX_RUN, 2 * math.pi * radius) if radius else MAX_RUN
    before: dict[int, float] = {}
    for n in count():
        s = n * STEP
        length = max(0.0, s - STEP)  # last position that was free
        if s > longest:
            return Run(radius, side, longest, None)
        pose = start.compose(_along(s, radius, side))
        if board:
            edges = [pose.transform((0, y)) for y in (half, -half)]
            if any(not (0 <= x <= board[0] and 0 <= y <= board[1]) for x, y in edges):
                return Run(radius, side, length, "board")
        near = {}
        for i, lines, (x0, y0, x1, y1) in others:
            if i in own and s < OWN_TRACK * spacing:
                continue
            if x0 - limit < pose.x < x1 + limit and y0 - limit < pose.y < y1 + limit:
                distance = distance_to_lines((pose.x, pose.y), lines)
                if distance < limit:
                    near[i] = distance
        # Track that is already close at the start, e.g. next to a turnout, may only move away.
        blockers = [i for i, d in near.items() if n and d <= before.get(i, math.inf)]
        if blockers:
            return Run(radius, side, length, min(blockers, key=lambda i: (near[i], i)))
        before = near


def _along(s: float, radius: float | None, side: str | None) -> Pose:
    if radius is None:
        return Pose(s, 0, 0)
    sign, angle = 1 if side == "left" else -1, s / radius
    return Pose(radius * math.sin(angle), sign * radius * (1 - math.cos(angle)), sign * math.degrees(angle))


# --- Track ends and gaps ----------------------------------------------------


def find_end(plan: Plan, ref: str) -> Pose:
    """Track end by name, e.g. "Station.east", "Station/Track2.end" or "W1.diverging".

    All parts of the path except the last can be left out if the name stays unique.
    """
    name, _, port = ref.rpartition(".")
    targets: dict[str, dict[str, Pose]] = {}

    def collect(nodes: list[Node]) -> None:
        for n in nodes:
            targets[n.id] = n.ports or {k: p for k, p in (("start", n.start), ("end", n.end)) if p}
            collect(n.children)

    collect(plan.content.nodes)
    targets |= {p.id: {k: p.port(k) for k in p.piece.ports} for p in plan.content.pieces}
    found = [name] if name in targets else [t for t in targets if _abbreviates(name, t)]
    if not name or not found:
        raise ValueError(f'"{ref}" is unknown. Expected <module, track or track piece>.<port>, e.g. Track1.end')
    if len(found) > 1:
        raise ValueError(f'"{name}" is ambiguous: {", ".join(found)}')
    if port not in targets[found[0]]:
        raise ValueError(f"{found[0]} has no port {port} (available: {', '.join(targets[found[0]])})")
    return targets[found[0]][port]


def _abbreviates(name: str, path: str) -> bool:
    """Whether name is the path with some of the parts before the last left out."""
    *parts, last = name.split("/")
    *full, end = path.split("/")
    remaining = iter(full)
    return last == end and all(part in remaining for part in parts)


# --- Matching straights -----------------------------------------------------


def spare_parts(plan: Plan) -> Counter:
    """Stock minus used parts, negative if parts are missing."""
    spare = Counter(plan.inventory.stock)
    spare.subtract(plan.part_counts())
    return spare


def matching_straights(
    length: float, catalog: Catalog, stock: Counter | None = None, tolerance: float = 2.0
) -> list[tuple[Counter, float]]:
    """Combinations of straights for a length, with their deviation.

    Starts with the fewest pieces. Every further combination needs more pieces
    and is more exact. A stock limits the number of pieces per article.
    """
    lengths = {
        article: round(data["length"] * 10)
        for article, data in catalog.articles.items()
        if data["kind"] == "straight" and "function" not in data and (stock is None or stock[article] > 0)
    }
    target, longest = length * 10, math.floor((length + tolerance) * 10)
    # Fewest pieces for every reachable length in units of 0.1 mm
    best: dict[int, tuple[int, tuple]] = {0: (0, ())}
    for article, unit in sorted(lengths.items(), key=lambda item: (-item[1], item[0])):
        for total, (number, parts) in list(best.items()):
            available = (longest - total) // unit
            if stock is not None:
                available = min(available, stock[article])
            for n in range(1, available + 1):
                reached = total + n * unit
                if reached not in best or number + n < best[reached][0]:
                    best[reached] = number + n, (*parts, (article, n))

    result, deviation = [], math.inf
    close = [(n, abs(t - target), t, parts) for t, (n, parts) in best.items() if n and abs(t - target) <= tolerance * 10]
    for _, off, total, parts in sorted(close):
        if off < deviation:
            deviation = off
            result.append((Counter(dict(parts)), (total - target) / 10))
    return result
