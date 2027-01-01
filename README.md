# Trackplan

Every year, I set up my model railway in the basement for the kids in the family. When a track is built ad hoc, it often becomes apparent only during construction that the track does not fit together or that pieces are missing. Trackplan moves this verification to the planning stage. It supports the design of varied layouts and checks for each of them whether it can be built from the available track.

The work is divided between an AI agent and a set of tools. The agent decides which piece follows which and writes the layout down as text, while the tools compute all positions and check the geometry, the board size and the required pieces. The result is shown in a live view in the browser:

![Sputnik layout: three nested circles that form one continuous line, with article numbers and colors by module](images/sputnik.jpg)

*[Sputnik](projects/sputnik/layout.track), one of the included layouts. All of them can be explored online at [uberbruns.github.io/trackplan](https://uberbruns.github.io/trackplan).*

> [!NOTE]
> This tool was built with AI assistance for personal use. It does what it needs to do, but is not meant to be production-grade quality (whatever this may mean).

## How it works

Everything starts with an **inventory**, which lists the available track by quantity and article number:

```
15x 2231           # R2 30°
2x 2262            # left
17x 2200           # 180 mm
```

A **layout** then declares how these pieces connect. The following example describes an oval with a siding:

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

Apart from the board size, only the starting point has coordinates, because all other positions follow from the geometry of the pieces. The name `W` identifies the turnout where the siding branches off. Larger layouts can be split into modules.

The **check** determines whether a layout can be built. It validates geometry, board size and inventory, and it reports gaps, tracks that are too close together and missing pieces. If the oval used the tighter curve 2221, for example, it would need more of them than the inventory contains:

```
error: Inventory lacks 4 x 2221 (Curve R1 30°): 12 needed, 8 available
```

The agent uses these messages to correct its own work. When it needs to know more, such as the length of a siding, the free space behind it or the spare parts, further commands provide the answer.

While the agent edits the files, the **view** renders the current state in the browser. It is read-only, because the text files are the single source of truth.

## Get started

The only dependency is [mise](https://mise.jdx.dev), which provides Python and runs the tasks:

```bash
mise install
mise run view
```

The view then opens with the [layouts in this repository](#layouts-in-this-repository).

## Design your own layout

The included inventory describes the collection behind the K Track layouts in this repository. To design layouts for your own track:

1. Replace the contents of [k-track.inventory](inventories/k-track.inventory) with your pieces.
2. Clear the `projects/` folder.
3. Start your agent in the repository and describe the layout. [AGENTS.md](AGENTS.md) contains its instructions.
4. Run `mise run view` once the first layout exists.

The description works best if it names the board size and the features you want, for example:

> Create a layout for a board of 2000 x 1000 mm with two ovals and two sidings. Use only the pieces in the inventory.

The track catalog covers Märklin C Track and part of K Track, both in H0. If you use other pieces or systems, you can [add them as TOML](FORMAT.md#track-systems).

## Review a layout

Next to the drawing, the view has a sidebar with four sections:

| Section | Content |
|---|---|
| Messages | Errors and warnings from the check |
| Structure | Modules, tracks and pieces, which can be hidden individually |
| Parts list | Required pieces compared with the inventory |
| Remaining stock | Pieces the layout does not use |

The drawing itself is configured in the "View" menu. Colors by track type or module help when comparing designs, while article numbers and joints are meant for building. For use during construction, "Save" exports the drawing as a JPEG in print quality.

## Publish the layouts

The view consists of static HTML pages, one for each layout, so it can also be published without a server. The following command writes the pages to the folder `docs/`, from which GitHub Pages can serve them once the changes are pushed:

```bash
mise run deploy
```

## Layouts in this repository

If you want to read a layout file, Schienenbus is the easiest one to start with. It is a small C Track example, while the other twelve use K Track and can each be built from the included inventory.

| Layout | Idea |
|---|---|
| [Schienenbus](projects/schienenbus/layout.track) | Single-track oval with a station and a factory |
| [Schmugglerhafen](projects/schmugglerhafen/layout.track) | Two ovals with a station and a harbour line |
| [Strandbad](projects/strandbad/layout.track) | Oval with a station and a second line around a lake |
| [Stahlwerk](projects/stahlwerk/layout.track) | Double-track main line around a freight yard |
| [Stahlwerk 2](projects/stahlwerk_2/layout.track) | Variant of Stahlwerk with a diagonal reversing line through the freight yard |
| [Schokoladenfabrik](projects/schokoladenfabrik/layout.track) | Oval with two factories and a reversing line |
| [Doppelagent](projects/doppelagent/layout.track) | Two ovals with a diagonal reversing line |
| [Sputnik](projects/sputnik/layout.track) | Three nested circles that form one continuous line |
| [Sputnik 2](projects/sputnik_2/layout.track) | Variant of Sputnik whose circles also run separately, built from every piece in the inventory |
| [Rollschuhdisco](projects/rollschuhdisco/layout.track) | Lying figure 8 inside an oval |
| [Kassette](projects/kassette/layout.track) | Two rings side by side with a third one around both |
| [Tonband](projects/tonband/layout.track) | Variant of Kassette with a passing loop |
| [Discjockey](projects/discjockey/layout.track) | Two rings that also run as a lying figure 8, with a third ring around both |

## Documentation

- [FORMAT.md](FORMAT.md) specifies layouts, inventories and track catalogs.
- [AGENTS.md](AGENTS.md) covers the agent workflow, all commands and the code structure.
