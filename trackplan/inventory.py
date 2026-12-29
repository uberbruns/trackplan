"""Inventory files and the check whether a layout can be built from them.

The .inventory format is described in FORMAT.md.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations_with_replacement
from pathlib import Path

from .catalog import Catalog
from .parser import NAME, R_DESCRIPTION, R_IMPORT, R_SYSTEM, TEXT, Message, Source, split_comment

SUBSTITUTE_TOLERANCE = 0.15  # mm or degrees per replaced piece
SUBSTITUTE_MAX_PIECES = 4
SEARCH_BUDGET = 20_000
SEARCH_MAX_UNITS = 200

R_INVENTORY = re.compile(rf"inventory\s+{TEXT}\s*\{{")
R_GROUP = re.compile(rf"group\s+({NAME})\s*\{{")
R_STOCK = re.compile(r"(?:(\d+)\s*x\s+)?(\d[\w-]*)")


@dataclass
class Inventory:
    title: str
    description: str = ""
    system: str | None = None
    system_source: Source | None = None
    stock: Counter = field(default_factory=Counter)
    sources: dict[str, Source] = field(default_factory=dict)
    files: set[Path] = field(default_factory=set)
    messages: list[Message] = field(default_factory=list)


@dataclass
class PartsCheck:
    """Comparison of a parts list with an inventory."""

    missing: Counter
    substitutions: Counter  # (article, tuple of replacement articles) -> count


def load_inventory(path: Path) -> Inventory:
    path = path.resolve()
    inventory = Inventory(path.stem)
    _read(path, path.parent, inventory, None)
    return inventory


def find_inventory(folder: Path, system: str) -> Path | None:
    """First inventory in a folder that belongs to a track system."""
    for path in sorted(folder.glob("*.inventory")):
        found = load_inventory(path).system
        if found and Path(found).stem == Path(system).stem:
            return path
    return None


def _read(path: Path, root: Path, inventory: Inventory, import_source: Source | None) -> None:
    try:
        label = path.relative_to(root).as_posix()
    except ValueError:
        label = path.as_posix()
    inventory.files.add(path)

    def error(text: str, line: int, source: Source | None = None) -> None:
        inventory.messages.append(Message("error", text, source or Source(label, line)))

    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        error(f"Inventory file {label} cannot be read", 1, import_source)
        return

    block: tuple[str, int] | None = None
    for line, raw in enumerate(content.splitlines(), 1):
        code, _ = split_comment(raw)
        if not code:
            continue
        if code == "}":
            if block is None:
                error("} without a matching block", line)
            block = None
        elif block and block[0] == "inventory":
            if m := R_DESCRIPTION.fullmatch(code):
                inventory.description = m[1]
            elif m := R_SYSTEM.fullmatch(code):
                inventory.system, inventory.system_source = m[1], Source(label, line)
            else:
                error(f"Unknown statement in inventory: {code}", line)
        elif code.endswith("{"):
            if block:
                error("Blocks cannot be nested in an inventory", line)
            elif m := R_INVENTORY.fullmatch(code):
                block = ("inventory", line)
                if import_source is None:
                    inventory.title = m[1]
                    continue
                error('"inventory" is only allowed in the main inventory file', line)
            elif R_GROUP.fullmatch(code):
                block = ("group", line)
            else:
                error(f"Unknown block: {code}", line)
                block = ("group", line)
        elif block is None and (m := R_IMPORT.fullmatch(code)):
            target = (path.parent / m[1]).resolve()
            if target not in inventory.files:
                _read(target, root, inventory, Source(label, line))
        else:
            for part in filter(None, (p.strip() for p in code.split(","))):
                if m := R_STOCK.fullmatch(part):
                    inventory.stock[m[2]] += int(m[1] or 1)
                    inventory.sources.setdefault(m[2], Source(label, line))
                else:
                    error(f'Invalid inventory entry: "{part}". Examples: 24188 | 12x 24230', line)
    if block:
        error(f'Block "{block[0]}" is not closed with }}', block[1])


def check_parts(needed: Counter, inventory: Inventory, catalog: Catalog) -> PartsCheck:
    """Compare counts and replace missing pieces with equivalent spare ones."""
    missing = needed - inventory.stock
    spare = inventory.stock - needed
    units = sorted(missing.elements(), key=lambda a: (-_measure(a, catalog)[1], a))
    options = {a: _substitutes(a, spare, catalog) for a in missing}

    chosen = _search(units, options, spare)
    if chosen is None:
        # No complete solution: replace as many pieces as possible in order.
        chosen, rest = [], Counter(spare)
        for unit in units:
            option = next((o for o in options[unit] if not Counter(o) - rest), None)
            chosen.append(option)
            if option:
                rest -= Counter(option)

    result = PartsCheck(Counter(), Counter())
    for unit, option in zip(units, chosen):
        if option:
            result.substitutions[unit, option] += 1
        else:
            result.missing[unit] += 1
    return result


def _measure(article: str, catalog: Catalog) -> tuple[tuple | None, float]:
    """Geometry class and size of a piece; class None means not replaceable."""
    data = catalog.articles.get(article, {})
    if "function" in data:
        return None, 0.0
    if data.get("kind") == "straight":
        return ("straight",), data["length"]
    if data.get("kind") == "curve":
        return ("curve", data["radius"]), data["angle"]
    return None, 0.0


def _substitutes(article: str, spare: Counter, catalog: Catalog) -> list[tuple[str, ...]]:
    """Combinations of spare articles with the same geometry, fewest pieces first."""
    group, size = _measure(article, catalog)
    if group is None:
        return []
    sizes = {a: _measure(a, catalog)[1] for a in sorted(spare) if _measure(a, catalog)[0] == group}
    return [
        c
        for count in range(1, SUBSTITUTE_MAX_PIECES + 1)
        for c in combinations_with_replacement(sizes, count)
        if abs(sum(sizes[a] for a in c) - size) <= SUBSTITUTE_TOLERANCE and not Counter(c) - spare
    ]


def _search(units: list[str], options: dict, spare: Counter) -> list[tuple[str, ...]] | None:
    """Backtracking search for a substitute for every missing piece."""
    if len(units) > SEARCH_MAX_UNITS or not all(options[u] for u in units):
        return None
    failed: set = set()
    budget = SEARCH_BUDGET

    def solve(i: int, rest: Counter) -> list | None:
        nonlocal budget
        if i == len(units):
            return []
        key = (i, frozenset(rest.items()))
        if key in failed or budget <= 0:
            return None
        budget -= 1
        for option in options[units[i]]:
            used = Counter(option)
            if not used - rest and (tail := solve(i + 1, rest - used)) is not None:
                return [option, *tail]
        failed.add(key)
        return None

    return solve(0, spare)
