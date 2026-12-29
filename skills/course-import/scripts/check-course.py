"""Step 11: check course.json and say what is still unproven.

  check-course.py --work WORK [--card card.json]

Once you have looked into a question, close it in WORK/settled.json: {"words from the question":
"what you found"}. It then leaves the open list, and SOURCES.md carries the answer.

card.json is the club's own scorecard: {"pars": [4, 5, ...], "yards": [445, 585, ...]}, back
tees. It is the one test of the routing that does not come from the map itself.
It also looks for what people otherwise find one by one in pictures: sand reaching into water, trees
in water or on paths, two on one spot, crowns across the tee shot, a fairway that breaks off, scraps
of outline, and shapes far from their own hole (offsets from a tee taken for site metres).
Put each kind right by its rule, not spot by spot, and run this before drawing anything.
Exits with an error on anything that would break a build; prints open questions otherwise.
"""
import argparse
from collections import Counter

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

from course_lib import AREAS, DRESSING, LINES, Terrain, Work, geometry_of, polygon_of, read, route_line, tree_mark, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--card')
a = ap.parse_args()
work = Work(a.work)
c = work.course
F, holes = c['features'], c['holes']
errors, questions = [], []
at = lambda p: f'{p.x:.0f},{p.y:.0f}'
some = lambda found: ', '.join(found[:12]) + (' ...' if len(found) > 12 else '')
AREAS = [*AREAS, *(k for k in DRESSING if F.get(k))]
b = c['bounds']
bounds = box(b['minX'], b['minZ'], b['maxX'], b['maxZ'])
by = {f['id']: f for k in AREAS for f in F[k]}
for k in AREAS:
    for f in F[k]:
        s = Polygon(f['outline'], f.get('inner', []))
        if len(f['outline']) < 3 or not s.is_valid:
            errors.append(f"{k} {f['id']}: outline crosses itself")
        if k in ('tees', 'greens', 'bunkers') and not bounds.contains(s):
            errors.append(f"{k} {f['id']}: outside the course bounds")
    repeated = [i for i, q in Counter(f['id'] for f in F[k]).items() if q > 1]
    if repeated:
        errors.append(f'{k}: repeated IDs {repeated[:3]}')
for h in holes:
    n = h['number']
    if not h['green']:
        errors.append(f'hole {n}: no green')
    if not h['par']:
        errors.append(f'hole {n}: no par')
    if not h['tees']:
        questions.append(f'hole {n}: no mapped tee; the route start stands in for one')
    expect = {3: (60, 260), 4: (200, 480), 5: (380, 660)}.get(h['par'])
    if expect and not a.card and not expect[0] <= h['lengthM'] <= expect[1]:
        questions.append(f"hole {n}: {h['lengthM']:.0f} m is unusual for a par {h['par']}")
    if h['green'] and not polygon_of(by[h['green']]).buffer(.01).contains(Point(by[h['green']]['pin'][:2])):
        errors.append(f'hole {n}: pin is off the green')
    gap = route_line(h)
    if h['green'] and Polygon(by[h['green']]['outline']).distance(Point(gap.coords[-1])) > 5:
        questions.append(f'hole {n}: the route stops short of the green')
if a.card:
    card = read(a.card)
    for k, h in enumerate(holes):
        if card.get('pars') and card['pars'][k] != h['par']:
            errors.append(f"hole {h['number']}: par {h['par']}, card says {card['pars'][k]}")
        if card.get('yards'):
            mine = h['lengthM'] / .9144
            if abs(mine - card['yards'][k]) > max(20, .06 * card['yards'][k]):
                questions.append(f"hole {h['number']}: {mine:.0f} yd, card says {card['yards'][k]}")
elif c.get('kind') != 'designed':
    questions.append('pars and lengths not compared with a scorecard (--card)')
mown = unary_union([polygon_of(f) for k in ('tees', 'greens') for f in F[k]])
on = [t['id'] for t in c['trees'] if mown.contains(Point(t['x'], t['z']))]
if on:
    errors.append(f'{len(on)} trees stand on a green or tee: {on[:3]}')
for f in F['greens']:
    if f['areaM2'] > 3000:
        questions.append(f"green {f['id']} covers {f['areaM2']:.0f} m2: probably mislabelled in the map (build-course.py --skip-features)")
if (work.dir / 'before-changes.json').exists():           # an earlier step run again puts the old shapes back
    laid = read(work.dir / 'before-changes.json')
    now = {f['id']: geometry_of(f) for items in (*(F[k] for k in (*AREAS, *LINES)), c['buildings']) for f in items}
    lost = [i for i, was in laid['features'].items() if now.get(i) != was['after']] + [i for i, shape in laid['added'].items() if now.get(i) != shape]
    lost += ['the trees'] if laid['trees'] and tree_mark(c['trees']) != laid['trees']['after'] else []
    if lost:
        errors.append(f'changes since the survey are no longer in the course: run apply-changes.py again ({some(lost)})')
elif (work.dir / 'changes.json').exists():
    errors.append('changes.json has not been laid over the course: run apply-changes.py')
elif c.get('kind') != 'designed':
    questions.append('was the course rebuilt after the aerials and lidar? If so write it down (apply-changes.py); if not, settle this')
terrain = Terrain(work)
for f in F['tees']:                                       # a tee is built flat: one that is not was made after the survey
    s = polygon_of(f).buffer(-1)
    z = terrain.inside(s) if not s.is_empty else []
    if len(z) > 8 and np.percentile(z, 95) - np.percentile(z, 5) > 1 and c.get('kind') != 'designed':
        questions.append(f"tee {f['id']} (hole {f['hole']}): the ground under it varies by {np.percentile(z, 95) - np.percentile(z, 5):.1f} m. Built since the survey? Level it when you load it")
for f in F['bunkers']:
    if f.get('noSandIn'):
        questions.append(f"bunker {f['id']} (hole {f['hole']}): no sand visible in {f['noSandIn']}, the newest photograph traced. Filled in, or shaded?")
fairway = unary_union([polygon_of(f).buffer(-4) for f in F['fairways']])
stray = [f"{t['id']} at {t['x']:.0f},{t['z']:.0f}" for t in c['trees'] if fairway.contains(Point(t['x'], t['z']))]
if stray:
    questions.append(f"{len(stray)} trees stand well inside a fairway: felled trees kept on dark turf, or real ones. Look at them: {', '.join(stray[:20])}" + (' ...' if len(stray) > 20 else ''))
shapes = {k: [(f, polygon_of(f)) for f in F[k]] for k in AREAS}
lines = {h['number']: route_line(h) for h in holes}
for k in ('tees', 'greens', 'fairways', 'bunkers', 'water'):
    for f, s in shapes[k]:
        if f.get('hole') in lines and s.distance(lines[f['hole']]) > 120:
            errors.append(f"{k} {f['id']}: {s.distance(lines[f['hole']]):.0f} m from hole {f['hole']}. Offsets from a tee taken for site metres?")
wet = [f"{f['id']} at {at(both.representative_point())} ({both.area:.0f} m2)" for f, s in shapes['bunkers'] for _, w in shapes['water'] for both in [s.intersection(w)] if both.area > 5]
if wet:
    questions.append(f'{len(wet)} bunkers reach into water: cut the sand back to the shore, or correct the shore: {some(wet)}')
dry = [('water', s) for _, s in shapes['water']] + [('bunkers', s) for f, s in shapes['bunkers'] if f.get('kind') != 'waste'] + [('paths and roads', LineString(f['line']).buffer(f['widthM'] / 2)) for k in ('cartPaths', 'roads') for f in F[k]]
bridges = unary_union([s for _, s in shapes['bridges']])
trunks, rooted = STRtree([Point(t['x'], t['z']) for t in c['trees']]), {}
for what, s in dry:
    for k in trunks.query(s.buffer(-.4), predicate='contains'):
        rooted.setdefault(what, {})[f"{c['trees'][k]['id']} at {at(trunks.geometries[k])}"] = 1
for what, found in rooted.items():
    questions.append(f'{len(found)} trees stand in {what}. The top of a leaning or wide crown can hang over it: set the trunk beside it when you load it, or drop those that are gone: {some(list(found))}')
twice = [f"{c['trees'][i]['id']} and {c['trees'][j]['id']}" for i, j in zip(*trunks.query(trunks.geometries, predicate='dwithin', distance=.3)) if i < j]
if twice:
    errors.append(f'{len(twice)} pairs of trees stand on one spot: {some(twice)}')
for h in holes:
    line = lines[h['number']]
    if (h['par'] or 0) >= 4:                              # sand or water may cross; rough for this long is a missing piece
        ground = [s for k in ('fairways', 'bunkers', 'water') for _, s in shapes[k] if s.distance(line) < 6]
        green = polygon_of(by[h['green']]) if h['green'] else line.interpolate(line.length)
        gap = longest = 0
        for d in range(int(line.length / 2), int(line.length)):
            q = line.interpolate(d)
            gap = 0 if green.distance(q) < 14 or any(s.distance(q) < 6 for s in ground) else gap + 1
            if gap > longest:
                longest, last = gap, q
        if longest >= 25:
            questions.append(f"hole {h['number']}: no fairway for {longest} m, up to {green.distance(last):.0f} m from the green. A piece missing from the map, or really rough?")
for k, least in (('fairways', 150), ('rough', 60), ('greens', 60), ('forestFloor', 25), ('bunkers', 5), ('sand', 5)):
    scraps = [f"{f['id']} ({s.area:.0f} m2)" for f, s in shapes[k] if s.area < least]
    if scraps:
        questions.append(f'{len(scraps)} {k} are too small to be real: leave them out (build-course.py --skip-features) or join them to their neighbour: {some(scraps)}')
in_way = []
for h in holes:                                           # a trunk on the line of play, short of the green
    line = route_line(h)
    in_way += [f"{t['id']} at {t['x']:.1f},{t['z']:.1f} (hole {h['number']}, {line.project(Point(t['x'], t['z'])):.0f} m out, {t['heightM']:.0f} m tall)" for t in c['trees']
               if line.distance(Point(t['x'], t['z'])) < 7 and 5 < line.project(Point(t['x'], t['z'])) < line.length - 15 and not fairway.contains(Point(t['x'], t['z']))]
if in_way:
    questions.append(f"{len(in_way)} trees stand on the line of play: felled since the survey, or shade taken for canopy? find-trees.py --drop=X,Z removes one: {', '.join(in_way[:20])}" + (' ...' if len(in_way) > 20 else ''))
across = []
for h in holes:                                           # a crown the drive would fly into: 1.2 m up at the tee, climbing 1 in 6
    line = lines[h['number']]
    lane = LineString([line.interpolate(d) for d in range(3, max(5, int(min(130, line.length - 15))), 3)])
    tee = h['route'][0][2] if len(h['route'][0]) > 2 else 0
    for k in trunks.query(lane, predicate='dwithin', distance=15):
        t, p = c['trees'][k], trunks.geometries[k]
        out, r = line.project(p), t['crownRadiusM']
        base = tee if t.get('groundM') is None else t['groundM']
        if out > 3 and 7 <= p.distance(line) and p.distance(lane) < r + 1.5 and base + t['heightM'] > tee + 1.2 + .17 * max(0, out - r):
            across.append(f"{t['id']} at {at(p)} (hole {h['number']}, {out:.0f} m out, {t['heightM']:.0f} m tall)")
if across:
    questions.append(f'{len(across)} crowns reach across the tee shot within 130 m of the back tee. Wide crowns are drawn round; on the ground the lane is open. Narrow or shift them when you load them: {some(across)}')
if not c['trees']:
    questions.append('no trees')
elif c.get('kind') != 'designed' and not c['sources']['trees'].get('checkedAgainst'):
    questions.append('trees not checked against a newer aerial; felled ones may remain')
untraced = [f['id'] for f in F['bunkers'] if f['status'].startswith('mapped')]
if untraced:
    questions.append(f"{len(untraced)} of {len(F['bunkers'])} bunkers keep the mapped outline (no aerial trace agreed)")
for k, what in (('bunkers', 'bunkers'), ('water', 'water bodies')):
    n = sum(f.get('depthM') is None for f in F[k])
    if n:
        questions.append(f'{n} {what} have no depth: no public survey gives it')
for f in F['water']:
    if f.get('sloping'):
        questions.append(f"water {f['id']} falls from {f['sloping'][1]} to {f['sloping'][0]} m: draw it as moving water or in steps")
guessed = sum(f['heightStatus'].startswith('guessed') for f in c['buildings'])
if guessed:
    questions.append(f'{guessed} building heights are guesses')
for key, s in c['sources'].items():
    if not s.get('licence'):
        errors.append(f'source "{key}" has no licence recorded')
answers = read(work.dir / 'settled.json') if (work.dir / 'settled.json').exists() else {}
settled = [f'{q} - {answers[k]}' for q in questions for k in answers if k in q]
unused = [k for k in answers if not any(k in q for q in questions)]
questions = [q for q in questions if not any(k in q for k in answers)]
write(work.dir / 'check.json', {'errors': errors, 'openQuestions': questions, 'settled': settled})
print('ERRORS:' if errors else 'No errors.', *errors, sep='\n  ' if errors else ' ')
print('Open questions:', *questions, sep='\n  ')
if settled:
    print('Settled:', *settled, sep='\n  ')
if unused:
    print('settled.json answers nothing still asked:', unused)
raise SystemExit(1 if errors else 0)
