---
name: clubhouse-builder
description: Reconstruct a real building as an engine-ready 3D model from public photographs, written records, aerials and lidar. Made for golf clubhouses, and equally for a club's cabins, pro shop, halfway house or starter's hut. Use whenever someone asks to build, model, recreate or improve a clubhouse or a named building at a course ("build the clubhouse at Riviera", "the clubhouse looks generic", "make Butler Cabin look right"), or when a course import reaches a building players will recognise. Not for invented buildings, ordinary houses with nothing to do with golf, or a whole neighbourhood of background houses.
---

# Clubhouse builder

A clubhouse is the one building on a course people know by sight. The method:
**measure the mass from lidar, take the details from photographs, and write both
down as data.** The result is a building description (JSON, with the evidence for
every part) and a plain GLB that any engine can load.

Do not model from photographs alone. Photographs show what the porch looks like;
they do not show how big it is or where the back wing goes. Lidar does, to a few
centimetres, and it turns "does it look right?" into a
number you can improve.

Worked example: the two `.building.json` files in the repository's `examples/augusta-national`.

## Before you start

Python 3.11 or newer: `pip install -r requirements.txt` (beside this file). Run the
scripts from this skill's `scripts` folder. `WORK` is the [course-import](../course-import/SKILL.md)
work folder, after its steps 1 and 2: the map extract, lidar over the building, and
at least one aerial of 0.6 m or better. If there is no course yet, run those two
steps first. `NAME` is a short name for the building.

Given only a finished survey folder? Start with `read-roof.py` (step 3), then step 4;
`survey.json` is enough. Without a ground table, set `datumM` to `groundMedianM`, run the
walls 2 m below it, and say so. The
answer to "just the mass, no windows" is volumes, dormers with `"window": false` and
any porch that carries a roof, and it is done when the fit meets the numbers in step 5
and you have said what is still a guess.

## 1. Find the right building

Look it up in the map extract by `golf=clubhouse` or its name, and check its
position against the first tee and the last green. Names mislead: big clubs have
several white buildings with porches, and the nearest footprint to your guess may
be a guest cabin. Note the way id, latitude and longitude.

## 2. Gather evidence

```
python find-building-references.py --query "OLD HOUSE NAME, TOWN" --query "CLUB clubhouse" \
    --require TOWN --lat LAT --lon LON --out WORK/buildings/NAME/refs [--download]
```

This covers the Library of Congress historic surveys and Wikimedia Commons. Then
search the web for:

- **The building's history.** Its earlier name, architect and build date. Historic
  surveys file it under the old name, not the club's.
- **A National Register nomination** (npgallery.nps.gov). The best single source
  for an old clubhouse: written dimensions, scaled floor plans, and dated photographs
  whose captions say which way the camera faced. Read the whole document, including
  the plan pages and the separate photograph file.
- **Press photographs** of the club's big events and renovations. For a cabin or
  other small building these are often all there is; the archives rarely help.
- **Planning applications, architects' pages, club histories** for a modern one.

You want each side that a player will see, above all the side facing the course.
Make a contact sheet and look at every image: a text match is often another house.
For each image you use, write down its date, which side it shows, and what it proves.

Keep downloads in `WORK`. Link a photograph whose rights are restricted or unclear;
never copy it into a project, and never use one as a texture. Reading a size or a
window count from a photograph is fine.

**Buildings change.** Where sources disagree, newest wins for what exists (wings,
dormers, flat roofs) and the most exact wins for size. An old photograph is still
good for the proportions of a part that has not been altered.

## 3. Measure the roof

```
python survey-building-roof.py --work WORK --way WAY_ID --name NAME
```

Results go in `WORK/buildings/NAME/survey`. Everything from here on uses the survey's
own frame: `u` along the building, `v` across it, metres from its centre. Read, in
this order:

1. `roof.png`: the masses, ridges and flat decks. Find the front door's side now
   and write down which model side it is. `n` is only a name and need not be north,
   and to someone facing the `n` side `+u` runs to their left, which is easy to mirror.
2. The printed height table: eave and ridge heights, and where the slope changes.
   A roof that flattens toward its edge is a porch roof.
3. `profiles.png`: slopes, overhangs, pediments and dormers side-on, from every
   return. Only returns classed as building (red) reach `roof.png` and the score;
   decks, balconies and chimneys often sit in the other colours, so look for them here.
4. The ground table. Sites slope: a wing may have a whole extra storey at its low
   end, and the main floor's level is the ground at the front door, not the median.
5. `aerial.png`: dormers, skylights, flat roofs, canopies and roof colour. Zoom in
   and count.

Then turn the cells into roof planes, rather than fitting slopes by hand:

```
python read-roof.py WORK/buildings/NAME/survey/survey.json [--box=u0,v0,u1,v1 | --grid=u0,v0,u1,v1]
```

It lists each plane's facing, slope, reach, and heights at its low and high ends, then
where planes meet, which gives the ridges. `--box` (repeatable) fits one plane to a patch, `--grid`
prints the cells, for a dormer or a porch edge.

**Lidar sees roof edges, not walls.** Unless a photograph shows otherwise, put the wall
0.3 to 0.6 m inside the edge and give the roof that `overhang`; a deeper gap under the
edge is a porch. The roof can then be `measured` while its wall is a guess: say so in
`evidence`.

Two things shift the aerial and the mapped outline off the lidar: the outline was
traced by hand, and tall roofs lean in an aerial, more the higher they are, so a ridge
can sit 3 m out when the eave is 1 m out. **Lidar sets positions.** Slide each detail by
the shift at its own height, and say so. Compare the
lidar's flight date with any renovation you read about: if a wing is newer, place it
from the newest aerial and mark it `observed`.

## 4. Write the description

Read [the spec format](references/spec-format.md), then write
`WORK/buildings/NAME/NAME.building.json`.

- Start with volumes only: one rectangle per part of the building with its own
  eave. Get those to fit the lidar before adding a single window.
- Then the parts that make it recognisable: porches, columns, cupola, chimneys,
  dormers, the entrance canopy. Count columns and dormers; a wrong count is the
  first thing a member would notice.
- Then openings, from photographs where you have them. Where no photograph shows a
  side, use the rhythm of a side you can see and mark it `inferred`.
- Every part carries `evidence` and `confidence` (`measured`, `observed` or
  `inferred`). The builder refuses a part without them, so nobody later mistakes a
  guess for a fact.

A dimension in a document and one from lidar should agree within about 0.3 m. When
they don't, find out why before choosing (a ceiling height is not an eave height; a
width may or may not include the porch).

## 5. Build and score

```
python build-building.py WORK/buildings/NAME/NAME.building.json --out WORK/models/NAME.glb \
    --survey WORK/buildings/NAME/survey/survey.json --report WORK/buildings/NAME/fit \
    --views WORK/buildings/NAME/fit/views.png
```

It stops on openings that run off their wall. `fit.png` shows the model against the
lidar: red too high, blue too low, orange a roof the model lacks. Aim for coverage
above 0.95, a median error under 0.05 m and `within30cm` above 0.8. That score lets a
cell match its neighbour, as lidar lands on either side of every edge, so it can hide a
narrow slot: look through the patches it lists, and at `views.png`, which draws the
model from six sides. Spend the effort where players look; rooftop plant nobody can see
is not worth chasing.

The builder also lists where the lidar has roof and the model has none. A straight
run of those is a gap between two volumes or a roof drawn too short: fix it.
Scattered ones beside a wall are trees and shrubs.

## 6. Put it in the engine and compare with the photographs

The GLB is y-up, in metres, with one untextured primitive per material, and its
placement in `asset.extras`. Each material names its surface (siding,
shingle, glass, ...), so shade those your own way.

`export-course.py` copies every model in `WORK/models`, lists it in `course.json` and
marks the plain footprint it replaces. In the engine, rotate the model by `-angleDeg`
about the up axis and place it at `centre` and `datumM`.

Render the views your best photographs were taken from, put the pairs side by side,
and go through: overall proportions, roof slope, column count and spacing, window
rhythm, how dark it is under the porches, and where the walls meet the ground. Fix
the description, never the GLB, and go again. Finish with one view from where a
player stands and one from above.

## Done when

- the fit meets the numbers above, or the report says why it can't
- every side a player can see has been compared with a photograph, or is listed as unseen
- no tree or generic building stands inside the model
- the description's `sources` give a link, a use and the rights for each source
- you have told the user what is measured, what was seen, and what was guessed
