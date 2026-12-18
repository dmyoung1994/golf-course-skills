"""Step 5: take the digitising wobble out of mown edges, within hard limits.

  clean-fairways.py --work WORK [--sigma-m 2] [--max-shift-m 2.5] [--skip ID,ID]

Smooths each fairway's outer edge, then keeps the result only if no point moved more than
--max-shift-m, the area changed under 3%, every narrow neck survived, and no contact with a
green, bunker or pond opened or closed. Otherwise the mapped edge stays. Islands are untouched.
"""
import argparse
from collections import Counter

from shapely.geometry import Polygon

from course_lib import Work, ring_of
from outline_smoothing import clean_outline

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--sigma-m', type=float, default=2)
ap.add_argument('--max-shift-m', type=float, default=2.5)
ap.add_argument('--skip', default='')
a = ap.parse_args()
work = Work(a.work)
course = work.course
F = course['features']
skip = set(filter(None, a.skip.split(',')))
fixed = [(f['id'], Polygon(f['outline']).buffer(0)) for k in ('greens', 'bunkers', 'water', 'tees') for f in F[k]]
before_all = {f['id']: Polygon(f.get('mapped', {}).get('outline', f['outline'])).buffer(0) for f in F['fairways']}
outcome = Counter()
for f in F['fairways']:
    f.setdefault('mapped', {'outline': f['outline']})
    source = f['mapped']['outline']
    f['outline'] = source
    if f['id'] in skip:
        f['edge'] = 'mapped (kept on review)'
        outcome['kept on review'] += 1
        continue
    result = clean_outline([{'x': p[0], 'z': p[1]} for p in source], 2000, sigma_m=a.sigma_m, max_shift_m=a.max_shift_m)
    if result['correction']['status'] != 'cleaned':
        f['edge'] = 'mapped: ' + result['correction'].get('reason', 'unchanged')
        outcome['kept: outside limits'] += 1
        continue
    shape = [(p['x'], p['z']) for p in result['shape']]
    old, new = Polygon(source).buffer(0), Polygon(shape).buffer(0)
    clash = []
    for i, other in fixed + [(i, s) for i, s in before_all.items() if i != f['id']]:
        d0, d1 = old.distance(other), new.distance(other)
        if d0 <= .15 and d1 > .35 or d0 >= .75 and d1 < .35:
            clash.append(i)
    if clash or any(not new.contains(Polygon(r)) and old.contains(Polygon(r)) for r in f.get('inner', [])):
        f['edge'] = 'mapped: cleaning would change a contact with ' + ', '.join(clash[:3] or ['an island'])
        outcome['kept: contact'] += 1
        continue
    f['outline'], f['areaM2'], f['edge'] = ring_of(shape), round(new.area, 1), 'mapped, smoothed within limits'
    outcome['smoothed'] += 1
work.save(course)
print(len(F['fairways']), 'fairways:', dict(outcome))
