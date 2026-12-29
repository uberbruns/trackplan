# Trackplan

Trackplan describes model railway layouts as text and draws them live in the browser.

AI agents create the track plans. The provided libraries support them: track piece catalogs and commands that check and analyze a layout. You review the result in the browser. The views are configurable and optimized for reading them while building the track.

The browser only shows the plan. Changes are made in the `.track` files and appear immediately.

> [!NOTE]
> This tool was built with AI assistance for personal use. It does what it needs to do, but is not meant to be production-grade quality (whatever this may mean).

## Get started

[mise](https://mise.jdx.dev) installs Python and runs the tasks. No further packages are needed.

```bash
mise install
mise run view
```

The second command opens <http://127.0.0.1:8765/> with all layouts in `projects/`.

## Use it with your own track

The supplied inventory and layouts describe one particular collection. Adapt the project in five steps:

1. Clone the repository and run `mise install`.
2. Replace [k-track.inventory](inventories/k-track.inventory) with a list of your own pieces. Create one file per track system. [FORMAT.md](FORMAT.md#inventories) describes the format.
3. Delete the folders in `projects/`.
4. Let your agent create new layouts from your inventory. [AGENTS.md](AGENTS.md) contains its instructions.
5. Run `mise run view` and review the result. The view needs at least one layout in `projects/`.

Tell the agent the size of your board and what the layout should offer, for example:

> Create a layout for a board of 2000 x 1000 mm with two ovals and two sidings. Use only the pieces in my inventory.

Märklin C Track and part of K Track are included, both in H0. Other pieces can be added to a [track system file](FORMAT.md#track-systems).

## Review a layout

The page shows the drawing and a sidebar. The "Layout" menu switches between layouts.

The "View" menu configures the drawing. The browser remembers the settings:

- "Color" colors the track by track type, radius or module.
- "Articles" shows the article number beside every track piece.
- "Names", "Joints" and "Legend" show or hide these elements.
- "Dimensions" and "Directions" show the board size and the cardinal directions.
- "Turn 180°" shows the board from the opposite side.

The sidebar contains four sections:

- "Messages" lists errors and warnings, such as overlapping tracks or missing parts.
- "Structure" lists modules, tracks and track pieces. Each entry can be hidden in the drawing.
- "Parts list" compares the needed pieces with your inventory.
- "Remaining stock" lists the pieces that the layout does not use.

"Save" downloads the layout as a JPEG for a sheet of 30 x 20 cm at 300 dpi. The image uses the current view settings.

## Supplied layouts

[Schienenbus](projects/schienenbus/layout.track) is a small C Track example with modules and its own inventory.

The other layouts use K Track on a board of 2600 x 1400 mm. Each one has three sidings and can be built on its own from the supplied inventory:

- [Schmugglerhafen](projects/schmugglerhafen/layout.track)
- [Strandbad](projects/strandbad/layout.track)
- [Schokoladenfabrik](projects/schokoladenfabrik/layout.track)
- [Stahlwerk](projects/stahlwerk/layout.track)
- [Doppelagent](projects/doppelagent/layout.track)
- [Sputnik](projects/sputnik/layout.track): A train passes all circles without a turnout being thrown.
- [Rollschuhdisco](projects/rollschuhdisco/layout.track)
- [Kassette](projects/kassette/layout.track)
- [Tonband](projects/tonband/layout.track)

## Documentation

- [FORMAT.md](FORMAT.md) describes layouts, inventories and track systems.
- [AGENTS.md](AGENTS.md) contains the workflow, the commands and the code structure.
