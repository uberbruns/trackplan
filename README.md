# Trackplan

Trackplan is a toolkit for designing model railway layouts with AI agents. Layouts are text files, and a live view renders them in the browser.

![Sputnik layout: three nested circles that form one continuous line, with article numbers and colors by module](images/sputnik.jpg)

*[Sputnik](projects/sputnik/layout.track), one of the included layouts, exported from the view.*

Model railways are built from prefabricated track with fixed lengths and radii. A design has to close geometrically, fit on the board and get by with the pieces at hand. Trackplan divides this work: the agent decides which piece follows which, while positions and constraints are computed instead of estimated.

> [!NOTE]
> This tool was built with AI assistance for personal use. It does what it needs to do, but is not meant to be production-grade quality (whatever this may mean).

## How it works

An **inventory** lists the available track by quantity and manufacturer's article number:

```
15x 2231           # R2 30°
2x 2262            # left
17x 2200           # 180 mm
```

A **layout** declares how these pieces connect. This one is an oval with a siding, a side track that ends at a buffer stop:

```
## Oval with one siding on the inside.
layout "Small Oval" {
  system "maerklin-k"
  board 1500 x 1000
}

track Oval {
  start (500, 75)
  W: 2262                 ## Access to the siding
  2x 2200
  6x 2231 left
  2206, 2x 2200
  6x 2231 left
  to Oval.start
}

track Siding {
  from W.diverging
  2232 right
  2206
  7391                    ## Buffer stop
}
```

Apart from the board size, only the starting point has coordinates; all other positions follow from the geometry of the pieces. `W` names the turnout that the siding branches off from. Larger layouts can be split into modules.

The **check** validates a layout against geometry, board and inventory. It reports gaps, tracks that are too close together and missing pieces. With the tighter curve 2221, for example, the oval would exceed the inventory:

```
error: Inventory lacks 4 x 2221 (Curve R1 30°): 12 needed, 8 available
```

Agents use these messages to correct their own work. Further commands answer questions about siding lengths, free space or spare parts.

The **view** renders the layout in the browser and updates on every change. It is read-only, because the text files are the single source of truth.

## Get started

Trackplan needs [mise](https://mise.jdx.dev), which provides Python and runs the tasks. There are no other dependencies.

```bash
mise install
mise run view
```

This opens the view with the [layouts in this repository](#layouts-in-this-repository).

## Design your own layout

The included inventory describes the author's collection. To work with your own:

1. Replace the contents of [k-track.inventory](inventories/k-track.inventory) with your pieces.
2. Clear the `projects/` folder.
3. Start your agent in the repository and describe the layout. [AGENTS.md](AGENTS.md) contains its instructions.
4. Run `mise run view` once the first layout exists.

A prompt should name the board size and the features you want:

> Create a layout for a board of 2000 x 1000 mm with two ovals and two sidings. Use only the pieces in my inventory.

The track catalog covers Märklin C Track and part of K Track, both in H0. Other pieces and systems can be [added as TOML](FORMAT.md#track-systems).

## Review a layout

The sidebar of the view has four sections:

| Section | Content |
|---|---|
| Messages | Errors and warnings from the check |
| Structure | Modules, tracks and pieces, which can be hidden individually |
| Parts list | Required pieces compared with the inventory |
| Remaining stock | Pieces the layout does not use |

The "View" menu configures the drawing. Colors by track type or module help when comparing designs, while article numbers and joints are meant for building. "Save" exports the drawing as a JPEG in print quality.

## Layouts in this repository

[Schienenbus](projects/schienenbus/layout.track) is a small C Track example and the easiest file to start reading. The other nine use K Track and can each be built from the included inventory.

| Layout | Idea |
|---|---|
| [Schienenbus](projects/schienenbus/layout.track) | Single-track oval with a station and a factory |
| [Schmugglerhafen](projects/schmugglerhafen/layout.track) | Two ovals with a station and a harbour line |
| [Strandbad](projects/strandbad/layout.track) | Oval with a station and a second line around a lake |
| [Stahlwerk](projects/stahlwerk/layout.track) | Double-track main line around a freight yard |
| [Schokoladenfabrik](projects/schokoladenfabrik/layout.track) | Oval with two factories and a line that reverses the direction of travel |
| [Doppelagent](projects/doppelagent/layout.track) | Two ovals with a diagonal that reverses the direction of travel |
| [Sputnik](projects/sputnik/layout.track) | Three nested circles that form one continuous line |
| [Rollschuhdisco](projects/rollschuhdisco/layout.track) | Lying figure 8 inside an oval |
| [Kassette](projects/kassette/layout.track) | Two rings side by side with a third one around both |
| [Tonband](projects/tonband/layout.track) | Variant of Kassette with a passing loop |

## Documentation

- [FORMAT.md](FORMAT.md) specifies layouts, inventories and track catalogs.
- [AGENTS.md](AGENTS.md) covers the agent workflow, all commands and the code structure.
