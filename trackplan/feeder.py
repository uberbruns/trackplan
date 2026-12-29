"""Compares positions of the feeder track by the electrical resistance to the rest of the layout."""

from __future__ import annotations

import heapq
from collections import defaultdict
from dataclasses import dataclass

from .layout import PlacedPiece, Plan

# Losses relative to one rail joint. The real values are unknown and depend on
# the age of the track, so positions are compared under every combination.
RAIL_LOSSES = (0.3, 1.0)  # per metre of track
TURNOUT_LOSSES = (0.0, 2.0, 5.0, 10.0)  # per pass through a turnout, crossing or slip
FAR = 3  # track behind this many turnouts counts as far away

Links = list[tuple[int, int]]


@dataclass(frozen=True)
class Position:
    """A place for the feeder track, rated as the only feeder of its network.

    The excess values compare the resistance with the best position in the
    network: 0.1 is 10 % more, on average over all assumed losses.
    """

    index: int
    network: int
    used: bool  # the plan has a feeder track here
    weakest: float  # excess at the piece with the highest resistance
    average: float  # excess on average over all pieces
    turnouts: int  # most turnouts between the feeder and any piece
    far_length: float  # track behind FAR or more turnouts in mm

    @property
    def score(self) -> float:
        return self.weakest + self.average


def feeder_article(plan: Plan) -> str | None:
    articles = plan.catalog.articles.items()
    return next((article for article, data in articles if data.get("function") == "feeder"), None)


def feeder_positions(plan: Plan) -> list[Position]:
    """Feeder tracks of the plan and straights that could be swapped with one, best first.

    Assumes that turnouts, crossings and slips conduct to all their ports in
    every setting.
    """
    article = feeder_article(plan)
    if article is None:
        return []
    pieces = plan.content.pieces
    links = [
        (a, b)
        for (a, _), (b, _) in plan.connections
        if a != b and not pieces[a].piece.clip_on and not pieces[b].piece.clip_on
    ]
    candidates = _candidates(plan, article)
    positions = []
    for number, network in enumerate(_networks(pieces, links)):
        inside = [i for i in network if i in candidates]
        if inside:
            positions += _rate(pieces, links, network, inside, number, article)
    return sorted(positions, key=lambda p: (p.network, p.score, p.index))


def _candidates(plan: Plan, article: str) -> set[int]:
    length = plan.catalog.articles[article].get("length")
    # A line of a module that is placed several times would need several feeders.
    places = defaultdict(set)
    for p in plan.content.pieces:
        places[p.source].add(p.id.rpartition("/")[0])
    return {
        i
        for i, p in enumerate(plan.content.pieces)
        if p.piece.article == article
        or (
            p.piece.kind == "straight"
            and p.piece.function is None
            and p.piece.routes[0].length == length
            and len(places[p.source]) == 1
        )
    }


def _networks(pieces: list[PlacedPiece], links: Links) -> list[list[int]]:
    """Connected pieces, in the order of the plan. Clip-on buffer stops are no track."""
    near = _neighbours(links)
    networks, seen = [], set()
    for start, placed in enumerate(pieces):
        if start in seen or placed.piece.clip_on:
            continue
        found, pending = {start}, [start]
        while pending:
            new = near[pending.pop()] - found
            found |= new
            pending += new
        seen |= found
        networks.append(sorted(found))
    return networks


def _neighbours(links: Links) -> defaultdict[int, set[int]]:
    near = defaultdict(set)
    for a, b in links:
        near[a].add(b)
        near[b].add(a)
    return near


def _rate(
    pieces: list[PlacedPiece], links: Links, network: list[int], candidates: list[int], number: int, article: str
) -> list[Position]:
    weakest, average = dict.fromkeys(candidates, 0.0), dict.fromkeys(candidates, 0.0)
    cases = [(rail, turnout) for rail in RAIL_LOSSES for turnout in TURNOUT_LOSSES]
    for rail, turnout in cases:
        table = _resistances(pieces, links, network, candidates, rail, turnout)
        for excess, values in (
            (weakest, {i: max(row) for i, row in table.items()}),
            (average, {i: sum(row) / len(row) for i, row in table.items()}),
        ):
            best = min(values.values())
            for i, value in values.items():
                excess[i] += (value / best - 1 if best else 0.0) / len(cases)

    near = _neighbours(links)
    positions = []
    for i in candidates:
        passed = _turnouts_passed(pieces, near, i)
        far = sum(_length(pieces[j]) for j, n in passed.items() if n >= FAR and not _is_junction(pieces[j]))
        used = pieces[i].piece.article == article
        positions.append(Position(i, number, used, weakest[i], average[i], max(passed.values()), far))
    return positions


def _resistances(
    pieces: list[PlacedPiece], links: Links, network: list[int], sources: list[int], rail: float, turnout: float
) -> dict[int, list[float]]:
    """Resistance from the middle of every source to the middle of every piece.

    Parallel ways share the current, so this solves the whole network: with
    one piece as reference, the inverse of the conductance matrix contains the
    resistance between any two pieces.
    """
    row = {piece: n for n, piece in enumerate(network[1:])}
    loss = {i: _length(pieces[i]) / 1000 * rail + turnout * _is_junction(pieces[i]) for i in network}
    size = len(row)
    matrix = [[0.0] * size for _ in range(size)]
    for a, b in links:
        if a not in loss:
            continue
        conductance = 1 / (1 + (loss[a] + loss[b]) / 2)
        for one, other in ((a, b), (b, a)):
            if one in row:
                matrix[row[one]][row[one]] += conductance
                if other in row:
                    matrix[row[one]][row[other]] -= conductance
    inverse = _invert(matrix)

    def entry(a: int, b: int) -> float:
        return inverse[row[a]][row[b]] if a in row and b in row else 0.0

    return {s: [entry(s, s) + entry(i, i) - 2 * entry(s, i) for i in network] for s in sources}


def _invert(matrix: list[list[float]]) -> list[list[float]]:
    """Gauss-Jordan elimination. Conductance matrices need no pivot search."""
    size = len(matrix)
    rows = [[*line, *(float(i == j) for j in range(size))] for i, line in enumerate(matrix)]
    for n in range(size):
        pivot = rows[n][n]
        rows[n] = base = [v / pivot for v in rows[n]]
        for i, line in enumerate(rows):
            if i != n and (factor := line[n]):
                rows[i] = [v - factor * b for v, b in zip(line, base)]
    return [line[size:] for line in rows]


def _turnouts_passed(pieces: list[PlacedPiece], near: dict[int, set[int]], start: int) -> dict[int, int]:
    """Fewest turnouts, crossings and slips between a piece and every other one."""
    passed, pending = {start: 0}, [(0, start)]
    while pending:
        number, i = heapq.heappop(pending)
        if number > passed[i]:
            continue
        onward = number + _is_junction(pieces[i])
        for j in near[i]:
            if j not in passed or onward < passed[j]:
                passed[j] = onward
                heapq.heappush(pending, (onward, j))
    return passed


def _is_junction(placed: PlacedPiece) -> bool:
    return len(placed.piece.ports) > 2


def _length(placed: PlacedPiece) -> float:
    return placed.piece.routes[0].length
