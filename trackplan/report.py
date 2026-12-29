"""Text output of the command line."""

from __future__ import annotations

from collections import Counter

from .analysis import Run, Section, drive, find_end, is_stop, matching_straights, room, spare_parts, topology
from .catalog import Catalog
from .clearance import ROUNDING, find_tight_spots
from .feeder import FAR, Position, feeder_article, feeder_positions
from .layout import End, Node, Plan, describe_gap, fits

CLOSE = 5.0  # by default, spacings up to this much above the minimum are listed
LISTED_TRACKS = 5  # tracks for which the best feeder position is listed


def print_check(plan: Plan, max_size: tuple[float, float] | None) -> None:
    print(f"Layout: {plan.document.settings.title}")
    if size := plan.catalog and plan.size():
        print(f"Size: {size[0]:.0f} x {size[1]:.0f} mm (track including roadbed)")
    if plan.content.nodes:
        print("\nStructure (positions in mm, headings point out of the track end)")
        for node in plan.content.nodes:
            _print_node(node, 1)
    if parts := plan.parts_list():
        print("\nParts list" + (f" (inventory: {plan.inventory.title})" if plan.parts_check else ""))
        for part in parts:
            stock = "" if part["available"] is None else f"  [{part['available']} available]"
            print(f"  {part['count']:>3} x {part['article']:<6} {part['name']}{stock}")
    print("\nMessages")
    for m in plan.messages:
        source = f"{m.source.file}:{m.source.line}: " if m.source else ""
        point = f" [at {m.point[0]:.0f}, {m.point[1]:.0f}]" if m.point else ""
        print(f"  {source}{m.severity}: {m.text}{point}")
    if not plan.messages:
        print("  none")
    if plan.inventory or max_size:
        limits = [f"inventory {plan.inventory.title}"] if plan.inventory else []
        limits += [f"{max_size[0]:g} x {max_size[1]:g} mm"] if max_size else []
        substituted = plan.parts_check and plan.parts_check.substitutions
        answer = "no" if not plan.valid else "yes, with substitutions" if substituted else "yes"
        print(f"\nBuildable with {' and '.join(limits)}: {answer}")


def _print_node(node: Node, depth: int) -> None:
    text = f"{'  ' * depth}{node.name}"
    text += f" = {node.module}" if node.module else f"  {node.length:.0f} mm"
    for name, pose in (("start", node.start), ("end", node.end)):
        if pose:
            text += f"  {name} ({pose.x:.1f}, {pose.y:.1f}) {pose.heading % 360:.1f}°"
    print(text)
    for child in node.children:
        _print_node(child, depth + 1)


def print_topology(plan: Plan) -> None:
    result = topology(plan)
    pieces = plan.content.pieces
    sidings = result.sidings(plan)
    length = sum(p.piece.routes[0].length for p in pieces)
    _print_extent(plan)
    clip_ons = sum(p.piece.clip_on for p in pieces)
    print(f"Track: {len(pieces) - clip_ons} pieces, {length / 1000:.2f} m along the first route of each piece")
    if clip_ons:
        print(f"Clip-on buffer stops: {clip_ons}")
    print(f"Separate networks: {result.networks}")
    print(f"Direction change without backing up: {'possible' if result.reversing else 'not possible'}")

    print(f"\nSidings: {len(sidings)}")
    for s in sorted(sidings, key=lambda s: -s.length):
        print(f"  {s.length:>5.0f} mm  {_end(plan, s.start)} -> {_far_end(plan, s)}{_via(plan, s)}")
    print(f"\nOpen track ends: {len(plan.open_ends)}")
    for x, y in plan.open_ends:
        print(f"  at {x:.0f}, {y:.0f}")
    others = [s for s in result.sections if s not in sidings]
    print(f"\nConnections: {len(others)}")
    for s in others:
        ends = "closed ring" if s.ring else f"{_far_end(plan, s, start=True)} -> {_far_end(plan, s)}"
        print(f"  {s.length:>5.0f} mm  {ends}{_via(plan, s)}")


def _print_extent(plan: Plan) -> None:
    if (extent := plan.extent()) is None:
        return
    left, bottom, right, top = extent
    print(f"Size: {right - left:.0f} x {top - bottom:.0f} mm (track including roadbed)")
    if board := plan.document.settings.board:
        margins = {"left": left, "right": board[0] - right, "bottom": bottom, "top": board[1] - top}
        text = ", ".join(f"{side} {margin:.0f}" for side, margin in margins.items())
        print(f"Board: {board[0]:g} x {board[1]:g} mm, margins in mm: {text}")


def _end(plan: Plan, end: End) -> str:
    return f"{plan.content.pieces[end[0]].id}.{end[1]}"


def _far_end(plan: Plan, section: Section, start: bool = False) -> str:
    end = section.start if start else section.end
    if end is None:
        return "open end"
    return "buffer stop" if is_stop(plan, end[0]) else _end(plan, end)


def _via(plan: Plan, section: Section) -> str:
    """Tracks the section runs through."""
    tracks = dict.fromkeys(plan.content.pieces[i].id.rpartition("/")[0] for i in section.pieces)
    return f"  via {', '.join(tracks)}" if tracks else ""


def print_clearance(plan: Plan, below: float | None) -> None:
    _print_extent(plan)
    minimum = plan.catalog.min_spacing
    if below is None and minimum is None:
        print("The track system has no min_spacing. Set a limit with --below")
        return
    limit = below or minimum + CLOSE
    pieces = plan.content.pieces
    connected = {(min(a[0], b[0]), max(a[0], b[0])) for a, b in plan.connections}
    spots = find_tight_spots(pieces, connected, limit + ROUNDING)
    required = "" if minimum is None else f" (minimum {minimum:g} mm)"
    print(f"\nTrack centres closer than {limit:g} mm{required}: {len(spots)}")
    for s in sorted(spots, key=lambda s: (s.distance, s.first, s.second)):
        place = f"at {s.point[0]:.0f}, {s.point[1]:.0f}"
        print(f"  {s.distance:>5.1f} mm  {pieces[s.first].title} and {pieces[s.second].title}  {place}")


def print_spare(plan: Plan) -> None:
    needed, spare = plan.part_counts(), spare_parts(plan)
    print(f"Inventory: {plan.inventory.title}, {sum(plan.inventory.stock.values())} pieces, {needed.total()} used")
    print("  used  stock  spare")
    for article, left in sorted(spare.items()):
        name = plan.catalog.articles.get(article, {}).get("name", "not part of the track system")
        lacking = "  lacking" if left < 0 else ""
        print(f"  {needed[article]:>4}  {plan.inventory.stock[article]:>5}  {left:>5}  {article:<6} {name}{lacking}")


def print_feeder(plan: Plan) -> None:
    article = feeder_article(plan)
    if article is None:
        print("The track system has no feeder track")
        return
    positions = feeder_positions(plan)
    pieces = plan.content.pieces
    used = [p.piece.article == article for p in pieces]
    print(f"Feeder track {article}: {', '.join(p.id for p, u in zip(pieces, used) if u) or 'none in the plan'}")
    networks = topology(plan).networks
    if networks > 1:
        print(f"Separate networks: {networks}, each one needs its own feeder")
    if not positions:
        print(f"No straight can be swapped with {article}")
        return
    print("Each position is rated as the only feeder. Weakest and average: resistance to the weakest")
    print("spot and to all track, compared with the lowest value of any position")
    print(f"\n  weakest  average  turnouts  behind {FAR}+  position")
    for number in dict.fromkeys(p.network for p in positions):
        for position in _shown([p for p in positions if p.network == number], pieces):
            placed = pieces[position.index]
            mark = "  <- feeder" if position.used else ""
            print(
                f"  {position.weakest:>+7.0%}  {position.average:>+7.0%}  {position.turnouts:>8}"
                f"  {position.far_length / 1000:>7.1f} m  {placed.id}  {placed.source.file}:{placed.source.line}{mark}"
            )


def _shown(positions: list[Position], pieces: list) -> list[Position]:
    """The best position of the best tracks, and every feeder of the plan."""
    best: dict[str, Position] = {}
    for p in positions:
        best.setdefault(pieces[p.index].id.rpartition("/")[0], p)
    listed = list(best.values())[:LISTED_TRACKS]
    return [p for p in positions if p.used or p in listed]


def print_room(plan: Plan) -> None:
    sidings = topology(plan).sidings(plan)
    print("Free length behind each siding in mm, and what ends it")
    if not sidings:
        print("  no sidings")
    for s in sidings:
        track = plan.content.pieces[(s.pieces or [s.start[0]])[-1]].id.rpartition("/")[0]
        print(f"\n{track}: {s.length:.0f} mm from {_end(plan, s.start)}, ends at {_far_end(plan, s)}")
        for run in room(plan, s):
            print(f"  {_shape(run):<18} {run.length:>5.0f}  {_blocker(plan, run)}")


def _shape(run: Run) -> str:
    return "straight" if run.radius is None else f"R {run.radius:g} {run.side}"


def _blocker(plan: Plan, run: Run) -> str:
    if run.blocker is None:
        return "nothing in the way"
    return "board edge" if run.blocker == "board" else plan.content.pieces[run.blocker].title


def print_drive(plan: Plan, track: str | None, backwards: bool) -> None:
    """Raises ValueError if the track is unknown."""
    pieces = plan.content.pieces
    tracks = [p.id.rpartition("/")[0] for p in pieces]
    if track is not None and track not in tracks:
        raise ValueError(f"Track {track} is unknown (available: {', '.join(dict.fromkeys(tracks))})")
    indexes = [i for i, name in enumerate(tracks) if track in (None, name)]
    start = indexes[-1 if backwards and track else 0]
    trip = drive(plan, start, backwards)

    print("Turnouts stay set as written in the plan")
    print(f"Start: {tracks[start]}, {'against' if backwards else 'in'} the direction it is written")
    if trip.closed:
        end = "returns to the start and repeats"
    elif trip.stopped_by is None:
        end = "stops at an open track end"
    elif is_stop(plan, trip.stopped_by[0]):
        end = "stops at a buffer stop"
    else:
        end = f"stops at {_end(plan, trip.stopped_by)}, the turnout is set for another track"
    side = "" if abs(trip.turned) < 1 else " to the left" if trip.turned > 0 else " to the right"
    print(f"Trip: {trip.length / 1000:.2f} m, {abs(trip.turned) / 360:.2f} full turns{side}, {end}")

    print("\nTracks in order")
    legs: list[list] = []
    for index, port, far in trip.steps:
        if not legs or legs[-1][0] != tracks[index]:
            legs.append([tracks[index], 0.0])
        legs[-1][1] += pieces[index].piece.route(port, far).length
    for name, length in legs:
        print(f"  {length:>5.0f} mm  {name}")
    visited = Counter(index for index, _, _ in trip.steps)
    if twice := [pieces[i].id for i, n in visited.items() if n > 1]:
        print(f"\nPassed twice: {', '.join(twice)}")
    reached = {*visited, *(trip.stopped_by or ())[:1]}
    missed = [i for i in range(len(pieces)) if i not in reached]
    print(f"\nNot reached: {', '.join(dict.fromkeys(tracks[i] for i in missed)) or 'none'}")


def print_gap(plan: Plan, first: str, second: str) -> None:
    """Raises ValueError if a track end is unknown."""
    a, b = find_end(plan, first), find_end(plan, second)
    for name, pose in ((first, a), (second, b)):
        print(f"{name}: {pose.x:.1f}, {pose.y:.1f}, heading {pose.heading % 360:.1f}°")
    tolerance = plan.document.settings.tolerance
    print(f"From {first} to {second}: {describe_gap(a, b, plan.catalog, tolerance)[0].partition('. Fits')[0]}")
    offset = a.inverse().compose(b.reversed())
    if fits(a, b, tolerance):
        print("The ends are connected")
    elif offset.x > 0 and fits(a.compose(type(a)(offset.x, 0, 0)), b, tolerance):
        stock = spare_parts(plan) if plan.inventory else None
        print_straights(offset.x, plan.catalog, stock, tolerance)
    else:
        print("Straights alone do not close the gap")


def print_straights(length: float, catalog: Catalog, stock: Counter | None, tolerance: float) -> None:
    source = catalog.name if stock is None else "spare stock"
    print(f"Straights for {length:.1f} mm from {source}, tolerance {tolerance:g} mm")
    options = matching_straights(length, catalog, stock, tolerance)
    for parts, deviation in options:
        text = ", ".join(article if n == 1 else f"{n}x {article}" for article, n in parts.items())
        print(f"  {deviation:+.1f} mm  {text}")
    if not options:
        print("  none")
