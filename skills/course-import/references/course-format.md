# Course format (`golf-course-data/1`)

What `export-course.py` writes. `course.json` alone is enough to build a course;
the other files are the same data in forms other tools read directly.

## Contents

- [Coordinates](#coordinates)
- [course.json](#coursejson)
- [Features](#features)
- [Trees, buildings, models](#trees-buildings-models)
- [Ground and surface rasters](#ground-and-surface-rasters)
- [Loading it in an engine](#loading-it-in-an-engine)

## Coordinates

Metres, from one origin near the middle of the property: **x east, z south**,
heights up. That is the ground plane of a y-up, right-handed world (three.js,
glTF, Godot). Heights are true elevations above `frame.verticalCrs`, so subtract
`elevation.heightmap.minM`, or any level you like, before building a scene.

`easting = originEasting + x`, `northing = originNorthing - z` in `frame.crs`. A course from
a picture may be nowhere on Earth: then `crs` is `null`, and the layers are in metres,
x east and y north.

| Engine | Position (metres) |
|---|---|
| three.js, Godot, glTF, Metal | `(x, height, z)` |
| Unity | `(x, height, -z)` |
| Unreal (centimetres) | `(100 * x, 100 * z, 100 * height)` |

## course.json

| Field | Holds |
|---|---|
| `format`, `name`, `address`, `par`, `lengthM` | identity |
| `frame` | `crs`, `verticalCrs`, `originEasting`, `originNorthing`, `originLonLat` |
| `bounds` | `minX`, `minZ`, `maxX`, `maxZ` of the playable area |
| `holes` | in order, see below |
| `walks` | green-to-next-tee lines, straight, for cameras or carts |
| `features` | lists by kind, see [Features](#features) |
| `trees`, `buildings`, `models` | see [below](#trees-buildings-models) |
| `environment` | turf, species, sand, climate, and for a designed coast `sea` (`windMps`, `waveHeightM`), `sun`, `skyline` and `cameras`, where each picture was taken from: `{value, evidence, confidence}` each. Absent if step 9 was skipped |
| `elevation`, `surfaces` | the raster files and how to decode them |
| `surroundings` | distant land, if fetched |
| `sources` | what came from where, with date and licence |
| `kind` | `designed` for a course made by concept-to-course; absent for a real one |
| `carved` | kinds whose depth is already cut into the elevation, so do not carve them again |
| `changes` | what was altered since the surveys, each with `date`, `evidence`, `confidence` and perhaps `goodToM`; absent if nothing was |
| `openQuestions` | what is known to be missing or unproven |

A hole: `number`, `name`, `par`, `strokeIndex`, `lengthM`, `route` (points
`[x, z, height]`, back tee to green), `green` (a feature ID) and `tees` (feature
IDs, longest first).

## Features

Outlines are open rings of `[x, z]`, with no limit on points. `inner` holds islands
(grass in a bunker, land in a lake). Every feature has an `id` that stays the same
between runs, and a `status` saying how its shape was established.

| Kind | Shape | Extra fields |
|---|---|---|
| `tees` | area | `hole`, `toGreenM`, `elevationM` |
| `greens` | area | `hole`, `pin` `[x, z, height]`, `pinStatus`, `elevationM` |
| `fairways` | area | `hole`, `edge` (mapped or smoothed), `elevationM` |
| `rough` | area | only where mapped; elsewhere assume rough inside `bounds` |
| `bunkers` | area | `hole`, `elevationM` (middle of the sand), `depthM`, `depthStatus`, `face`, `lip` and `kind` (`waste` for sand with trees in it) if recorded, `noSandIn` naming the newest photograph if it shows none |
| `water` | area | `hole`, `surfaceM` (water level), `depthM`, `depthStatus`, `sloping` `[low, high]` if it is not level |
| `streams` | line | `widthM`, `widthStatus` |
| `cartPaths`, `roads` | line | `widthM`, `widthStatus`, `surface`, `bridge`, and `class` for roads |
| `bridges` | area | |
| `woods`, `flowerBeds`, `sand`, `drivingRange` | area | |
| `forestFloor` | area | `cover`: beds under the trees, derived from the crowns |
| `rocks` | area | designed courses: `hole`, `heightM`. Their bulk is in the ground; dress them with rock models |
| `cliffs` | area | designed courses: steep bare rock. `heightM` from foot to top, `facesDeg` the bearing it looks toward |
| `scrub` | area | designed courses: drifts of low shrubs, `heightM`, `species` |

A designed course also has `pins` (more hole locations) and `pinnableShare` on greens, `kind`
and `why` on bunkers, `surfaceM` on streams, and `species` on trees.

A feature altered since the surveys has `changed`, its part of that list, and perhaps `groundByM`: how much
the ground there was raised (or lowered, below zero). The elevation files do not include it.

`hole` is `null` for practice ground and for another course on the same property.
A `null` value always has a status beside it saying why it is unknown.

Where features overlap, the one later in `surfaces.legend` lies on top.

## Trees, buildings, models

A tree: `x`, `z`, `groundM`, `heightM`, `crownRadiusM`, `shape` (`conical`,
`rounded` or `unknown`), `inBounds`, and `checked`, the date of the photograph it was
last seen in. A tree with a `status` was not measured one by one: "inferred" ones fill canopy the lidar
saw but could not tell apart, "changed" ones were planted since. Position is the top of the crown. Trees out of bounds are scenery.

A building: `outline`, `baseM` (lowest ground under it), `heightM`,
`heightStatus`, `roofRgb`, `onProperty`, `use`, `name`. If it has a `model`, draw that
instead of a block.

A model: `file` (GLB, metres, y up) and `placement`: rotate by `-angleDeg` about the
up axis, then move to `centre` `[x, z]` at height `datumM`.

## Ground and surface rasters

- `elevation.tif`: 32-bit float metres, georeferenced, the source survey's own
  samples when `elevation.exactSourceSamples` is true.
- `terrain.raw`, with `--raw 2049`: the same ground as the square grid game terrains
  import. `elevation.raw` gives its size, position and settings for Unity.
- `heightmap.png`: 16-bit, covering `bounds`. `metres = minM + value / 65535 *
  (maxM - minM)`. Row 0 is north, column 0 west, values at cell centres. It is not a
  power of two in size: resample it if your engine needs that.
- `surfaces.png`: 8-bit, covering `bounds`, the top surface in each cell. The values
  are in `surfaces.legend`. Handy for ball lies and for painting materials; use the
  outlines where you need a clean edge.
- `layers/*.geojson`: every kind in longitude and latitude, plus `holes`, `pins`,
  `trees` and `buildings`.

## Loading it in an engine

1. Build the ground from the heightmap over `bounds`. The survey shows the bunkers'
   broad hollows but not their lips: carve `depthM` where it is given, unless the kind is
   listed in `carved`.
2. Paint by `surfaces.png`, or cut the outlines into the mesh for crisp edges.
3. Lay water flat at `surfaceM`. The survey records the water's surface, not its bed.
4. Place trees at `groundM`, scaled to `heightM` and `crownRadiusM`.
5. Put the ball at the first of a hole's `tees` and the flag at its green's `pin`.
