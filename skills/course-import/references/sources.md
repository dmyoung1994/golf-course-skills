# Choosing sources

## In the United States

Everything needed is public and the scripts find it: NAIP aerials, USGS 1 m
elevation, USGS 3DEP lidar.

- **Elevation and lidar need not match.** Use the newest elevation that covers the
  course, and the newest lidar that does. Tree heights are measured above the
  lidar's own ground, so an older cloud does no harm; note both dates. `--list` shows what covers the course. A catalogue box can cover a course
  its survey misses; `get-lidar.py` uses the true footprint and stops if there are
  no ground returns. Take the next older survey then. An elevation model can be empty in the same way:
  look at the ground under the holes, not at the tile's name.
- **Flight dates** are in the survey's metadata page, not its name (which carries
  the project year) and not the publication date. Look them up and pass them as
  `--collected`; they decide what you can trust.
- USGS heights are metres above NAVD88: `--vertical EPSG:5703` in the lower 48
  states.

## Choosing aerials

List every flight, then pick by what each one shows, not only by date.

| You need | Look for |
|---|---|
| Sand | dry, uncovered, sun fairly high. In a closure photograph sand is dark or the same green as the turf; the script skips a date when sand is hardly brighter than turf |
| Standing trees | the newest leaf-on date. Leaf-off hides broadleaf trees and would drop them as felled |
| Mown edges | growing season, so fairway and rough differ |

A flight may cover part of the course: `--allow-gaps` keeps it, and the next
image in the list fills in. State tiles overlap, so the neighbouring state's
flight may cover the rest.

## Where lidar misleads, beside water

- **Retaining walls.** A 1 m ground grid rounds off the edge behind a wall, so the lawn slopes
  into the water where it should stand level to the cap. Read the height 3.5 to 5.5 m back from
  the edge, and when you load the ground hold the last 5 m of turf at that height, down to the
  wall. Only where a photograph shows a wall: a grass bank does slope.
- **Tides.** The ground under tidal water is the water's surface at the hour of the flight, not
  the bed, and `surfaceM` is that level too. Choose one level (mean tide, from the nearest tide
  gauge, in the same vertical datum), write it in the notes, and treat low ground joined to the sea
  below it as water. Keep narrow marsh creeks. The bed is unknown.

## Cliffs and rock

- **Read faces from all points.** The class "ground" (2) leaves out most of a steep face, so the ground grid
  rounds the edge. For the place, height and lean of a cliff use every point except noise (7 and 18).
- **A height map cannot hold an upright face.** Give a cliff that matters a mesh of its own, and lower the
  ground beneath it. Say in the notes that overhangs, cracks and thin layers are judged.
- Measure edge to drop and the depth of the fall. Descriptions get the side wrong; the survey does not.

## Dry country

- **Living turf ends before the mapped rough does.** Infrared minus red in the newest aerial tells it from sage
  and sand. Straw-coloured grass is grass without life, not sand: decide which state of the course you draw.
- A gap in a mapped fairway may be a rock or a clump of shrubs. Raw sand with shrubs that crosses a hole is waste
  (`"kind": "waste"`), not a bunker.
- Compare the number of tee pads with the card: pads are sometimes tagged as fairway.

## A course younger than its surveys

Compare the flight date with the year the course was built. Ground flown before that is **wrong** under the
holes, not merely old, and nothing in the files says so.

- Look for a newer flight in the 3DEP index, The National Map, OpenTopography and the state's own list.
- Outside the turf and the building site the old ground still holds. An aerial from the time of building shows
  what was moved.
- Do not export the old ground under the holes as measured. If heights are needed there, fit a smooth surface to the
  untouched land just outside the turf, and mark it as inferred. Contours of greens and depths of bunkers stay unknown.
- Outlines can still be traced from an open aerial taken after the opening.


OpenStreetMap often has the clubhouse and not the homes along the fairways. Machine-drawn sets
fill in: Microsoft's building footprints cover much of the world under the ODbL. Check the licence
of the copy you take, then `add-buildings.py --footprints FILE --footprints-source ... --footprints-licence ...`.

## Open to look at is not open to use

State and county aerials at 15 cm, assessors' photographs and engineers' plans in council papers can often be read by
anyone and still not be licensed for tracing. Find the licence before opening them; if there is none, link the page and trace
from the open aerial.

## Elsewhere

OpenStreetMap covers the world, so steps 1 and 3 work anywhere the course is
mapped in detail. Elevation, imagery and lidar come from national agencies. Places
to start (check the licence and the date each time):

| Country | Start with |
|---|---|
| England, Wales, Scotland | Environment Agency, Natural Resources Wales and Scottish Remote Sensing Portal lidar |
| Ireland | Geological Survey Ireland lidar |
| Canada | CanElevation / HRDEM |
| Australia | ELVIS (Geoscience Australia) |
| New Zealand | LINZ Data Service |
| Netherlands, France, Spain | AHN; IGN LiDAR HD; CNIG PNOA |

Then:

- **Elevation:** `get-elevation.py --source FILE.tif`. It must be a terrain model
  (DTM). A surface model (DSM) has trees and roofs in the ground.
- **Imagery:** `get-imagery.py --file ORTHO.tif --date ... --source ... --licence ...`.
  Commercial web map tiles are not a source: their terms forbid tracing.
- **Lidar:** `get-lidar.py --files "TILES/*.laz"`. Needs ground classified as 2.
- No near-infrared band is fine: sand is then told from turf by greenness.

No public lidar at all? Skip steps 6 and 7's measurements and say so. Do not
scatter trees to make it look finished.

## When the map is thin

`get-map.py` prints what is mapped. If greens or bunkers are missing, the fix that
lasts is to add them to OpenStreetMap, following its rules on permitted sources,
and fetch again. Never copy outlines from another company's course map.
