---
name: concept-to-course
description: Rebuild the golf course shown in a picture as engine-neutral data - hole outlines, shaped ground, greens, bunkers, coast, water, rocks and trees in metres - and check it against the picture from the same camera. Made for AI-generated concept art (a poster, plan views, tee views) and works for paintings, sketches and dimensioned plans of invented courses. Use whenever someone has an image of a golf hole or course and wants it built, or describes a dream course in words ("make me a links on a cliff at sunset") - the words become pictures first, and the pictures become the course. Also use to fix a built course that does not look like its concept. Not for real courses by name; that is course-import.
---

# Concept to course

The picture is the design. **Do not invent a course from words**: language models lay out dull,
samey, implausible golf when they imagine it, while an image model draws landforms, bunkering and
drama that hang together. Your job is to measure the picture, build what it shows, stand where it
was taken, and keep correcting until the two agree.

You write two files in the work folder, and scripts do the rest:

- `pictures.json`: where things are in each picture, in pixels
- `design.json`: the course in metres. The scripts fill most of it from the pictures

`pip install -r requirements.txt` (beside this file). Run from this skill's `scripts` folder. It
uses the [course-import](../course-import/SKILL.md) skill's scripts, so keep the two folders side
by side. `WORK` is a new folder; put the images in `WORK/pictures`.

Worked example, with its pictures: `examples/pacific-headlands` in the repository.

## 1. Get pictures worth building from

A course needs, for each hole, a **plan view** (gives outlines, routing, bunker count and shape)
and a **tee view** (gives landform, heights, carries, trees, light), with par and yardage for
scale. If the person has only words, generate the pictures with an image tool if you have one, or
give them the prompts from [asking for pictures](references/asking-for-pictures.md) to run, and
wait. With only one of the two views, go on, and say what you had to guess.

Look at every picture at full size before measuring. Write down, per hole: the landform, where
the water is, which way play bends, how many bunkers and where, what stands on the skyline, what
is planted where, and what the hole asks of the player. Where pictures of the same hole disagree,
the tee view decides what it looks like and the plan decides what it omits. Note each conflict.

Concepts must be original. If the picture copies a famous hole, say so before building.

## 2. Trace the plans

```
python trace-plan.py --work WORK --look plan.png --crop x0,y0,x1,y1     # enlarged, with a pixel grid
python trace-plan.py --work WORK                                        # trace everything listed
```

**First check that the plan and the tee view agree on which way play runs.** Take the bunkers the tee
view shows left, right and behind, and turn the plan until they sit the same way. Image models often
draw a plan whose natural "bottom to top" is not the tee view's line.

Read coordinates off the gridded picture into `pictures.json`
([every field](references/pictures-format.md)): tee, bends, green, length in metres, and one point
inside each green, fairway, tee, bunker, lake and wood, plus a few points of plain turf marked
`other`, without which a green tends to spill over its surround. The script finds the edges. Coasts are easier to outline by hand. If the plan leaves the tee off, say where it would be
on the same pixel grid, outside the picture if need be: `lengthM` sets the scale.

**Look at `review/plan-N.jpg`.** Each traced edge should lie on the picture's edge. Expect one or
two misses in a small inset: give those an `outline`. Count the bunkers against the picture.

Then read the printed sizes. A green is 400 to 900 m², a fairway 25 to 45 m wide. Drawn plans are
often too fat for their length; `widthScale` corrects that and keeps the shapes.

## 3. Make the land

```
python make-land.py --work WORK
```

Add `land` to `design.json` ([format](references/design-format.md)): the style of country, the
coast, the hills and valleys, and `spots`, heights you can read from the picture. Work from what
must be true: a tee that looks down on its green is above it; sea cliffs have a height; a lake is
the low point. Say where the sea is by the light: a sun setting over water puts the sea in the
west. Look at `review/land.png`.

## 4. Build

```
python build-design.py --work WORK
```

Three seconds, from the untouched land each time. It cuts tees, greens, bunkers and water into the
ground, and adds paths, trees, scrub and bare rock. Read its warnings.

Every later fix goes round the same loop, about eight seconds in all, so chain it, and change several
things between runs. With `--keep` on the third command, run it twice: what a view gives (sun, camera,
shore, trees) reaches the course only when it is built again.
`python make-land.py --work WORK && python build-design.py --work WORK && python match-view.py --work WORK && python check-design.py --work WORK`

## 5. Stand where the picture was taken

```
python match-view.py --work WORK            # measure
python match-view.py --work WORK --keep     # also take what the picture shows into design.json
```

Name three or more things in each tee view (green, pin, a bunker) and the horizon. The script works
out the camera, draws the course from it beside the picture, and lists what is off in metres:
"move it left 6 m", "raise the ground at the camera by 9 m". Then:

1. **Heights first.** Fix `spots` until the camera stands at eye height and the points fall within
   about 2% of the picture's width. Two points on one shelf pulling opposite ways mean it should tilt;
   under 1% there is nothing left to chase. Nothing else measured in the view is right before that.
2. **Then take from the view what the plan did not show**: mark shorelines, lakes, trees (the ones
   framing the picture too), rocks, boxes of open sea, and any bunkers or fairway the plan lacks or gets wrong, and run with `--keep`. Rebuild and run it
   once more, since the ground under them has changed. Trust a plan over a view for widths: from a
   tee, a few pixels can be 50 metres of depth.
3. **Look at `review/match-N.jpg`**, and compare the list you wrote in step 1 item by item: skyline,
   shoreline, the fairway's bend, bunkers, tree masses, gaps. Fix the biggest difference, rebuild,
   look again. `--no-trees` shows what the solid tree shapes hide, and `--pixel X,Y` says where a spot in the
   picture lies on the hole. Stop when what differs is something the ground cannot hold or a thing you can name.

**What fills the picture must show from the tee.** The points can all land and the hole still miss: if a
third of the art is sea and the preview shows grass, the sea is in the data but behind a shelf of land.
Bring the shoreline in to 10 or 15 m from the tee (`coast.sea`), step forward tees down, and lower any
ground between the tee and the water (`spots`). Look once more through a 55 degree lens if the solved one is long:
a long lens looks straight over water at the foot of a cliff.

Image models squeeze distance: a 410 yard hole is often drawn as if it were 150. The script reports
by how much. **Keep the yardage**, match directions, order and proportions, and accept that the
tee in front of the camera will not line up. A big tree
beside the camera gets `"frames": true`, so it is placed by its known height, clear of the tee.

If `--keep` brought in a fairway that leaves the line of play, the script prints the `bendsAt` and
`place` to put in `pictures.json` so that it follows. Use them, trace, build, and `--keep` again.

## 6. See that it plays

```
python check-design.py --work WORK
python draw-design.py --work WORK --holes 1-18
```

Pictures do not care whether a hole can be played. Fix every PROBLEM; read each LOOK and either fix
it or say why it is meant. Change the least that cures it, in a way the picture would not notice:
widen a landing area, flatten a shelf, nudge a tee. [What good golf needs](references/playing-well.md).

## 7. Hand over

```
python ../../course-import/scripts/check-course.py --work WORK
python ../../course-import/scripts/export-course.py --work WORK --out DIR     # Unity: add --raw 2049
```

The package is the same as for a real course
([format](../course-import/references/course-format.md)). Tell the person, beside
the match pictures: what the pictures decided, what you guessed, and what still differs. A height
field cannot hold overhangs, sea arches or undercut lips; `rocks` lists stacks and outcrops, `cliffs` the bare
steep ground and `scrub` the drifts of shrubs, so the engine can dress them. Sun, skyline, surface colours and each picture's camera are in
`environment`.
