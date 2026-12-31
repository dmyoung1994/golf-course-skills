---
name: course-import
description: Turn any real golf course into engine-neutral data from its name alone - holes, tees, greens, fairways, bunkers, water, cart paths, every lidar-measured tree, buildings and bare-earth elevation, in one course.json plus GeoJSON, GeoTIFF and heightmap files that any game engine, simulator, GIS or web map can load. Use whenever someone asks to build, rebuild, recreate, map, import or get data for a real course or club ("rebuild Augusta National", "get me the geometry for Bethpage Black", "I want my home course in Unity"), wants green, bunker or tree positions for a named course, or asks to re-trace or correct a course made this way, even if they never say "import". Not for invented courses, scorecards alone, or tee times.
---

# Course import

You are given a course name. You return a folder of data that describes the real
place: where everything is, how high it is, where each fact came from, and what
nobody knows. Nothing here renders anything, so the result works in any engine.

Do the reviewing yourself. The scripts measure; you look at the pictures they
draw and decide. Ask the user only which course they mean, if two match.

## Setup

Python 3.11 or newer: `pip install -r requirements.txt` (beside this file).
Run the scripts from this skill's `scripts` folder. `WORK` is one folder per
course, outside any repository. Every script takes `--work WORK`, reads and
writes fixed names inside it, and explains itself with `--help`.

Sources outside the United States, and how to choose between sources anywhere:
[sources](references/sources.md). Read it before step 2.

## Steps

**Taking over a folder someone else started?** The work is in `course.json` (absent: step 3
is next) and `review/` (a missing sheet means that step has not run). Run
`python get-imagery.py --work WORK --check` before anything else: it corrects dates and pixel
sizes that disagree with the files, which would mislead every step that asks for the newest.

**1. Find the course.** Check the address before pinning; clubs share names. One
property can hold several courses: search for the club, resort or park.
```
python find-course.py search --work WORK --name "CLUB" --location "TOWN, REGION"
python find-course.py pin --work WORK --candidate ID
```

**2. Get the sources.** Independent of each other: after elevation, run the rest side by side.
```
python get-elevation.py --work WORK --list      # then --source ... --vertical ... --label ... --collected ...
python get-map.py --work WORK
python get-imagery.py --work WORK --list        # then --items ID,ID --name 2023oct, once per date you need
python get-lidar.py --work WORK --list          # then --survey NAME --collected DATES
```
Get at least two aerial dates: **one that shows open sand, and the newest one**
for checking which trees still stand. They are often different, because a
summer-closure or winter flight shows covered bunkers or bare trees. Look at
each `imagery/NAME.jpg`.

**3. Assemble.**
```
python build-course.py --work WORK
python draw-course.py --work WORK
```
If the property holds more than one course the script lists every route and
stops. Choose with `--course TEXT` (or `--named-holes`, `--skip-holes`), name the
result with `--title`, and add `--only-this-course` unless the user wants the others'
greens and bunkers too. That drops mown ground and sand only: the others' paths, ponds and
woods stay as scenery, and so do practice greens and the range, with `hole: null`. `--skip-features ID,ID`
removes any you don't want. Compare pars and yards with the club's scorecard now: a wrong routing spoils
everything after it. Read `review/course.png` as well.

**4. Trace the bunkers** to the photographed sand.
```
python trace-bunkers.py --work WORK --images BEST_SAND,SECOND
```
Leave out any date that shows covered or snowed-over bunkers, even the newest. Read every `review/bunkers-N.png`. Yellow should follow the sand. Where it cuts
round a tree or its shadow, rerun with `--use ID=SECOND` if that date shows the whole edge,
or `--keep-mapped ID,ID`. Decide on all of them, then rerun once. Pink is sand the map
does not have: pass the real bunkers to `--add ID,ID`.

**5. Clean the fairway edges.** `python clean-fairways.py --work WORK`

**6. Buildings, then 7. trees.** In that order: the footprints keep roofs out of the trees.
```
python add-buildings.py --work WORK
python find-trees.py --work WORK --still-standing NEWEST,OTHER
```
Read `review/trees-NAME.png`: red circles should sit on bare ground, green on
canopy. Pale trees circled red? Raise `--canopy-below` by 10 from the value it printed until
most turn green; stop, or step back, when circles on bare turf turn green too. Tall crowns
lean a few metres off their circles. Take out single trees you can see are gone with `--drop=X,Z`,
repeated. Woods full of holes between the crowns: `--fill-canopy` adds trees marked as inferred.
Houses missing from the map: `add-buildings.py --footprints` ([sources](references/sources.md)).

**Younger than its surveys?** Read [that part](references/sources.md#a-course-younger-than-its-surveys) before using their ground.
**Rebuilt since those surveys?** List each change in `WORK/changes.json`, dated, with its evidence, seen or
judged, and lay it over the trace: `python apply-changes.py --work WORK` (`--help` has the
format). Never trace a photograph taken during the works.

**8. Ground beds under the trees**, only if photographs show them (pine straw,
bark, leaf litter): `python add-forest-floor.py --work WORK --cover "pine straw"`

**9. What the sky cannot show.** Bunker depths and faces, turf, tree species,
water depth. Read [photographs](references/photographs.md), write
`WORK/details.json`, then `python apply-details.py --work WORK --details WORK/details.json`.
For the clubhouse, and any building players would recognise, use the
[clubhouse-builder](../clubhouse-builder/SKILL.md) skill if it is installed.

**10. Distant land** for the horizon, if wanted: `python get-surroundings.py --work WORK`

**11. Check.** `python check-course.py --work WORK --card card.json`
Fix every error, and look into the open questions, each kind by one rule; close the ones you can in
`settled.json` (`check-course.py --help`). Then go round the course with
`python draw-course.py --work WORK --holes --trees` (six to a sheet; `--hole N` for one) and the list in
[review](references/review.md).

**12. Export.** `python export-course.py --work WORK --out OUT`. For Unity or another
engine with square terrains add `--raw 2049`, which also prints the import settings.
The files and every field: [course format](references/course-format.md).

To correct something, rerun its step: each one starts from the mapped original,
so nothing degrades. After steps 4 to 7 rerun `apply-changes.py` if there is a `changes.json`; after a
change to the trees rerun step 8, after step 6 rerun step 9, and always finish with 11 and 12. After
`build-course.py --rebuild`, run everything from step 4 again.

## Working cheaply

- One fresh helper per stage, if you can. Files are the hand-over: give it the folder and the step.
- Run `check-course.py` before looking at any picture.
- Contact sheets first; full size only for what they leave open.
- Collect all corrections, then rerun each step once.
- Look at a photograph once, and write down what it shows, with link and date.

## Rules

- **Keep the detail.** Outlines have no point limit. Never thin one to suit an
  engine; whoever loads it can do that.
- **Never fill a gap with a plausible value.** Unknown is `null` with a status
  saying why. Aerials cannot give bunker depth, species or turf type; a public
  elevation model cannot give putting-green contours finer than its grid.
- **Say which date each thing is from.** Ground, trees and sand usually come from
  different years. Where the course was rebuilt in between, say so in the notes.
- **If the user rules out a source**, such as web photographs, do the step with what is left
  (an aerial can be the evidence in `details.json`), or skip it and say what stays unknown.
- **Credit the sources.** Map outlines are OpenStreetMap data under the ODbL.
  `SOURCES.md` carries the notice; keep it with the data.

## Done when

- `check-course.py` reports no errors, and pars and yards agree with the card
- you have looked at every bunker sheet, the tree review and every hole
- `SOURCES.md` covers every source, plus your own notes (`--notes`) on what changed
  since the surveys
- you have told the user what is measured, what is mapped, what is inferred, and
  what is missing
