"""Step 8 (optional): ground beds under the tree stands, such as raked pine straw.

  add-forest-floor.py --work WORK --cover "pine straw" [--gap-m 10]

Only for courses whose photographs show bare litter, straw or bark under the trees. A bed is
the ground under neighbouring crowns, kept clear of everything mown, sanded or built. The edge
follows the canopy, so its status is "derived": no aerial shows the true line under the leaves.
"""
import argparse

from shapely.geometry import Point, box
from shapely.ops import unary_union

from course_lib import Work, polygon_of, route_line, set_outline

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--cover', required=True)
ap.add_argument('--gap-m', type=float, default=10, help='Crowns closer than this share a bed')
ap.add_argument('--reach-m', type=float, default=160, help='Only within this distance of a hole')
ap.add_argument('--min-area-m2', type=float, default=120)
a = ap.parse_args()
work = Work(a.work)
course = work.course
F, b = course['features'], course['bounds']
if not course['trees']:
    raise SystemExit('No trees yet: run find-trees.py')
keep_off = unary_union([polygon_of(f).buffer(4 if k in ('greens', 'tees') else 3) for k in ('greens', 'tees', 'fairways', 'bunkers', 'water', 'drivingRange') for f in F[k]]
                       + [polygon_of(f).buffer(2) for f in course['buildings']])
near = unary_union([route_line(h) for h in course['holes']]).buffer(a.reach_m)
crowns = [Point(t['x'], t['z']).buffer(max(4, t['crownRadiusM'] + 2), 12) for t in course['trees'] if near.contains(Point(t['x'], t['z']))]
stands = unary_union(crowns).buffer(a.gap_m / 2).buffer(-a.gap_m / 2).difference(keep_off).intersection(box(b['minX'], b['minZ'], b['maxX'], b['maxZ'])).buffer(-1.5).buffer(1.5).simplify(.4)
beds = sorted((s for s in getattr(stands, 'geoms', [stands]) if s.geom_type == 'Polygon' and s.area >= a.min_area_m2), key=lambda s: -s.area)
F['forestFloor'] = []
for k, s in enumerate(beds):
    f = {'id': f'bed-{k + 1:03d}', 'status': 'derived from the tree crowns', 'cover': a.cover}
    set_outline(f, s, 2)
    F['forestFloor'].append(f)
work.save(course)
print(len(beds), 'beds,', round(sum(s.area for s in beds) / 1e4, 1), 'hectares')
