"""Plane geometry in millimetres and degrees.

x points right, y points up, angles are counterclockwise.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float]

ARC_STEP_DEGREES = 1.5


def angle_difference(a: float, b: float) -> float:
    """Smallest signed angle from b to a (-180 to 180)."""
    return (a - b + 180) % 360 - 180


@dataclass(frozen=True)
class Pose:
    """Position with a heading."""

    x: float = 0.0
    y: float = 0.0
    heading: float = 0.0

    def compose(self, local: Pose) -> Pose:
        """Convert a pose from this pose's local frame."""
        x, y = self.transform((local.x, local.y))
        return Pose(x, y, (self.heading + local.heading) % 360)

    def transform(self, p: Point) -> Point:
        c, s = math.cos(math.radians(self.heading)), math.sin(math.radians(self.heading))
        return (self.x + c * p[0] - s * p[1], self.y + s * p[0] + c * p[1])

    def inverse(self) -> Pose:
        c, s = math.cos(math.radians(self.heading)), math.sin(math.radians(self.heading))
        return Pose(-c * self.x - s * self.y, s * self.x - c * self.y, -self.heading % 360)

    def reversed(self) -> Pose:
        """Same position, opposite heading."""
        return Pose(self.x, self.y, (self.heading + 180) % 360)

    def distance(self, other: Pose) -> float:
        return math.hypot(self.x - other.x, self.y - other.y)


def straight(start: Pose, length: float) -> tuple[list[Point], Pose]:
    end = start.compose(Pose(length, 0, 0))
    return [(start.x, start.y), (end.x, end.y)], end


def arc(start: Pose, radius: float, angle: float) -> tuple[list[Point], Pose]:
    """Circular arc as a polyline; a positive angle curves left."""
    side = 1 if angle >= 0 else -1

    def pose(a: float) -> Pose:
        r = math.radians(abs(a))
        return start.compose(Pose(radius * math.sin(r), side * radius * (1 - math.cos(r)), a))

    steps = max(2, math.ceil(abs(angle) / ARC_STEP_DEGREES))
    poses = [pose(angle * i / steps) for i in range(steps + 1)]
    return [(p.x, p.y) for p in poses], poses[-1]


def parallel(points: list[Point], distance: float) -> list[Point]:
    """Parallel of a polyline; a positive distance lies to the left."""
    result = []
    for i, (x, y) in enumerate(points):
        ax, ay = points[max(0, i - 1)]
        bx, by = points[min(len(points) - 1, i + 1)]
        length = math.hypot(bx - ax, by - ay) or 1.0
        result.append((x - (by - ay) / length * distance, y + (bx - ax) / length * distance))
    return result


def intersection(a: Point, b: Point, c: Point, d: Point) -> Point | None:
    """Intersection of segments ab and cd, or None."""
    rx, ry, sx, sy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
    denominator = rx * sy - ry * sx
    if abs(denominator) < 1e-9:
        return None
    t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / denominator
    u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / denominator
    if 0 <= t <= 1 and 0 <= u <= 1:
        return (a[0] + t * rx, a[1] + t * ry)
    return None
