# golf-course-skills

Skills for AI coding agents that turn a golf course into **data any engine can use**:
a real course from its name, or an invented one from a picture.

![Augusta National drawn from the exported files alone: fairways, greens, bunkers, water, woods, paths and buildings over the measured ground](docs/augusta-preview.jpg)

*Augusta National, drawn from the exported files alone.*

| Skill | You say | You get |
|---|---|---|
| [course-import](skills/course-import/SKILL.md) | "Get me Augusta National as data for my engine" | holes, tees, greens with pins, fairways, bunkers traced to the sand, water levels, streams, cart paths, bridges, roads, every tree with its height and crown, buildings with heights, and bare-earth ground |
| [concept-to-course](skills/concept-to-course/SKILL.md) | "Build the course in this AI concept art" | the same data for a course that exists only in a picture: outlines traced from its plans, ground shaped to its views, coast, water, rocks and trees, checked from the picture's own camera |
| [clubhouse-builder](skills/clubhouse-builder/SKILL.md) | "Now model the clubhouse" | a GLB measured against lidar, with the evidence for every part |

There is no renderer here and no dependency on an engine. Unity, Unreal, Godot,
three.js, your own: the data stops just before drawing.

## What comes out

```
course.json          everything in one file, in metres
elevation.tif        bare-earth heights, georeferenced
heightmap.png        the same, 16-bit, over the playable area
surfaces.png         which surface is on top, cell by cell
layers/*.geojson     every feature in longitude and latitude
models/*.glb         buildings modelled one by one
preview.jpg          the picture above, for your course
SOURCES.md           what came from where, its date and licence, and what is not known
```

Every field, and the axis conversion for common engines:
[course format](skills/course-import/references/course-format.md).

## What to expect

The same data over the aerial photographs it was checked against:

![The outlines over public aerial photographs](docs/augusta-overlay.jpg)

Augusta National, from its name alone: 18 holes, 33 tee pads, 18 greens and
44 bunkers on the course (35 traced to photographed sand, the rest kept as mapped
because trees or shade hide them), 13,795 trees and 919 buildings on and around it, and 1 m ground. Bethpage Black, one of
five courses on its property: 18 holes matching the card, and 77 bunkers, 61 of them
traced, including three that the map did not have. Downloads take a few minutes, and the rest under a minute.

Good data needs a well-mapped course in OpenStreetMap, plus public aerials,
elevation and lidar. In the United States the scripts find all of them. Elsewhere you
supply the national survey's files ([where to look](skills/course-import/references/sources.md)).

It will not tell you what public sources cannot: bunker and water depths, species,
turf types and fine green contours. Those fields stay empty, with the reason, until
someone adds them with evidence.

Courses get rebuilt, and surveys are years old. What changed goes in a small dated file, each entry with its
evidence, which is laid over the traced course, so a rerun loses nothing.

## From a picture

Have an image model draw the course, then hand the pictures to an agent with
concept-to-course. The image brings the imagination; the skill measures it. It traces each
hole's plan into metres, works out where the tee view was "taken" from, draws the built course
from the same spot, and says what is off and by how much: "raise the tee 9 m", "move the bunker
left 6 m". The agent corrects and looks again until they agree.

![Left, AI concept art for three holes. Right, the same holes in a game engine](docs/concept-to-engine.jpg)

*Left: AI concept art. Right: the skill's own output for it, loaded into our game engine and seen from the
tees (hole 1 from its forward tee), with a wider lens and for holes 1 and 2 a slightly higher camera. Holes,
greens, bunkers, shoreline, ground, paths, the trees that frame each view, and where scrub and bare cliff
belong come from the data, as do the wind and wave height. The grass, the rock and plant models, the water and
the light are the engine's. The pictures and the design are in
[examples/pacific-headlands](examples/pacific-headlands/README.md).*

It asks for pictures rather than laying a course out from words, because language models are poor at
imagining golf holes and good at measuring them. The skill includes
[prompts](skills/concept-to-course/references/asking-for-pictures.md) for pictures that can be measured.
What it cannot take from a picture: overhangs and sea arches, and true distances, which image
models squeeze; it keeps the stated yardage instead.

## Install

Python 3.11 or newer:

```bash
pip install -r requirements.txt
```

- **Claude Code:** add this repository as a plugin marketplace with
  `/plugin marketplace add PATH_OR_REPO`, then
  `/plugin install golf-course-skills@golf-course-skills`.
- **Any agent that reads `SKILL.md` files:** copy the folders in `skills/` into its
  skills folder. Each carries its own scripts and requirements.
- **No agent:** the scripts are ordinary command-line tools. Follow the steps in
  [course-import](skills/course-import/SKILL.md) yourself.

Check the install, offline:

```bash
python -m unittest discover tests
```

## Licences

The code is [MIT](LICENSE). **The data you make from a real course is not**: outlines from OpenStreetMap
are under the [ODbL](https://opendatacommons.org/licenses/odbl/1-0/), which asks you to
credit "OpenStreetMap contributors" and to share databases derived from it under the
same licence. USGS and USDA data are public domain. `SOURCES.md` in each export lists them.

Course and club names belong to their owners. This project is not connected with
Augusta National or any other club. If you publish a game, check what you may call a
course. The Augusta pictures are drawn from USDA NAIP aerials (public domain) and map data
© OpenStreetMap contributors. The Pacific Headlands art is
AI-generated, for a course that does not exist.
