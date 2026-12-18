# golf-course-skills

Two skills for AI coding agents that turn a **real golf course into data any engine
can use**, starting from its name.

![Augusta National drawn from the exported files alone: fairways, greens, bunkers, water, woods, paths and buildings over the measured ground](docs/augusta-preview.jpg)

*Augusta National, drawn from the exported files alone.*

| Skill | You say | You get |
|---|---|---|
| [course-import](skills/course-import/SKILL.md) | "Get me Augusta National as data for my engine" | holes, tees, greens with pins, fairways, bunkers traced to the sand, water levels, streams, cart paths, bridges, roads, every tree with its height and crown, buildings with heights, and bare-earth ground |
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

The code is [MIT](LICENSE). **The data you make is not**: outlines from OpenStreetMap
are under the [ODbL](https://opendatacommons.org/licenses/odbl/1-0/), which asks you to
credit "OpenStreetMap contributors" and to share databases derived from it under the
same licence. USGS and USDA data are public domain. `SOURCES.md` in each export lists them.

Course and club names belong to their owners. This project is not connected with
Augusta National or any other club. If you publish a game, check what you may call a
course. The pictures above are drawn from USDA NAIP aerials (public domain) and map data
© OpenStreetMap contributors.
