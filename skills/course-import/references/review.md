# What to look for

Numbers catch broken data. These are the mistakes that pass the numbers.

## Whole course (`review/course.png`)

- All outlines shifted the same way: wrong CRS or a badly registered image, not a
  bad map. Stop and fix it.
- A hole ending at the wrong green, or crossing another: wrong routes chosen.
- A practice green, short course or neighbour's hole with a hole number.

## Each hole (`draw-course.py --hole N --trees`)

- **Tees:** every pad in the photograph has an outline, and the back one is first.
  New back tees are often missing from the map.
- **Green:** the outline holds the smooth putting surface only, not its collar or
  the approach.
- **Bunkers:** count them in the photograph. A missing one matters more than a
  slightly wrong edge. On courses rebuilt recently, trust the newer photograph.
- **Fairways:** narrow necks survive, and edges touch greens and bunkers where they
  do on the ground. A seam between two mapped pieces is normal.
- **Water:** outline on the waterline. `sloping` in the check means a creek or a
  chain of ponds mapped as one shape: draw it as running water or cut it into level
  steps.

## Bunkers (`review/bunkers-N.png`)

Blue is the map, yellow an accepted trace, red a rejected one, pink sand that is not in
the map. A pink bunker close to a blue one with no sand usually means it was moved:
`--add` the new one and drop the old with `build-course.py --skip-features`.

| You see | Do |
|---|---|
| Yellow bites in where a tree or shadow lies | `--keep-mapped ID` |
| Red follows the sand well, blue does not | the map is out of date; try `--min-overlap 0.7`, then check the others again |
| `check-course.py` says the newest photograph has no sand | look at it: filled in (`build-course.py --skip-features ID`) or shaded (leave it) |
| Less than about 70 % of the outline is still sand in the newest photograph | made smaller since: `reshape` in `changes.json`, and note that the survey's hollow is still in the ground |
| Red is a fragment | shaded in that photograph: add another date to `--images` |
| Every trace slightly too big or small | set the brightness, `--sand NAME=VALUE` |
| Islands of grass missing | below 3 m2, or the photograph is too coarse |
| "joined across shade" in the status | the edge inside the shadow is the map's: check it, or `--use` a date with the sun elsewhere |
| One floor of sand in two pieces, a tree between | `join` in `changes.json` (`apply-changes.py`) |
| A bunker outline round a whole grove | waste sand: broad, shallow, no lip, trees in it. Say so in `details.json` (`"kind": "waste"`), and do not count it with the bunkers |
| Pink, long and even in width | a sand or shell path, not a bunker |

## Trees (`review/trees-NAME.png`)

- Red over clear canopy: `--canopy-below` is too low. Green over turf, straw or a
  car park: too high. Dark mowing stripes can pass for canopy; a photograph from
  another date often settles it.
- Do not raise or lower it to clear an error elsewhere: the right value is the one
  that looks right over the whole course.
- A felled tree standing in a neighbour's shadow stays. That is expected; note it
  after a known storm or clearance.
- Trees planted since the lidar are missing. List any that matter in the notes.
- Positions are the highest point of the crown, within about 2-3 m of the trunk.
- Touching crowns merge in dense woodland: at 5 m apart about half the trees are found, and
  the wood looks open from above. `--fill-canopy` closes it. Those trees have a `status`: their
  height is measured, the single tree is not. Never quote them in a tree count.
- Two dates tell evergreen from broadleaf: a crown green in the leaf-on photograph and bare in the
  leaf-off one drops its leaves. Fair for a stand, a guess for one tree; record it as inferred.
