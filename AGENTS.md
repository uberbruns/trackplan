# Working on track plans

Layouts and modules are `.track` files, inventories are `.inventory` files. Read [FORMAT.md](FORMAT.md) before the first change.

## Create a layout

1. Read the inventory in `inventories/`. It lists the pieces the user owns and names the track system.
2. Ask for the board size if neither the request nor an existing layout states it.
3. Create `projects/<name>/layout.track` with a `layout` block that contains `system` and `board`. Put modules into `projects/<name>/modules/`.
4. Build the plan in small steps and run the check after each step.
5. If the inventory contains a feeder track, place it with `mise run feeder`.
6. Tell the user to review the layout with `mise run view`.

## Change a layout

1. Read the main file and the modules you want to change. `##` comments describe the purpose of a section.
2. Change the plan. Use only articles from `mise run parts <system>`.
3. Run the check and fix all errors.

## Check

```bash
mise run check projects/kassette/layout.track --inventory inventories/k-track.inventory --max-size 2600x1400
```

The check prints the structure with coordinates, the size, the parts list, and messages with file and line. The exit code is 0 if the plan has no errors and 1 otherwise.

`--inventory` checks the parts and `--max-size` checks the size. Use both if an inventory and a board size apply. Without a file, `check` uses Schienenbus.

## Answer questions about a layout

Use these commands instead of writing scripts or estimating. They compute the answer from the plan, and the same files always give the same answer.

| Command | Answer |
|---|---|
| `mise run parts <system>` | articles of a track system with their ports; the systems are `maerklin-c` and `maerklin-k` |
| `mise run topology <path>` | size, board margins, sidings with length, open ends, connections, whether a train can change direction without backing up |
| `mise run clearance <path>` | closest tracks and board margins; `--below <mm>` sets the limit |
| `mise run room <path>` | free length behind each siding, straight and for every radius, and what is in the way |
| `mise run feeder <path>` | positions for the feeder track, rated by the electrical resistance to all other track |
| `mise run spare <path> --inventory <file>` | used, available and spare parts |
| `mise run drive <file> [track]` | way of a train while no turnout is thrown: tracks in order, length, full turns, where it ends; `--backwards` reverses the train |
| `mise run gap <file> <from> <to>` | offset between two track ends and straights that close it |
| `mise run fill <length> --layout <file> --inventory <file>` | straights that add up to a length, taken from the spare parts |

- `<path>` is a layout or a folder with layouts.
- A track end is written as `<module, track or track piece>.<port>`, for example `Bahnhof.east`, `Gleis2.end` or `Bahnhof/W1.entry`.
- `drive` sets the turnouts as the plan writes their routes.
- `feeder` lists the best position of up to five tracks per network, and the feeder track of the plan. Swap the feeder track with the straight at the chosen position; both have the same length. The losses are assumptions, so use the values to compare positions only. Turnouts are assumed to conduct to all branches in every setting.
- Siding lengths are measured from the turnout to the buffer stop, without either.
- The commands do not search for layouts. `fill` and `gap` handle one length at a time. `room` tests one straight or curve at a time.
- `mise run <task> --help` lists all arguments. Paths are relative to the folder of this file.
- Without mise, run `python3 -m trackplan --help` with Python 3.11 or newer.

## Rules

- Do not compute coordinates by hand. Connect parts with `from`, `at` and `to`.
- End every track that meets existing track with `to`. Otherwise a gap may only show up as an info message.
- A gap message states the offset in the direction of travel at the end of the track. Where possible it names matching straights and the position to insert them.
- Do not change an inventory to make a layout buildable. It describes the parts that exist.
- Put recurring or self-contained sections into a module in a separate file.
- Document modules, tracks and turnouts with `##`: purpose and operation, not the article number.

## View

The view consists of static HTML pages. Each page contains the computed plan of one layout and needs no server. `index.html` shows the first layout.

`mise run view [path]` writes the pages to `mise/tmp/webserver/<port>/`, serves them at <http://127.0.0.1:8765/> and shows every saved change in the browser. The path is a layout, a module file or a folder, by default `projects/`.

- A folder offers all `.track` files with a `layout` block in a menu, including those in subfolders.
- Each layout gets the inventory in `inventories/` that matches its track system. `--inventory` selects another file or folder.
- If several inventories match, the first one in alphabetical order is used.
- `--max-size`, `--port`, `--output` and `--no-browser` are further options.
- On syntax errors, the view keeps the last valid drawing.

The page name follows from the file: `projects/kassette/layout.track` becomes `kassette.html`, and `a/b.track` becomes `a-b.html`. The element `#data` of a page contains the plan as JSON.

`python -m trackplan build <path> --output <folder>` writes the pages without starting a server. `--live` adds `live.js`, which loads changes from the local preview. Without this flag, the pages contain no code for live updates.

## Publish

`mise run deploy` writes the pages of all layouts to `docs/`, without the code for live updates. GitHub Pages publishes this folder from the branch `main`. The task does not commit or push.

- Do not edit the pages in `docs/`. Change the layouts or `trackplan/web/` and run the task again.
- If a layout cannot be drawn, the task stops and leaves `docs/` unchanged. Other errors are printed and shown on the page.

## Change the Python code

Run `mise run test` after every change. The tests use the supplied layouts and inventory, and they fail if these files are missing.

| File | Purpose |
|---|---|
| `mise/config.toml` | Python version |
| `mise/tasks/` | one script per task, with description and arguments at the top |
| `trackplan/parser.py` | reads `.track` files |
| `trackplan/catalog.py` | track piece geometry from `catalogs/*.toml` |
| `trackplan/layout.py` | computes positions, checks the plan |
| `trackplan/clearance.py` | finds tracks that are too close together |
| `trackplan/analysis.py` | topology, driving, free space, gaps, matching straights |
| `trackplan/feeder.py` | resistance between feeder track and layout |
| `trackplan/report.py` | text output of the commands |
| `trackplan/inventory.py` | reads `.inventory` files, compares parts |
| `trackplan/site.py` | writes the static pages |
| `trackplan/server.py` | local preview: web server, file watching, server-sent events |
| `trackplan/web/` | view (SVG); `index.html` is the template of all pages, `live.js` is only used by the local preview |
| `docs/` | generated pages for GitHub Pages |
