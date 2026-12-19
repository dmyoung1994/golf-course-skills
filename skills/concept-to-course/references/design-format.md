# design.json

`"format": "golf-design/1"`, `name`, `seed`, `land`, `holes`, and the rest below. The trace and match
scripts write `holes`, parts of `land` and `water`; you write the rest. Edit anything: entries marked
`traced` are replaced when you trace again, yours are kept.

**Places on a hole** are `along`, metres from the back tee on the line of play, and `side`, metres
right of it (negative is left). Outlines are lists of `[along, side]`. On a green, `along` counts from
its centre.

`roughM` (14) is the width of mown rough round the fairways, greens and tees. Where the art runs meadow
right up to the fairway, use 4 to 6.

## land

```json
{"style": "heath", "reliefM": 6, "marginM": 190,
 "coast": {"shore": "cliff", "cliffM": 16,
           "sea": [[[-25, -900], [-60, 60], [-330, 900], [-3000, 900], [-3000, -900]],
                   {"hole": 1, "outline": [[60, 70], [64, -24], [108, -26], [128, 20]]}]},
 "shapes": [{"kind": "ridge", "hole": 3, "points": [[100, -70], [400, -80]], "widthM": 80, "heightM": 9}],
 "spots": [{"hole": 1, "along": 0, "heightM": 26, "reachM": 45}, {"hole": 1, "along": 375, "heightM": 15}],
 "rocks": [{"hole": 2, "at": [90, -9], "sizeM": 14, "heightM": 8}]}
```

| Field | Meaning |
|---|---|
| `style` | `flat`, `rolling`, `valley`, `mountain`, `heath`, `dunes`, `mesa` |
| `reliefM` | from low to high ground, before `shapes` |
| `marginM` | land kept round the holes; or `widthM`, `depthM` and `centre` |
| `coast` | `sea` outlines, `land` outlines for islands in it, `shore` `cliff` or `beach`, `cliffM`. The sea is at height 0. Run the open side far beyond the course. `land` with no `sea` puts water everywhere else: the easy way to make an island hole, one outline for the island and one for the mainland, each with its own `cliffM` if they differ (`{"hole", "outline", "cliffM"}`). Overlapping outlines add up, so when the plan gives an island's back and the view its front, write one merged outline |
| `shapes` | `hill`, `ridge`, `hollow`, `valley`, `plateau`: `at` or `points`, `widthM`, `heightM` |
| `rocks` | `at` and `sizeM` across the hole (`deepM` along it), or `outline`; `heightM` above the sea, or above the ground with `"onLand": true` |
| `spots` | ground heights; the land bends smoothly through them over `reachM` (90) |

Also: `cellM`, the grid (1; use 0.5 for one small hole), `coast.seaDepthM` (12) and `coast.shelf`, how fast the
sea floor falls (0.06).

Site places are `[x, z]`, x east and z south; with `hole`, they are `[along, side]`.

## holes

```json
{"number": 1, "par": 4, "name": "The Headland", "idea": "How much of the cove dare you cut off?",
 "route": [[0, 0], [-63, 174], [-148, 346]],
 "tees": [{"name": "back", "along": 0}, {"name": "forward", "along": 45, "side": 5, "size": [9, 8]}],
 "fairway": [{"outline": [[130, -14], [240, -16], [350, -10], [350, 9], [130, 12]]}],
 "green": {"outline": [[-16, 0], [0, 13], [16, 2], [0, -13]], "raiseM": 0.6, "tilt": {"percent": 2, "toward": "front"},
           "contours": [{"kind": "tier", "along": 3, "side": 0, "heightM": 0.4}]},
 "bunkers": [{"outline": [[365, -23], [374, -15], [368, -14]], "depthM": 1.4, "why": "guards the left pin"}],
 "trees": [{"along": 16, "side": -19, "heightM": 14, "crownRadiusM": 7, "species": "Monterey cypress"}]}
```

- A tee is levelled, with a bank of up to 25 m round it where the ground falls away. On a clifftop
  that bank can hide the water below: `"bankM": 6` keeps it short.
- `fairway` may instead be `{"from": 130, "to": 350, "profile": [[130, 26, 0], [240, 34, -6], [350, 20, 0]]}`:
  along, width, offset to the right.
- `green` may have `size` `[deep, wide]` and `shape` (`oval`, `square`, `kidney`, `boomerang`, `hourglass`,
  `pear`) in place of an outline. `contours` kinds: `ridge`, `swale`, `mound`, `hollow`, `tier`, `falseFront`.
  A green's level blends into the ground over up to 42 m; on a small island or shelf, `"tieIn": 0` keeps
  it to 8 m. The turf round a par 3 green is a `fairway` with an `outline`; use a small `roughM` with it.
- `bunkers` may have `along`, `side`, `size`, `angle` and `lobes` in place of an outline. `kind` is `bunker`,
  `pot` or `waste`; `"from": "green"` measures from the green centre.
- `mounds`: `{"along", "side", "size", "heightM"}`.

## The rest

| Field | Meaning |
|---|---|
| `water` | `outline`, or `at` and `size`, or `line` and `widthM` for a stream; `hole`, `levelM`, `depthM`, `bank` (`natural`, `steep`, `wall`), `islands` |
| `planting` | `mix` `[{"species", "share", "heightM": [low, high], "crownOfHeight"}]`, `cover` (share of the land wooded, 0 to 1), `stands` `[{"outline"` or `"hole", "along", "side", "size", "cover"}]`, `clearings`, `views` `[[from, to, width]]` kept open, `ground` |
| `planting.scrub` | low shrubs in drifts on open ground: `cover` (share of it, by default from `ground`: heath .3, none on grass), `heightM` `[low, high]`, `patchM` across, `species`, `areas` as `stands` |
| `rockAboveDeg` | ground steeper than this is listed as bare rock, `cliffs` (38) |
| `cartPaths`, `pathWidthM`, `pathSurface` | `false` for a walking course; a hole's `pathSide` (1 right, -1 left) moves its path |
| `clubhouse`, `buildings`, `range` | `at` `[x, z]`, `size`, `angleDeg`, `heightM`, `name` |
| `cliffSetbackM` | how far fairways stay from the cliff edge (9) |
| `environment` | anything an engine should know: light, turf, sand. Filled from the views. `sea` `{"windMps"}` gives wave height too |
| `boundsM` | how far the exported area, its rasters and the previews run beyond the golf (70). Raise it to take in sea stacks |
| `licence` | who owns the design and how others may use it |
