"""After step 7: lay what was rebuilt since the survey over the traced course.

  apply-changes.py --work WORK [--changes changes.json]

Maps, aerials and lidar may be older than the course. Do not edit course.json by hand: a rerun would
lose it. Write each change down, with its date and evidence, in WORK/changes.json:

  {"changes": [
    {"do": "move", "id": "osm-way-12", "by": [4.5, -1], "date": "2025-11", "evidence": "https://...", "confidence": "observed", "goodToM": 2},
    {"do": "resize", "id": "osm-way-13", "scale": 0.7, "turnDeg": 0, ...},
    {"do": "reshape", "id": "osm-way-14", "outline": [[x, z], ...], ...},
    {"do": "join", "id": "osm-way-15", "with": ["found-120-45"], ...},
    {"do": "remove", "id": "osm-way-16", ...},
    {"do": "add", "kind": "bunkers", "id": "new-7-left", "hole": 7, "at": [x, z], "radiusM": 3.5, ...},
    {"do": "add", "kind": "trees", "at": [x, z], "heightM": 14, "crownRadiusM": 4, ...},
    {"do": "remove", "kind": "trees", "at": [x, z], ...},
    {"do": "start", "hole": 7, "at": [x, z], ...}]}

They are applied in order. Every one needs date, evidence and confidence: measured, observed (you saw it in a
picture) or inferred (you judged it). "goodToM" says how far off the place may be.
move takes "by" or "to" (the new middle). join closes the gap a tree's shadow left in one floor of sand.
add takes "outline" with "inner", "line" with "widthM", or "at" with "radiusM"; its id starts with new-.
Trees are removed one at a time, or all inside an "outline". start is a hole's new back tee marker.
"groundByM" on any change says how much the ground there was raised; the elevation itself stays the survey's.

Positions are site metres like everything in course.json, not offsets from a tee: one that lands out of
bounds or far from its hole is refused, and then nothing is applied. Run it again after changing the file
or rerunning an earlier step: it first takes its own changes back, so nothing is lost or done twice.
"""
import argparse
import math

import numpy as np
from shapely import contains_xy
from shapely.affinity import rotate, scale, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from course_lib import AREAS, LINES, Terrain, Work, geometry_of, polygon_of, read, ring_of, route_line, set_outline, tree_mark, write

OWN = ('outline', 'inner', 'line', 'areaM2', 'status', 'pin', 'pinStatus', 'elevationM', 'surfaceM', 'toGreenM', 'noSandIn', 'groundByM', 'changed')
PLAYED = ('tees', 'greens', 'fairways', 'bunkers')
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--changes', help='Default: WORK/changes.json')
a = ap.parse_args()
work = Work(a.work)
course, terrain = work.course, Terrain(work)
changes = read(a.changes or work.dir / 'changes.json')['changes']
F, holes = course['features'], {h['number']: h for h in course['holes']}
lists = {**{k: F[k] for k in (*AREAS, *LINES)}, 'buildings': course['buildings']}
undo_file = work.dir / 'before-changes.json'

# Take the last run's changes back. What an earlier step has rebuilt since is newer than the copy, and stays.
past = read(undo_file) if undo_file.exists() else {'features': {}, 'holes': {}, 'trees': None}
kept_details = {}
for items in lists.values():
    for f in [f for f in items if f['id'].startswith('new-')]:
        kept_details[f['id']] = {k: f[k] for k in (*f.get('details', {}), 'details', 'depthStatus') if k in f}
        items.remove(f)
for i, was in sorted(past['features'].items(), key=lambda q: q[1]['place']):
    items = lists[was['kind']]
    now = next((f for f in items if f['id'] == i), None)
    if now is None:
        if was['after'] is None:
            items.insert(was['place'], was['before'])
    elif geometry_of(now) == was['after']:
        for k in OWN:
            now.pop(k, None)
        now.update({k: v for k, v in was['before'].items() if k in OWN})
    else:
        now.pop('changed', None)
        now.pop('groundByM', None)
for n, was in past['holes'].items():
    h = holes.get(int(n))
    if h and {k: h[k] for k in was['after']} == was['after']:
        h.update(was['before'])
if past['trees'] and tree_mark(course['trees']) == past['trees']['after']:
    course['trees'] = past['trees']['before']
before = {f['id']: (kind, k, {**f}) for kind, items in lists.items() for k, f in enumerate(items)}
holes_before = {n: {k: h[k] for k in ('route', 'lengthM', 'green')} for n, h in holes.items()}
trees_before, had_trees = list(course['trees']), bool(course['trees'])

wrong, notes, touched, b = [], [], {}, course['bounds']
field = box(b['minX'], b['minZ'], b['maxX'], b['maxZ'])
height = lambda x, z: round(float(terrain.at(x, z)), 2)


def find(i):
    for kind, items in lists.items():
        for f in items:
            if f['id'] == i:
                return kind, f
    raise ValueError(f'no feature {i}')


def lay(kind, f, shape):
    """Give a feature its new shape and everything that follows from it."""
    if shape.is_empty or not shape.is_valid or shape.geom_type not in ('Polygon', 'LineString'):
        raise ValueError('that is not one clean shape')
    if not field.intersects(shape) or kind in PLAYED and not field.contains(shape):
        raise ValueError('outside the course bounds. Site metres, or offsets from a tee?')
    hole = holes.get(f.get('hole'))
    if hole and shape.distance(route_line(hole)) > 120:
        raise ValueError(f"{shape.distance(route_line(hole)):.0f} m from hole {hole['number']}. Site metres, or offsets from a tee?")
    if shape.geom_type == 'LineString':
        f['line'] = [[round(x, 3), round(z, 3)] for x, z in shape.coords]
        return
    set_outline(f, shape)
    f.pop('noSandIn', None)
    if kind in PLAYED:
        f['elevationM'] = round(float(np.median(terrain.inside(shape))), 2)
    if kind == 'tees' and hole:
        ahead = hole['route'][1:]
        f['toGreenM'] = round(LineString([shape.centroid.coords[0], *(p[:2] for p in ahead)]).length, 1)
    if kind == 'greens' and not ('pin' in f and shape.contains(Point(f['pin'][:2]))):
        p = shape.centroid if shape.contains(shape.centroid) else shape.representative_point()
        f['pin'], f['pinStatus'] = [round(p.x, 2), round(p.y, 2), height(p.x, p.y)], 'centre of the green'


def drawn(q):
    if 'line' in q:
        return LineString(q['line'])
    if 'outline' in q:
        return Polygon(q['outline'], q.get('inner', []))
    return Point(q['at']).buffer(q['radiusM'])


def trees(q):
    if q['do'] not in ('add', 'remove'):
        raise ValueError('trees can be added or removed')
    if not field.contains(Point(q['at']) if 'at' in q else drawn(q)):
        raise ValueError('outside the course bounds. Site metres, or offsets from a tee?')
    if not had_trees:
        return notes.append(f"{q['do']} trees: there are none yet; run this again after find-trees.py")
    if q['do'] == 'add':
        x, z = q['at']
        course['trees'].append({'id': q.get('id', f'new-tree-{x:.0f}-{z:.0f}'), 'x': x, 'z': z, 'heightM': q['heightM'], 'crownRadiusM': q['crownRadiusM'], 'shape': q.get('shape', 'unknown'),
                                'inBounds': True, 'groundM': height(x, z), 'status': status(q)})
        return
    spot = drawn(q) if 'outline' in q else None
    far = lambda t: math.dist(q['at'], (t['x'], t['z']))
    gone = [t for t in course['trees'] if spot.contains(Point(t['x'], t['z']))] if spot else sorted((t for t in course['trees'] if far(t) <= q.get('withinM', 3)), key=far)[:1]
    if not gone:
        notes.append(f"remove trees at {q.get('at', 'that outline')}: none stands there")
    ids = {t['id'] for t in gone}
    course['trees'] = [t for t in course['trees'] if t['id'] not in ids]


status = lambda q: f"changed since the survey: {q['do']}, {q['date']} ({q['confidence']})"


def one(q):
    if not q.get('evidence') or not q.get('date'):
        raise ValueError('needs date and evidence')
    if q.get('confidence') not in ('measured', 'observed', 'inferred'):
        raise ValueError('confidence must be measured, observed or inferred')
    if q.get('kind') == 'trees':
        return trees(q)
    if q['do'] == 'start':
        h, (x, z) = holes[q['hole']], q['at']
        if not field.contains(Point(x, z)) or math.dist((x, z), h['route'][0][:2]) > 120:
            raise ValueError(f"the start would jump {math.dist((x, z), h['route'][0][:2]):.0f} m or leave the course. Site metres, or offsets from a tee?")
        h['route'] = [[x, z, height(x, z)], *h['route'][1:]]
        return
    if q['do'] == 'add':
        kind = q['kind']
        if kind not in lists or kind == 'buildings':
            raise ValueError(f'cannot add {kind}')
        if not q['id'].startswith('new-') or any(f['id'] == q['id'] for f in lists[kind]):
            raise ValueError('the id of something added starts with new- and is used once')
        if ('line' in q) != (kind in LINES):
            raise ValueError(f"{kind} need {'a line' if kind in LINES else 'an outline, or at and radiusM'}")
        if kind in PLAYED and q.get('hole', 0) not in (None, *holes):
            raise ValueError('needs its hole (null for practice ground)')
        f = {'id': q['id'], **({'hole': q.get('hole')} if kind in (*PLAYED, 'water') else {})}
        if kind in LINES:
            f |= {'widthM': q['widthM'], 'widthStatus': q['confidence']}
        if kind in ('bunkers', 'water'):
            f |= {'depthM': None, 'depthStatus': 'unknown: read it from ground photographs' if kind == 'bunkers' else 'unknown: no public source gives it'}
        lay(kind, f, drawn(q))
        if kind == 'water':
            f['surfaceM'] = round(float(np.percentile(terrain.inside(polygon_of(f)), 25)), 2)
        f |= kept_details.get(q['id'], {})
        lists[kind].append(f)
    else:
        kind, f = find(q['id'])
        if q['do'] == 'remove':
            lists[kind].remove(f)
            return
        old = LineString(f['line']) if 'line' in f else polygon_of(f)
        if q['do'] == 'move':
            dx, dz = q['by'] if 'by' in q else (q['to'][0] - old.centroid.x, q['to'][1] - old.centroid.y)
            if math.hypot(dx, dz) > 100:
                raise ValueError(f'moves {math.hypot(dx, dz):.0f} m. Site metres, or offsets from a tee? If it is meant, remove it and add a new one')
            if kind == 'greens':
                x, z = f['pin'][0] + dx, f['pin'][1] + dz
                f['pin'] = [round(x, 2), round(z, 2), height(x, z)]
                for h in holes.values():
                    if h['green'] == f['id']:             # the hole goes on ending at its green
                        x, z = h['route'][-1][0] + dx, h['route'][-1][1] + dz
                        h['route'] = [*h['route'][:-1], [round(x, 3), round(z, 3), height(x, z)]]
            lay(kind, f, translate(old, dx, dz))
        elif q['do'] == 'resize':
            k = q['scale'] if isinstance(q['scale'], list) else [q['scale']] * 2
            lay(kind, f, rotate(scale(old, *k, origin='centroid'), q.get('turnDeg', 0), origin='centroid'))
        elif q['do'] == 'reshape':
            lay(kind, f, drawn(q))
        elif q['do'] == 'join':
            others = [find(i) for i in q['with']]
            whole = unary_union([old, *(polygon_of(g) for _, g in others)])
            for reach in (.5, 1, 1.5, 2, 3):              # the narrowest gap that closes
                joined = whole.buffer(reach).buffer(-reach)
                if joined.geom_type == 'Polygon':
                    break
            else:
                raise ValueError('more than 6 m lies between them: draw the whole with reshape')
            lay(kind, f, unary_union([joined, whole]).buffer(0))
            for k, g in others:
                lists[k].remove(g)
        else:
            raise ValueError(f"do not know \"{q['do']}\"")
    f['status'] = status(q)
    f['changed'] = [*f.get('changed', []), {k: q[k] for k in ('do', 'date', 'evidence', 'confidence', 'goodToM') if k in q}]
    if 'groundByM' in q:
        f['groundByM'] = q['groundByM']
    touched[f['id']] = kind


for n, q in enumerate(changes, 1):
    try:
        one(q)
    except KeyError as error:
        wrong.append(f"{n}. {q.get('do')} {q.get('id', q.get('kind', ''))}: {error} is missing or unknown")
    except (ValueError, TypeError) as error:
        wrong.append(f"{n}. {q.get('do')} {q.get('id', q.get('kind', ''))}: {error}")
if wrong:
    raise SystemExit('Nothing applied:\n  ' + '\n  '.join(wrong))

# What follows for the holes, and trees that would now stand in sand, water or on a green.
for n, h in holes.items():
    own = sorted((f for f in F['tees'] if f.get('hole') == n), key=lambda f: -f['toGreenM'])
    h['tees'], h['lengthM'] = [f['id'] for f in own], round(route_line(h).length, 1)
    if not any(f['id'] == h['green'] for f in F['greens']):
        h['green'] = next((f['id'] for f in F['greens'] if f.get('hole') == n), None)
course['lengthM'] = round(sum(h['lengthM'] for h in holes.values()), 1)
cleared = unary_union([polygon_of(f) for k in ('tees', 'greens', 'bunkers', 'water') for f in F[k] if f['id'] in touched])
if course['trees'] and not cleared.is_empty:
    under = contains_xy(cleared, [t['x'] for t in course['trees']], [t['z'] for t in course['trees']])
    fallen = {t['id'] for t, u in zip(course['trees'], under) if u and not t['id'].startswith('new-')}
    course['trees'] = [t for t in course['trees'] if t['id'] not in fallen]
    if fallen:
        notes.append(f'{len(fallen)} trees stood where there is now sand, water or mown ground, and were left out')
now = {f['id']: geometry_of(f) for items in lists.values() for f in items}
write(undo_file, {'features': {i: {'kind': kind, 'place': k, 'before': f, 'after': now.get(i)} for i, (kind, k, f) in before.items() if i in touched or i not in now},
                  'added': {i: now[i] for i in touched if i not in before},
                  'holes': {n: {'before': was, 'after': {k: holes[n][k] for k in was}} for n, was in holes_before.items() if was != {k: holes[n][k] for k in was}},
                  'trees': {'before': trees_before, 'after': tree_mark(course['trees'])} if course['trees'] != trees_before else None})
course['changes'] = changes
if not changes:
    course.pop('changes')
work.save(course)
print(f'{len(changes)} changes laid over the traced course:', ', '.join(f"{sum(q['do'] == d for q in changes)} {d}" for d in dict.fromkeys(q['do'] for q in changes)))
print(f"  {sum(q['confidence'] == 'inferred' for q in changes)} of them judged, not seen")
for n in notes:
    print('  ' + n)
