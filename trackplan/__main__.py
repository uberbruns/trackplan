"""Command line: view and check plans, answer questions about them."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from .analysis import spare_parts
from .catalog import CatalogError, load_catalog
from .inventory import load_inventory
from .layout import Plan, compute
from .report import (
    print_check,
    print_clearance,
    print_drive,
    print_feeder,
    print_gap,
    print_room,
    print_spare,
    print_straights,
    print_topology,
)
from .server import create_server
from .site import Site, find_layouts


def main() -> int:
    parser = argparse.ArgumentParser(prog="trackplan", description="View and check track plans written as .track files")
    commands = parser.add_subparsers(dest="command", required=True)

    view = commands.add_parser("view", help="start the live view in the browser")
    view.add_argument("file", type=Path, metavar="path", help=".track file, or folder to choose from its layouts")
    view.add_argument("--port", type=int, default=8765)
    view.add_argument("--host", default="127.0.0.1")
    view.add_argument("--no-browser", action="store_true", help="do not open the browser")
    view.add_argument("--output", type=Path, help="folder for the generated pages, default: mise/tmp/webserver/<port>")

    build = commands.add_parser("build", help="write the view as static HTML pages")
    build.add_argument("file", type=Path, metavar="path", help=".track file, or folder for all its layouts")
    build.add_argument("--output", type=Path, required=True, help="folder for the generated pages")
    build.add_argument("--live", action="store_true", help="insert the code for live updates from the local preview")

    check = commands.add_parser("check", help="check a plan and print it as text (exit code 1 on errors)")
    check.add_argument("file", type=Path)

    questions = {
        "topology": "show size, sidings, open ends and what is connected to what",
        "clearance": "show the closest tracks and the distance to the board edges",
        "room": "show how far each siding could be extended, and what is in the way",
        "feeder": "compare positions for the feeder track by the electrical resistance to all other track",
        "spare": "show which parts of an inventory a layout leaves over",
    }
    analyses = {name: commands.add_parser(name, help=text) for name, text in questions.items()}
    for command in analyses.values():
        command.add_argument("file", type=Path, metavar="path", help=".track file, or folder for all its layouts")
    analyses["clearance"].add_argument("--below", type=_length, metavar="MM", help="list spacings up to this value")
    analyses["spare"].add_argument("--inventory", type=Path, required=True)

    drive = commands.add_parser("drive", help="follow a train without throwing a turnout on the way")
    drive.add_argument("file", type=Path)
    drive.add_argument("track", nargs="?", help="track to start on, default: the first one in the plan")
    drive.add_argument("--backwards", action="store_true", help="start against the direction the track is written")

    gap = commands.add_parser("gap", help="show the offset between two track ends and matching straights")
    gap.add_argument("file", type=Path)
    gap.add_argument("first", metavar="from", help="track end, e.g. Station.east or Track2.end")
    gap.add_argument("second", metavar="to")
    gap.add_argument("--inventory", type=Path, help="use only straights the layout leaves over")

    fill = commands.add_parser("fill", help="find straights that add up to a length")
    fill.add_argument("length", type=_length, help="in mm")
    fill.add_argument("--system", default="maerklin-c", help="track system, unless a layout is given")
    fill.add_argument("--layout", type=Path, help="use the track system of this .track file")
    fill.add_argument("--inventory", type=Path, help="use only this stock, minus the parts in --layout")
    fill.add_argument("--tolerance", type=_length, default=2.0, metavar="MM")

    parts = commands.add_parser("parts", help="list the articles of a track system")
    parts.add_argument("system", nargs="?", default="maerklin-c")

    for command in (view, build, check):
        folder = ", or against the matching one in a folder" if command is not check else ""
        command.add_argument("--inventory", type=Path, help=f"check the parts against an .inventory file{folder}")
        command.add_argument("--max-size", type=_size, metavar="WxH", help="check the size in mm, e.g. 2400x1200")

    args = parser.parse_args()
    if args.command == "parts":
        return _parts(args.system)
    pages = args.command in ("view", "build")
    folders = {"file": pages or args.command in analyses, "inventory": pages}
    for name in ("file", "layout", "inventory"):
        path = getattr(args, name, None)
        if path and not path.is_file() and not (folders.get(name) and path.is_dir()):
            print(f"File not found: {path}", file=sys.stderr)
            return 2
    if args.command in analyses:
        return _analyse(args)
    if args.command == "drive":
        return _drive(args)
    if args.command == "gap":
        return _gap(args)
    if args.command == "fill":
        return _fill(args)
    if args.command == "check":
        plan = compute(args.file, args.inventory, args.max_size)
        print_check(plan, args.max_size)
        return 0 if plan.valid else 1
    if args.command == "build":
        return _build(args)
    return _view(args)


def _size(text: str) -> tuple[float, float]:
    try:
        width, height = (float(v) for v in text.lower().split("x"))
        if width > 0 and height > 0:
            return width, height
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected width x height in mm, e.g. 2400x1200")


def _length(text: str) -> float:
    try:
        if (value := float(text)) > 0:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a length in mm, e.g. 213.9")


def _analyse(args: argparse.Namespace) -> int:
    """Answer a question for one layout or for every layout in a folder."""
    files = [args.file / name for name in find_layouts(args.file)] if args.file.is_dir() else [args.file]
    if not files:
        print(f"No .track file with a layout block found in {args.file}", file=sys.stderr)
        return 2
    valid = True
    for n, file in enumerate(files):
        plan = compute(file, getattr(args, "inventory", None))
        print(f"{chr(10) if n else ''}== {plan.document.settings.title} ({file})")
        if not _usable(plan, needs_stock=args.command == "spare"):
            valid = False
            continue
        if args.command == "topology":
            print_topology(plan)
        elif args.command == "clearance":
            print_clearance(plan, args.below)
        elif args.command == "room":
            print_room(plan)
        elif args.command == "feeder":
            print_feeder(plan)
        else:
            print_spare(plan)
    return 0 if valid else 1


def _drive(args: argparse.Namespace) -> int:
    plan = compute(args.file)
    if not _usable(plan, needs_stock=False) or not plan.content.pieces:
        return 1
    try:
        print_drive(plan, args.track, args.backwards)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


def _gap(args: argparse.Namespace) -> int:
    plan = compute(args.file, args.inventory)
    # The gap may be the reason for an error, so errors in the plan are accepted.
    if plan.catalog is None or plan.syntax_error or (args.inventory and plan.parts_check is None):
        return 0 if _usable(plan, needs_stock=bool(args.inventory)) else 1
    try:
        print_gap(plan, args.first, args.second)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


def _fill(args: argparse.Namespace) -> int:
    stock = None
    if args.layout:
        plan = compute(args.layout, args.inventory)
        if plan.catalog is None or (args.inventory and plan.parts_check is None):
            return 0 if _usable(plan, needs_stock=bool(args.inventory)) else 1
        catalog, stock = plan.catalog, spare_parts(plan) if args.inventory else None
    else:
        system, base = args.system, Path.cwd()
        if args.inventory:
            inventory = load_inventory(args.inventory)
            if inventory.messages:
                print(f"{args.inventory} contains errors, see: trackplan check", file=sys.stderr)
                return 1
            stock = inventory.stock
            system, base = inventory.system or system, args.inventory.parent
        try:
            catalog = load_catalog(system, base)
        except CatalogError as error:
            print(error, file=sys.stderr)
            return 2
    print_straights(args.length, catalog, stock, args.tolerance)
    return 0


def _usable(plan: Plan, needs_stock: bool) -> bool:
    """Report errors that would make the answers wrong. Missing parts do not matter."""
    errors = [m for m in plan.messages if m.severity == "error" and (m.source or not plan.parts_check)]
    if not errors and not (needs_stock and plan.parts_check is None):
        return True
    print(f"No answer, the plan has errors. First error: {errors[0].text}" if errors else "No usable inventory")
    return False


def _build(args: argparse.Namespace) -> int:
    try:
        site = Site(args.file, args.inventory, args.max_size, args.live)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    broken = False
    for name, state in site.states.items():
        errors = [m["text"] for m in state.data["messages"] if m["severity"] == "error"]
        broken |= state.broken
        print(f"{name}: {f'{len(errors)} errors, first: {errors[0]}' if errors else 'no errors'}")
    if broken:
        print("Nothing written, not every layout can be drawn", file=sys.stderr)
        return 1
    site.write(args.output)
    print(f"{len(site.layouts)} layouts -> {args.output}")
    return 0


def _view(args: argparse.Namespace) -> int:
    output = args.output or Path("mise/tmp/webserver", str(args.port))
    try:
        server = create_server(args.file, args.host, args.port, output, args.inventory, args.max_size)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    except OSError as error:
        print(f"Port {args.port} is not available: {error.strerror}. Use another one: --port 8766", file=sys.stderr)
        return 2
    url = f"http://{args.host}:{args.port}/"
    print(f"{args.file} -> {url} (stop with Ctrl+C)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _parts(system: str) -> int:
    try:
        catalog = load_catalog(system, Path.cwd())
    except CatalogError as error:
        print(error, file=sys.stderr)
        return 2
    print(catalog.name)
    for article, data in catalog.articles.items():
        piece = catalog.piece(article, "left" if data["kind"] == "curve" else None)
        print(f"  {article:<6} {piece.name:<34} Ports: {', '.join(piece.ports)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
