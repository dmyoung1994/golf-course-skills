"""Step 11: check course.json and say what is still unproven.

  check-course.py --work WORK [--card card.json]

Once you have looked into a question, close it in WORK/settled.json: {"words from the question":
"what you found"}. It then leaves the open list, and SOURCES.md carries the answer.

card.json is the club's own scorecard: {"pars": [4, 5, ...], "yards": [445, 585, ...]}, back
tees. It is the one test of the routing that does not come from the map itself.
Exits with an error on anything that would break a build; prints open questions otherwise.
"""
import argparse
from collections import Counter

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from course_lib import AREAS, DRESSING, Terrain, Work, polygon_of, read, route_line, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--card')
a = ap.parse_args()
work = Work(a.work)
c = work.course
F, holes = c['features'], c['holes']
errors, questions = [], []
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
in_way = []
for h in holes:                                           # a trunk on the line of play, short of the green
    line = route_line(h)
    in_way += [f"{t['id']} at {t['x']:.1f},{t['z']:.1f} (hole {h['number']}, {line.project(Point(t['x'], t['z'])):.0f} m out, {t['heightM']:.0f} m tall)" for t in c['trees']
               if line.distance(Point(t['x'], t['z'])) < 7 and 5 < line.project(Point(t['x'], t['z'])) < line.length - 15 and not fairway.contains(Point(t['x'], t['z']))]
if in_way:
    questions.append(f"{len(in_way)} trees stand on the line of play: felled since the survey, or shade taken for canopy? find-trees.py --drop=X,Z removes one: {', '.join(in_way[:20])}" + (' ...' if len(in_way) > 20 else ''))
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
