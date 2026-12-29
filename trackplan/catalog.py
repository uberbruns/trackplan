"""Loads track systems (TOML) and derives the geometry of their track pieces."""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .geometry import Point, Pose, arc, straight

CATALOG_DIR = Path(__file__).parent / "catalogs"
ORIGIN = Pose()


class CatalogError(Exception):
    pass


@dataclass(frozen=True)
class Route:
    """Drivable connection between two ports as a polyline."""

    start: str
    end: str
    points: list[Point]
    length: float


@dataclass(frozen=True)
class Piece:
    """Track piece in its own coordinates; ports face outwards."""

    article: str
    kind: str
    name: str
    group: str
    ports: dict[str, Pose]
    routes: list[Route]
    default_route: tuple[str, str | None]
    function: str | None = None
    clip_on: bool = False  # sits on the previous piece and is no track itself

    def route(self, a: str, b: str) -> Route | None:
        return next((r for r in self.routes if {r.start, r.end} == {a, b}), None)


@dataclass
class Catalog:
    name: str
    roadbed_width: float
    gauge: float
    groups: dict[str, dict]
    articles: dict[str, dict] = field(repr=False)
    path: Path = field(repr=False)
    min_spacing: float | None = None

    def piece(self, article: str, direction: str | None = None) -> Piece:
        data = self.articles.get(article)
        if data is None:
            raise CatalogError(f'Article {article} is not part of track system "{self.name}"')
        kind = data["kind"]
        if kind == "curve" and direction is None:
            raise CatalogError(f'Curve {article} needs a direction: "{article} left" or "{article} right"')
        if kind != "curve" and direction is not None:
            raise CatalogError(f'{article} is not a curve, "{direction}" is not allowed here')
        try:
            return _BUILDERS[kind](article, data, direction)
        except KeyError as missing:
            raise CatalogError(f"Catalog entry {article} is incomplete or invalid: {missing}") from None


def load_catalog(name: str, base: Path) -> Catalog:
    """Load a bundled system by name or a TOML file relative to base."""
    path = (base / name).resolve() if name.endswith(".toml") else CATALOG_DIR / f"{name}.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return Catalog(
            data["name"],
            data["roadbed_width"],
            data["gauge"],
            data.get("groups", {}),
            data["articles"],
            path,
            data.get("min_spacing"),
        )
    except OSError:
        known = ", ".join(sorted(p.stem for p in CATALOG_DIR.glob("*.toml")))
        raise CatalogError(f'Track system "{name}" not found (bundled: {known})') from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, KeyError) as error:
        raise CatalogError(f"Catalog {path.name} is invalid: {error}") from None


# --- Piece builders ---------------------------------------------------------


def _route(start: str, end: str, *segments: tuple, origin: Pose = ORIGIN) -> tuple[Route, Pose]:
    """Join segments (length,) or (radius, angle) into a route."""
    points: list[Point] = [(origin.x, origin.y)]
    pose, length = origin, 0.0
    for segment in segments:
        if len(segment) == 1:
            part, pose = straight(pose, segment[0])
            length += segment[0]
        else:
            part, pose = arc(pose, *segment)
            length += segment[0] * math.radians(abs(segment[1]))
        points += part[1:]
    return Route(start, end, points, length), pose


def _piece(article: str, d: dict, ports: dict, routes: list[Route], default: tuple) -> Piece:
    return Piece(article, d["kind"], d["name"], d["group"], ports, routes, default, d.get("function"), d.get("clip_on", False))


def _straight(article: str, d: dict, _: str | None) -> Piece:
    route, end = _route("a", "b", (d["length"],))
    return _piece(article, d, {"a": ORIGIN.reversed(), "b": end}, [route], ("a", "b"))


def _curve(article: str, d: dict, direction: str | None) -> Piece:
    route, end = _route("a", "b", (d["radius"], d["angle"] * _side(direction)))
    return _piece(article, d, {"a": ORIGIN.reversed(), "b": end}, [route], ("a", "b"))


def _turnout(article: str, d: dict, _: str | None) -> Piece:
    through, through_end = _route("entry", "through", (d["length"],))
    diverging, diverging_end = _route("entry", "diverging", (d["radius"], d["angle"] * _side(d["direction"])))
    ports = {"entry": ORIGIN.reversed(), "through": through_end, "diverging": diverging_end}
    return _piece(article, d, ports, [through, diverging], ("entry", "through"))


def _curved_turnout(article: str, d: dict, _: str | None) -> Piece:
    angle = d["angle"] * _side(d["direction"])
    inner, inner_end = _route("entry", "inner", (d["radius"], angle))
    outer, outer_end = _route("entry", "outer", (d["offset"],), (d["radius"], angle))
    ports = {"entry": ORIGIN.reversed(), "inner": inner_end, "outer": outer_end}
    return _piece(article, d, ports, [inner, outer], ("entry", "inner"))


def _three_way_turnout(article: str, d: dict, _: str | None) -> Piece:
    through, through_end = _route("entry", "through", (d["length"],))
    left, left_end = _route("entry", "left", (d["radius"], d["angle"]))
    right, right_end = _route("entry", "right", (d["radius"], -d["angle"]))
    ports = {"entry": ORIGIN.reversed(), "through": through_end, "left": left_end, "right": right_end}
    return _piece(article, d, ports, [through, left, right], ("entry", "through"))


def _crossing(article: str, d: dict, _: str | None) -> Piece:
    """Track a lies on the x axis, track b is rotated left about the centre."""
    length, angle = d["length"], d["angle"]
    centre = Pose(length / 2, 0, angle)
    b_start = centre.compose(Pose(-length / 2, 0, 0))
    a, a_end = _route("a1", "a2", (length,))
    b, b_end = _route("b1", "b2", (length,), origin=b_start)
    routes = [a, b]
    if d["kind"] == "double_slip":
        radius = length / 2 / math.tan(math.radians(angle / 2))
        routes.append(_route("a1", "b2", (radius, angle))[0])
        routes.append(_route("b1", "a2", (radius, -angle), origin=b_start)[0])
    ports = {"a1": ORIGIN.reversed(), "a2": a_end, "b1": b_start.reversed(), "b2": b_end}
    return _piece(article, d, ports, routes, ("a1", "a2"))


def _bumper(article: str, d: dict, _: str | None) -> Piece:
    if d.get("clip_on"):
        # Sits on the end of the previous piece and adds no track.
        on_track = Route("a", "stop", [(-d["length"], 0.0), (0.0, 0.0)], 0.0)
        return _piece(article, d, {"a": ORIGIN.reversed()}, [on_track], ("a", None))
    route, _end = _route("a", "stop", (d["length"],))
    return _piece(article, d, {"a": ORIGIN.reversed()}, [route], ("a", None))


def _side(direction: str | None) -> int:
    return {"left": 1, "right": -1}[direction or ""]


_BUILDERS = {
    "straight": _straight,
    "curve": _curve,
    "turnout": _turnout,
    "curved_turnout": _curved_turnout,
    "three_way_turnout": _three_way_turnout,
    "crossing": _crossing,
    "double_slip": _crossing,
    "bumper": _bumper,
}
