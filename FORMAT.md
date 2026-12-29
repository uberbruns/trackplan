# File formats

- [Layouts and modules](#layouts): `.track`
- [Inventories](#inventories): `.inventory`
- [Track systems](#track-systems): `.toml`

Rules for `.track` and `.inventory` files:

- One statement per line. Blocks start with `{` at the end of a line and end with `}` on a line of its own.
- Indentation is free. The encoding is UTF-8.
- Dimensions are in millimetres, angles in degrees, the decimal separator is a point.
- Names consist of letters, digits and `_` and start with a letter or `_`.

## Layouts

A `.track` file describes which track pieces are joined. Only one fixed point needs coordinates, all other positions are computed.

- x points right, y points up, angles are counterclockwise. Heading 0 points right.
- `left` and `right` always refer to the direction of travel along the track.

### Complete example

```
## Oval with passing track.
layout "Small Oval" {
  system "maerklin-c"
  board 2100 x 1050
}

## R2 semicircle, curves left from in to out.
module Loop {
  track Curve {
    6x 24230 left
  }
  port in = Curve.start
  port out = Curve.end
}

track Front {
  start (500, 80) heading 0
  T1: 24611                  ## Entry
  2x 24172
  24188
  T2: 24612 through>entry    ## Exit, run from the through branch to the entry
}

track Passing {
  from T1.diverging
  24224 right
  24188
  24224 right
  to T2.diverging
}

place East = Loop.in at T2.entry
place West = Loop.out at T1.entry

track Back {
  from East.out
  3x 24188
  2x 24172
  to West.in
}
```

### Comments

| Syntax | Meaning |
|---|---|
| `# Text` | Comment, visible only in the file |
| `## Text` | Documentation, also shown in the view |

Documentation belongs to the statement on the same line or directly below. Several `##` lines are combined. A blank line or a `#` comment in between breaks the association.

Documentation is possible for `layout`, `module`, `track`, `place` and track pieces. Documentation on `place` replaces that of the module in the view.

### Layout block

Only allowed in the main file. All entries are optional.

```
layout "Title" {
  description "Text"
  system "maerklin-c"    # default; or path to a .toml file
  board 2500 x 1050      # the bottom left corner is at (0, 0)
  tolerance 2            # permitted offset of a joint, default 2 mm
}
```

### Tracks

A track is a sequence of track pieces in the direction of travel.

```
track Name {
  start (500, 80) heading 0   # fixed point ...
  from T1.diverging           # ... or continuation of a port
  level 1                     # optional, default 0
  24188
  to T2.diverging             # optional: checks that the target is reached
}
```

- `start` and `from` are mutually exclusive and come before the first track piece.
- If no entry of a scope has a fixed point, the first entry without `from` or `at` is placed at (0, 0) with heading 0. This is the normal case in modules.
- `to` does not change positions. It reports a gap as an error.
- Tracks on different levels may cross. Gradients and heights are not computed.

### Track pieces

```
[Name:] [count x] article [left|right] [entry>exit]
```

| Example | Meaning |
|---|---|
| `24188` | one track piece |
| `4x 24188` | four identical track pieces |
| `6x 24230 left` | curves, the direction is required |
| `T1: 24611` | named piece, referenced as `T1.diverging` |
| `T2: 24612 through>entry` | turnout run against its default route |
| `24188, 24172, 24230 left` | several entries on one line |

Ports by kind:

| Kind | Ports | Default route |
|---|---|---|
| Straight, curve | `a`, `b` | `a>b` |
| Turnout | `entry`, `through`, `diverging` | `entry>through` |
| Curved turnout | `entry`, `inner`, `outer` | `entry>inner` |
| Three-way turnout | `entry`, `through`, `left`, `right` | `entry>through` |
| Crossing, double slip | `a1`, `a2`, `b1`, `b2` | `a1>a2` |
| Bumper | `a` | ends there |

On crossings and double slips, seen in direction `a1>a2`, track b leads from the right (`b1`) to the left (`b2`). A double slip also has the routes `a1>b2` and `b1>a2`. No track piece may follow a bumper.

Every track also has the ports `start` and `end`, for example `Back.end`.

### Modules

A module is a reusable section with its own coordinate system. Only its ports are visible from outside. Names are local to their module.

```
module Loop {
  track Curve {
    6x 24230 left
  }
  port in = Curve.start
  port out = Curve.end
}
```

Modules contain tracks, notes and other modules (`place`). They are defined at the top level of a file.

```
place East = Loop.in at Station.east             # port to port
place Station = StationModule at (515, 85) rotation 0   # module origin as fixed point
place Station = StationModule                    # like a track without a fixed point
```

Modules from other files are available after an import. The path is relative to the importing file. Imported files contain only modules and further imports.

```
import "modules/station.track"
```

### Notes

```
note "Valley Halt" at (1250, 30)
```

### Messages

| Severity | Cases |
|---|---|
| Error | syntax, unknown names or articles, missed `to`, overlap on the same level, track end connected more than once, parts missing from the inventory, maximum size exceeded |
| Warning | tracks too close together, track outside the board, track ends less than 40 mm apart, parts that need substitutes, board larger than the maximum size |
| Info | open track ends, layout fits only when rotated |

Joints result from positions: two track ends are connected if they are within the tolerance and at most 1° out of line. The overlap check compares track centres.

The clearance check compares the distance between track centres on the same level with the `min_spacing` of the track system: 57 mm for K Track, 64.3 mm for C Track. Both are the smallest parallel spacing the track geometry provides. Tracks that leave the same turnout or crossing may be closer as long as their spacing keeps growing. Each section is reported once, at its narrowest point. The value is the same for straights and curves; overhang of long vehicles in curves is not computed. The check is skipped while the plan has errors.

## Inventories

An `.inventory` file lists the track pieces you own.

```
# Parts in the attic.
inventory "Attic" {
  description "Boxes on the left shelf"
  system "maerklin-c"
}

import "club.inventory"

group RedBox {
  12x 24230          # curves without left or right
  4x 24188, 2x 24172
}

2x 24611
```

- The `inventory` block is optional. If `system` is given, it must match the layout.
- An entry is `[count x] article`. Entries of the same article add up across groups and imported files.
- Groups structure the file and do not affect the check. They cannot be nested.
- `#` starts a comment. `##` has no special meaning here.

### Build check

```bash
mise run check my.track --inventory my.inventory --max-size 2400x1200
```

The layout counts as buildable if the check reports no errors.

**Parts:** Missing straights are replaced by spare straights of the same total length, missing curves by spare curves of the same radius and total angle. A substitute consists of at most four pieces and deviates by at most 0.15 mm or 0.15°. Spare means that the layout does not need the piece elsewhere. Turnouts, crossings, bumpers and pieces with a `function` such as uncouplers are never replaced. For more than 200 missing pieces, or if the search for a complete solution is cut short, substitutes are assigned in sequence and a possible solution may be missed.

**Size:** The width and depth of the track including the roadbed must not exceed the maximum size. A rotation by 90° is considered, other angles are not.

## Track systems

A track system is a TOML file like [maerklin-c.toml](trackplan/catalogs/maerklin-c.toml). Fields by kind:

| `kind` | Fields |
|---|---|
| `straight`, `bumper` | `length` |
| `curve` | `radius`, `angle` |
| `turnout` | `length`, `radius`, `angle`, `direction` |
| `curved_turnout` | `radius`, `angle`, `offset`, `direction` |
| `three_way_turnout` | `length`, `radius`, `angle` |
| `crossing`, `double_slip` | `length`, `angle` |

Every article also needs `name` and `group`. `function` is optional; `function = "feeder"` marks the feeder track for `mise run feeder`. Article numbers start with a digit. A `bumper` with `clip_on = true` sits on the rails of the last track piece and adds no track.

The optional `min_spacing` at the top of the file turns on the clearance check.

### Origin of the supplied data

Märklin C Track (`maerklin-c`) and part of K Track (`maerklin-k`) are included, both in H0. The lengths, radii and angles come from Märklin's product pages and the C Track manual.

The straight offset in the outer branch of curved turnouts is derived from the stated parallel spacing. It is 77.5 and 64.3 mm for C Track and 64.6 mm for K Track. For 24671/24672 it matches the dimensions in the manual. For 24771/24772 and K Track it has not been checked against a drawing.
