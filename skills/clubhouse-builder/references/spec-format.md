# Building description format (`golf-building/1`)

One JSON file per building, read by `build-building.py`. Lengths are metres.
The frame is the roof survey's: `u` along, `v` across, from the survey's centre.
Heights are above the datum, which is the main floor. Sides are `n` (-v), `s` (+v),
`e` (+u) and `w` (-u): names for the model's sides, not compass directions.

A rectangle is `[u0, v0, u1, v1]` with `u0 < u1` and `v0 < v1`.

## Contents

- [Top level](#top-level)
- [Volumes and roofs](#volumes-and-roofs)
- [Galleries and colonnades](#galleries-and-colonnades)
- [Openings and dormers](#openings-and-dormers)
- [Boxes and awnings](#boxes-and-awnings)
- [Materials](#materials)

## Top level

| Field | Meaning |
|---|---|
| `format`, `id`, `name` | `golf-building/1`, a file-safe id, the display name |
| `placement` | `osmWay`, `centre` and `angleDeg` copied from `survey.json`; `datumM`, the main floor's height above the vertical datum; `crs` |
| `replaces` | IDs in `course.json` of the plain buildings this one stands in for |
| `sources` | list of `title`, `url`, `used`, `rights` |
| `defaults` | material names for `wall`, `trim`, `roof`, `deck`, `shutter`; `foot`, how far walls run below the datum |
| `materials` | see [Materials](#materials) |

`datumM` uses the same heights as `course.json`, `groundMedianM` and `heightsM` in
`survey.json`: metres above the vertical datum. The survey *prints* heights above its
ground median, so subtract `datumM - groundMedianM` from those to get heights for this
file.

Every item in every list below also needs `evidence` (a source and what it shows)
and `confidence`: `measured`, `observed` or `inferred`.

## Volumes and roofs

```json
{"id": "west-wing", "rect": [-50, 14.7, -30, 23.3], "eave": 4.15,
 "roof": {"overhang": 0.3, "profile": [[3.4, 5.85], [4.3, 6.05]], "sides": {"e": 0, "w": 0}},
 "evidence": "lidar roof survey; north-side photo 1976", "confidence": "measured"}
```

`rect` is the walls, not the roof edge. `eave` is the roof's height where it meets
the wall. `foot` and `wall` override the defaults; `"wall": null` is a roof on posts.

One roof type covers them all. `profile` lists `[metres in from the wall, height]`
from the eave inward; `sides` says how much each side slopes: 1 normally, 0 for a
side that stays vertical, or a fraction for a side that slopes faster or slower.

| Roof | How |
|---|---|
| Hip | `profile` ending at half the width |
| Hip with a flat top | `profile` ending sooner |
| Gable | as a hip, with the two end sides 0 |
| Shed (a porch roof) | three sides 0, `profile` running the full depth |
| Steeper over the house than the porch | `rect` the house walls, `overhang` the porch depth, `edge` the height of the outer edge, first profile entry `[0, height at the wall]` |
| Ridge round a sunken deck | flat top plus `well`, the deck's height |
| Flat with a parapet | no `profile`; `eave` is the parapet's top, `parapet` its height; `"cornice": false` drops the trim band |
| Steep front, near-flat back | two volumes meeting at the ridge, each with three `sides` at 0 |
| Recessed porch | one volume for the roof with `foot` just below its `eave`, over smaller flat ones for the walls behind |

Also: `overhang`, `fascia` (depth of the edge board), `material`, `deckMaterial`,
`soffit`, `trim`, and `rake`, how far the slopes run past a gable end (its edge gets a
sloping trim board). Gable ends take the volume's `wall` material, or trim when
`wall` is null.

Volumes may overlap, and should where wings join: two that only touch tend to leave a
slot. An opening must fit on one volume's wall, so keep each visible front in one
volume and divide the building behind it. Stop wings short of a recessed porch: a wall
that runs on behind the columns hides the front door, and the builder will say so.

## Galleries and colonnades

A gallery is a porch round some sides of a block. `outer` is the line through the
posts' centres; `posts` counts them per side, corners included. `top` is the
underside of the beam. `floors` are slabs, with `rail` the railing's height; `gaps`
leaves railing bays open at `[u, v]` points. `floors` is required, with at least one
entry; `material` and `top` set a floor's edge and surface. A deck on piers is the same
thing: posts running below the datum, with one railed floor at deck level.

```json
{"id": "gallery", "inner": [-12.4, 10.5, 2.9, 27.3], "outer": [-15.1, 7.8, 5.6, 30.0],
 "sides": ["n", "e", "s", "w"], "posts": {"n": 6, "e": 6, "s": 6, "w": 6},
 "post": 0.34, "foot": -0.35, "top": 4.95, "beam": 0.3,
 "floors": [{"height": 0.16, "thick": 0.7, "material": "masonry"}, {"height": 2.85, "rail": 0.9}]}
```

A colonnade is one straight row: `from`, `to`, `count`, `top`, `post`, `beam`. Put
a shed roof with `"wall": null` over it. Keep `top` at least the fascia and beam
depth below the roof's edge.

## Openings and dormers

```json
{"on": "house", "side": "n", "w": 1.0, "h": 1.8, "sill": 0.55, "at": [-9.4, -0.1],
 "lites": [3, 6], "shutters": true}
```

Give centres with `at`, or `count` and `margin` (from the wall's ends to the first
centre). `lites` is panes across and up. A door is `"kind": "door"` with `solid`,
the height of its lower panel. `shutterWidth` defaults to half the window. `frame`
(width), `trim` and `panel` (materials) are optional.

A dormer needs `side`, `at`, `w`, `front` (where its face stands), `depth` (back
into the roof), and the heights `base`, `top` (its eave) and `peak`. The face
belongs just up-slope of the eave, with `base` a little below the roof there.
`wall`, `material` (its roof) and `lites` are optional.

## Boxes and awnings

`boxes` are chimneys, rooftop units, skylights and finials: `rect`, `foot`, `top`,
`material`, and optionally `cap` (top material) and `crown` (a band below the top).

`awnings` are canopies: `rect`, `side` (the low edge), `high`, `low`, `valance`,
`foot`, `material`.

## Materials

```json
"slate": {"color": [0.4, 0.415, 0.45], "surface": "shingle", "roughness": 0.85}
```

`color` is sRGB, 0 to 1, as the surface would look in flat, even light. Sunlit
aerials read too bright and bluish: darken and neutralise what you sample.

`surface` is one of `siding`, `batten`, `masonry`, `plain`, `shingle`, `tile`,
`metal`, `membrane`, `glass`, `muntin`, `stripe`, `paving`. The builder uses
materials named `glass`, `muntin` and `porch` itself, so always define those.

In the GLB, `TEXCOORD_0` is in metres (panes, on glass) and `_SKY` is the share of
sky light reaching each vertex, so porches can be shaded without an ambient pass.
An engine that draws its own sash bars can skip the `muntin` primitive.
