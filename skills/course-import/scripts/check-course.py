"""Step 11: check course.json and say what is still unproven.

  check-course.py --work WORK [--card card.json]

card.json is the club's own scorecard: {"pars": [4, 5, ...], "yards": [445, 585, ...]}, back
tees. It is the one test of the routing that does not come from the map itself.
Exits with an error on anything that would break a build; prints open questions otherwise.
"""
import argparse
from collections import Counter

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from course_lib import AREAS, Work, polygon_of, read, route_line, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--card')
a = ap.parse_args()
work = Work(a.work)
c = work.course
F, holes = c['features'], c['holes']
errors, questions = [], []
AREAS = [*AREAS, *(['rocks'] if F.get('rocks') else [])]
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
    if expect and not expect[0] <= h['lengthM'] <= expect[1]:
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
for f in F['bunkers']:
    if f.get('noSandIn'):
        questions.append(f"bunker {f['id']} (hole {f['hole']}): no sand visible in {f['noSandIn']}, the newest photograph. Filled in, or shaded?")
fairway = unary_union([polygon_of(f).buffer(-4) for f in F['fairways']])
stray = sum(fairway.contains(Point(t['x'], t['z'])) for t in c['trees'])
if stray:
    questions.append(f'{stray} trees stand well inside a fairway: felled trees kept on dark turf, or real ones. Look at them')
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
write(work.dir / 'check.json', {'errors': errors, 'openQuestions': questions})
print('ERRORS:' if errors else 'No errors.', *errors, sep='\n  ' if errors else ' ')
print('Open questions:', *questions, sep='\n  ')
raise SystemExit(1 if errors else 0)
