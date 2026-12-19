# pictures.json

Coordinates are always pixels `[x, y]` of the original image file, from its top left, even where a
`crop` is given. Images are looked up in `WORK` and `WORK/pictures`.

```json
{
  "name": "Example Links",
  "plans": [{
    "image": "hole-1-plan.png", "crop": [100, 40, 700, 980],
    "hole": 1, "name": "First", "par": 4, "lengthM": 380,
    "tee": [400, 900], "bends": [[380, 450]], "green": [450, 120],
    "place": {"tee": [0, 0], "headingDeg": 200}, "widthScale": 0.8,
    "features": [
      {"kind": "greens", "at": [450, 120]},
      {"kind": "fairways", "at": [390, 420]},
      {"kind": "tees", "at": [400, 900], "name": "back"},
      {"kind": "bunkers", "at": [405, 135], "why": "guards the left pin"},
      {"kind": "other", "at": [320, 600]},
      {"kind": "sea", "outline": [[560, 980], [530, 600], [600, 40], [1800, 40], [1800, 980]]}
    ]
  }],
  "views": [{
    "image": "hole-1-tee.png", "hole": 1, "horizon": 300, "camera": {"upM": 3},
    "points": [{"at": [800, 420], "is": "green"}, {"at": [830, 410], "is": "pin"}, {"at": [640, 455], "is": "bunker:1"}],
    "trees": [{"foot": [500, 440], "top": [500, 330], "crown": [440, 560], "species": "Scots pine"}],
    "rocks": [{"foot": [1200, 520], "top": [1200, 470], "across": [1120, 1290]}],
    "features": [{"kind": "sea", "outline": [[980, 1000], [1010, 600], [940, 440], [1500, 300], [1500, 1000]]}],
    "skyline": [[100, 210], [420, 240], [760, 290]], "sun": [1300, 220],
    "colours": {"fairway": [[600, 560, 820, 620]], "sand": [[610, 448, 660, 462]]}
  }]
}
```

## Plans

| Field | Meaning |
|---|---|
| `tee`, `bends`, `green` | the line of play: back tee, landing areas, green centre. A par 4 bends once, a par 5 twice |
| `lengthM` | the hole's length along that line. Yards x 0.9144 |
| `place` | where the hole goes: its back tee in site metres (x east, z south) and the compass bearing of its first shot. `toGreenDeg`, the bearing from tee to green, may be given in place of `headingDeg`. A bearing can be chosen: sunset light comes from the west |
| `bendsAt` | bends in site metres `[x, z]` in place of `bends`, when the plan does not show them. `match-view.py` suggests them. Needs `toGreenDeg` in `place` |
| `widthScale` | pulls everything toward the line of play; greens, tees and bunkers shrink in place |
| `holes` | several holes in one picture: a list of the fields above. They keep their places in it, north up (`upIsDeg` turns it), at one scale: the middle of their `lengthM`, or `metresPerPixel` |

A tee may lie outside the picture, if the plan shows only the green end.

`features` kinds: `greens`, `fairways`, `bunkers`, `tees`, `water`, `sand` (waste areas), `woods`,
`trees` (one crown each), `rocks`, `sea`, `land` (an island), and `other` (a colour to keep out).
Give `at`, a point inside, or your own `outline`. `tolerance` (4 to 45) sets how alike the colour must
be, `smooth` rounds the edge, `scale` resizes a bunker. Any other field is kept in `design.json`.

## Views

| Field | Meaning |
|---|---|
| `horizon` | row of the true horizon: the sea's edge. With hills in the way, leave it out |
| `camera` | `upM` height above the ground (default 4), `fovDeg`, and `at` if not the back tee: any place as in `points`. The solver may move it `looseM` metres (10) to fit; give less if you know the spot |
| `points` | what can be pointed to in both: `green`, `green:front`/`back`/`left`/`right`, `pin`, `bunker:N`, `tee:NAME`, `water:ID`, `{"along": 200, "side": -15}`, or `[x, z]`. `pin` is the foot of the flagstick. `weight` below 1 trusts a point less |
| `trees` | foot, top, and the crown's left and right edge. For a big tree beside the camera, `"frames": true`: its top may lie above the picture (negative). Its place comes from `heightM` (or the tallest of its kind in `planting.mix`), since the ground cannot give it. `"from": "tee:forward"` frames the view from another tee |
| `seaBoxes` | boxes of open sea, clear of surf, rocks and the sun's glare: the share breaking white gives the wind |
| `rocks` | foot at the waterline, top, left and right edge. `"onLand": true` for an outcrop |
| `features` | outlines of `fairways` and `bunkers`, put onto the ground; and of `sea`, `land` (an island) and `water`, put at the water's level (`levelM` for a lake) |
| `colours` | boxes `[x0, y0, x1, y1]` of each surface in even light |

Output files count entries in these lists, not holes: `plan-2.jpg` is the second plan.

Bunker numbers follow their order in `design.json`: plan bunkers first. Points seen nearly edge-on
place well from side to side and badly in depth, so let plans place bunkers where you can.
