# Trackplan

Describe model railway track plans as text and view them live in the browser. The web view only draws, editing happens in the `.track` files.

> [!NOTE]
> This tool was built with AI assistance for personal use. It does what it needs to do, but is not meant to be production-grade quality (whatever this may mean).

## Setup

[mise](https://mise.jdx.dev) provides Python and the tasks:

```bash
mise install
```

No further packages are needed. `mise tasks` lists all tasks, `mise run <task> --help` their arguments. Paths are relative to the folder of this file. Without a path, `view` shows all layouts in `projects/` and `check` uses Schienenbus.

Without mise, Python 3.11 or newer is sufficient: `python3 -m trackplan --help`.

## View

```bash
mise run view projects/schienenbus/layout.track
```

The command opens <http://127.0.0.1:8765/>. Every saved change to the plan, its modules, the inventory or the track system appears immediately. On syntax errors the last valid drawing is kept. A module file can also be opened on its own.

With a folder, a menu offers all layouts in it and its subfolders:

```bash
mise run view projects
```

The menu lists `.track` files with a `layout` block and updates when files are added or removed. Module files are not listed. `--inventory` and `--max-size` apply to every layout in the folder; with an inventory folder, each layout gets the inventory of its track system.

The "View" menu holds all options of the drawing. The browser remembers them, and they apply to every layout.

"Color" colors the track by track type, radius or module. Pieces with a `function` in the catalog, such as feeder or uncoupler tracks, have their own color in the track type view. "Legend" shows or hides the explanation of the colors; it is disabled for "Ballast", which has none.

"Articles" shows the article number of every track piece. Article numbers and names are placed beside the tracks without overlapping, and a line connects each one to its piece. Text and line have the color of the track; the text is darker, or lighter in dark mode, where the color would be hard to read. In "Ballast" the text has no track color.

"Dimensions" shows the width and height at the edges of the board, "Directions" the cardinal directions N, E, S and W around it; north is at the top of the layout. Both are disabled if the layout has no `board` entry. A label at the bottom right always shows the board size, or that it is not set.

"Turn 180°" shows the board from the opposite side. Article numbers, names and notes stay upright, and the cardinal directions turn with the board. Only the drawing turns: the plan, its coordinates and compass directions in names and comments stay the same.

The sidebar also lists the needed parts and the remaining stock, the pieces of the inventory that the layout does not use. By default, `view` takes the inventory from `inventories/` that matches the track system of the layout. `--inventory` selects another file or folder.

The sidebar can be hidden. Its structure list nests modules, tracks and track pieces, including those from imported files. Modules and tracks can be folded; tracks are folded at first. Every entry can be hidden in the drawing. This only affects the view, not the plan or the checks.

"Save" downloads the layout as a JPEG for a sheet of 30 x 20 cm at 300 dpi (3543 x 2362 pixels). The image uses the current color, legend, article, name, joint, dimension, direction and turn settings and leaves out hidden entries. It always shows the whole layout in light colors, regardless of zoom, selection and dark mode. Title and board size are above the board, the legend is below it. "Save" is disabled while the plan has a syntax error or no track pieces.

Options: `--inventory`, `--max-size`, `--port`, `--no-browser`.

## Check

```bash
mise run check projects/schienenbus/layout.track
```

Prints the structure with coordinates, the size, the parts list and messages with file and line. The exit code is 1 if the plan contains errors.

With an inventory and a maximum size, the check also tells whether the layout can be built:

```bash
mise run check projects/schienenbus/layout.track --inventory projects/schienenbus/attic.inventory --max-size 2500x1050
```

Both options can be used separately. List all articles of the track system with their ports:

```bash
mise run parts
```

## Questions about a layout

These commands answer from the computed plan. The same files always give the same answer.

| Command | Answer |
|---|---|
| `mise run topology <path>` | size, board margins, sidings with length, open ends, what is connected to what, whether a train can change direction without backing up |
| `mise run clearance <path>` | closest tracks and board margins; `--below <mm>` sets the limit |
| `mise run room <path>` | free length behind each siding, straight and for every radius, and what is in the way |
| `mise run spare <path>` | used, available and spare parts; `--inventory` selects the stock |
| `mise run drive <file> [track]` | way of a train while no turnout is thrown: tracks in order, length, full turns, where it ends; turnouts are set as the plan writes their routes, `--backwards` reverses the train |
| `mise run gap <file> <from> <to>` | offset between two track ends and straights that close it |
| `mise run fill <length>` | straights that add up to a length; `--layout` and `--inventory` limit them to spare parts |

`<path>` is a layout or a folder with layouts. Sidings are measured from the turnout to the buffer stop, without either. Track ends are written as `<module, track or track piece>.<port>`, for example `Bahnhof.east`, `Gleis2.end` or `Bahnhof/W1.entry`.

The commands do not search for layouts: `fill` and `gap` handle one length at a time, and `room` tests one straight or curve at a time.

## Format

```
## Track 2: passing track with platform.
track Track2 {
  from T1.diverging
  24224 right                # Reverse curve
  T3: 24611                  ## Access to the loading track
  3x 24188
  24224 right
  to T2.diverging
}
```

`inventories/` contains the real stock. [FORMAT.md](FORMAT.md) describes layouts, inventories and track systems. [Schienenbus](projects/schienenbus/layout.track) is a layout with modules and an inventory. [Schmugglerhafen](projects/schmugglerhafen/layout.track), [Strandbad](projects/strandbad/layout.track), [Schokoladenfabrik](projects/schokoladenfabrik/layout.track), [Stahlwerk](projects/stahlwerk/layout.track), [Doppelagent](projects/doppelagent/layout.track), [Sputnik](projects/sputnik/layout.track), [Rollschuhdisco](projects/rollschuhdisco/layout.track), [Kassette](projects/kassette/layout.track) and [Tonband](projects/tonband/layout.track) are K Track layouts for a 2600 x 1400 mm board. Each has three sidings with buffer stops and can be built on its own from the stock in [k-track.inventory](inventories/k-track.inventory). In Sputnik, a train passes all circles without a turnout being thrown. [AGENTS.md](AGENTS.md) contains the instructions for AI assistants.

## Structure

| File | Purpose |
|---|---|
| `mise/config.toml` | Python version |
| `mise/tasks/` | one script per task, with description and arguments at the top |
| `trackplan/parser.py` | reads `.track` files |
| `trackplan/catalog.py` | track piece geometry from `catalogs/*.toml` |
| `trackplan/layout.py` | computes positions, checks the plan |
| `trackplan/clearance.py` | finds tracks that are too close together |
| `trackplan/analysis.py` | topology, driving, free space, gaps, matching straights |
| `trackplan/report.py` | text output of the commands |
| `trackplan/inventory.py` | reads `.inventory` files, compares parts |
| `trackplan/server.py` | web server, file watching, server-sent events |
| `trackplan/web/` | view (SVG, no build step) |

`/api/plan` returns the computed plan as JSON, `/api/layouts` the available layouts. In a folder, `?layout=<file>` selects the plan.

## Tests

```bash
mise run test
```

## Track data

Märklin C Track (`maerklin-c`) and part of K Track (`maerklin-k`) are included, both H0. Lengths, radii and angles come from Märklin's product pages and the C Track manual. The straight offset in the outer branch of curved turnouts (C Track 77.5 and 64.3 mm, K Track 64.6 mm) is derived from the stated parallel spacing. For 24671/24672 it matches the dimensions in the manual, for 24771/24772 and K Track it has not been checked against a drawing.
