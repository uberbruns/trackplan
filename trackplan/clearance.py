"""Finds places where tracks on the same level run too close to each other.

Distances are measured between track centres. Tracks that leave the same
turnout or crossing start close together. They are accepted as long as their
spacing keeps growing up to the minimum.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .geometry import Point, angle_difference

if TYPE_CHECKING:
    from .layout import PlacedPiece

STEP = 10.0  # distance between the measured points
REACH = 600.0  # length of the branches followed behind a turnout
GROWTH_LENGTH = 40.0  # over this length ...
MIN_GROWTH = 0.5  # ... the spacing of two branches has to grow by this much
ROUNDING = 0.5  # permitted shortfall, catalog dimensions are rounded


@dataclass(frozen=True)
class TightSpot:
    distance: float
    first: int
    second: int
    point: Point


def find_tight_spots(pieces: list[PlacedPiece], connected: set[tuple[int, int]], min_spacing: float) -> list[TightSpot]:
    """The narrowest point of every section with too little spacing."""
    network = _Network(pieces, connected)
    limit = min_spacing - ROUNDING
    accepted = _accepted_near_turnouts(network, limit)

    found: dict[tuple[int, int], TightSpot] = {}
    for i, j in _neighbours(network, limit):
        for a, b in ((i, j), (j, i)):
            for r, samples in enumerate(network.samples[a]):
                for k, (point, _) in enumerate(samples):
                    if b in accepted.get((a, r, k), ()) or b in accepted.get(a, ()):
                        continue
                    distance = distance_to_lines(point, network.lines[b])
                    if distance >= limit or network.on_same_track(a, r, k, b, 1.3 * min_spacing):
                        continue
                    if (i, j) not in found or distance < found[i, j].distance:
                        found[i, j] = TightSpot(distance, i, j, point)
    return _narrowest(found, connected)


class _Network:
    """Track pieces with their connections and points at regular distances."""

    def __init__(self, pieces: list[PlacedPiece], connected: set[tuple[int, int]]):
        self.pieces = pieces
        self.lines = [p.lines() for p in pieces]
        # Per piece and route: points with their distance from the route start
        self.samples = [[_sampled(line) for line in lines] for lines in self.lines]
        self.links: dict[tuple[int, str], tuple[int, str]] = {}
        for i, j in connected:
            _, p, q = min(
                (pieces[i].port(p).distance(pieces[j].port(q)), p, q)
                for p in pieces[i].piece.ports
                for q in pieces[j].piece.ports
                if abs(angle_difference(pieces[i].port(p).heading + 180, pieces[j].port(q).heading)) < 90
            )
            self.links[i, p] = (j, q)
            self.links[j, q] = (i, p)

    def routes_from(self, i: int, port: str) -> Iterator[tuple[int, str, list[tuple[int, float]]]]:
        """Routes from a port: index, far port and samples with their distance from the port."""
        for r, route in enumerate(self.pieces[i].piece.routes):
            samples = self.samples[i][r]
            if route.start == port:
                yield r, route.end, [(k, s) for k, (_, s) in enumerate(samples)]
            elif route.end == port:
                length = samples[-1][1]
                yield r, route.start, [(k, length - s) for k, (_, s) in reversed(list(enumerate(samples)))]

    def behind(self, i: int, port: str, reach: float) -> dict[int, float]:
        """Pieces behind a port and the track length up to them."""
        result: dict[int, float] = {}
        pending = [(self.links.get((i, port)), 0.0)]
        while pending:
            link, distance = pending.pop()
            if link is None or distance > reach or result.get(link[0], math.inf) <= distance:
                continue
            result[link[0]] = distance
            for _, far, samples in self.routes_from(*link):
                pending.append((self.links.get((link[0], far)), distance + samples[-1][1]))
        return result

    def on_same_track(self, i: int, r: int, k: int, other: int, reach: float) -> bool:
        """Whether the other piece follows within a short length of track."""
        route, samples = self.pieces[i].piece.routes[r], self.samples[i][r]
        s, length = samples[k][1], samples[-1][1]
        return any(
            rest <= reach and other in self.behind(i, port, reach - rest)
            for port, rest in ((route.start, s), (route.end, length - s))
        )


def _accepted_near_turnouts(network: _Network, limit: float) -> dict:
    """Pieces that may be close, by sample (piece, route, index) or by turnout (piece)."""
    accepted: dict = defaultdict(set)
    for i, placed in enumerate(network.pieces):
        piece = placed.piece
        for a in piece.ports:
            for b in piece.ports:
                if a == b or piece.route(a, b):
                    continue
                # Branch a is followed away from the turnout, next to branch b.
                others = {i, *network.behind(i, b, REACH)}
                lines = [line for r, line in zip(piece.routes, network.lines[i]) if b in (r.start, r.end)]
                lines += [line for j in others - {i} for line in network.lines[j]]
                for j, r, k in _diverging(network, i, a, lines, limit):
                    accepted[j, r, k] |= others
                    accepted[i].add(j)
    return accepted


def _diverging(
    network: _Network, i: int, port: str, lines: list[list[Point]], limit: float
) -> Iterator[tuple[int, int, int]]:
    """Samples behind a port up to the point where the spacing suffices or stops growing."""
    pending = [(network.links.get((i, port)), 0.0, [])]
    while pending:
        link, start, history = pending.pop()
        if link is None or start > REACH:
            continue
        j = link[0]
        for r, far, samples in network.routes_from(*link):
            measured = list(history)
            for k, s in samples:
                distance = distance_to_lines(network.samples[j][r][k][0], lines)
                before = next((d for t, d in reversed(measured) if t <= start + s - GROWTH_LENGTH), None)
                if distance >= limit or (before is not None and distance < before + MIN_GROWTH):
                    break
                measured.append((start + s, distance))
                yield j, r, k
            else:
                pending.append((network.links.get((j, far)), start + samples[-1][1], measured))


def _neighbours(network: _Network, limit: float) -> Iterator[tuple[int, int]]:
    """Pairs of pieces on the same level whose surrounding boxes are close enough."""
    boxes = []
    for lines in network.lines:
        xs, ys = zip(*(p for line in lines for p in line))
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    # Pieces without a length of their own are clipped onto other track.
    own_track = [i for i, p in enumerate(network.pieces) if any(r.length for r in p.piece.routes)]
    order = sorted(own_track, key=lambda i: boxes[i][0])
    for n, i in enumerate(order):
        a = boxes[i]
        for j in order[n + 1 :]:
            b = boxes[j]
            if b[0] > a[2] + limit:
                break
            if b[1] <= a[3] + limit and b[3] >= a[1] - limit and network.pieces[i].level == network.pieces[j].level:
                yield min(i, j), max(i, j)


def _narrowest(found: dict[tuple[int, int], TightSpot], connected: set[tuple[int, int]]) -> list[TightSpot]:
    """Combine pairs along the same two tracks into their narrowest point."""

    def adjacent(a: int, b: int) -> bool:
        return a == b or (min(a, b), max(a, b)) in connected

    result, remaining = [], set(found)
    while remaining:
        group, pending = [], [remaining.pop()]
        while pending:
            i, j = pending.pop()
            group.append(found[i, j])
            near = {
                (k, l)
                for k, l in remaining
                if (adjacent(i, k) and adjacent(j, l)) or (adjacent(i, l) and adjacent(j, k))
            }
            remaining -= near
            pending += near
        result.append(min(group, key=lambda s: (s.distance, s.first, s.second)))
    return sorted(result, key=lambda s: (s.first, s.second))


def _sampled(line: list[Point]) -> list[tuple[Point, float]]:
    samples, s = [(line[0], 0.0)], 0.0
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        length = math.hypot(bx - ax, by - ay)
        parts = max(1, math.ceil(length / STEP))
        for n in range(1, parts + 1):
            t = n / parts
            samples.append(((ax + (bx - ax) * t, ay + (by - ay) * t), s + length * t))
        s += length
    return samples


def distance_to_lines(p: Point, lines: list[list[Point]]) -> float:
    """Distance from a point to the nearest polyline."""
    best = math.inf
    for line in lines:
        for (ax, ay), (bx, by) in zip(line, line[1:]):
            dx, dy = bx - ax, by - ay
            square = dx * dx + dy * dy
            t = min(1.0, max(0.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / square)) if square else 0.0
            best = min(best, math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy))
    return best
