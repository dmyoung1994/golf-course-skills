# What only photographs can tell

Read before writing `details.json` (step 9).

Find views of each hole from the tee, the landing area and beside the green:
the club's own gallery, course tours, dated tournament coverage, architects'
pages. For each one note its date, which hole and which way it looks, and what it
proves. Check that it shows this hole: search results mix courses up.

Link photographs; do not copy them into the data. Reading a depth, a species or a
count from a photograph is fine. Reproducing it is not.

## Worth recording

| Where | Key | Example | Notes |
|---|---|---|---|
| `environment` | `fairwayTurf`, `roughTurf`, `greenTurf` | `"bentgrass"` | Clubs and superintendents publish this; colour alone does not prove it |
| | `roughHeightM`, `fairwayHeightM` | `0.035` | From tournament fact sheets |
| | `trees` | `[{"species": "Pinus taeda", "share": 0.8, "shape": "conical"}]` | Lidar gives only `conical` or `rounded`; this says what those are |
| | `groundCover` | `"pine straw"` | What lies under the trees |
| | `sand` | `"white quartz"` | |
| | `climate` | `"humid subtropical"` | |
| `features` (bunkers) | `depthM`, `face`, `lip` | `1.8`, `"grass"` / `"sand"` / `"revetted"` | Judge depth against a person (1.75 m) or the flagstick (about 2.1 m) |
| `features` (water) | `depthM`, `edge` | `"stone wall"` | Depth is rarely published: leave it out |
| `features` (bridges) | `material`, `name` | `"stone"` | |
| `features` (tees) | `name` | `"Championship"` | |
| `holes` | `name`, `strokeIndex` | | From the scorecard |

`confidence`: `measured` for a published survey or specification, `observed` for
something plainly visible, `inferred` for a judgement from it. Leave a value out
rather than supplying a typical one. An engine can choose its own default, but it
cannot tell your default from a fact.
