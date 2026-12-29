"""Step 3: assemble WORK/course.json from the map and the bare-earth terrain.

  build-course.py --work WORK [--course Black | --named-holes | --skip-holes WAY,WAY] [--only-this-course]
                  [--title "Bethpage Black"] [--skip-features ID,ID]

Keeps every mapped golf feature at full detail: holes, tees, greens, fairways, rough, bunkers,
water, streams, cart paths, bridges, roads, woods, flower beds and practice ground. Nothing is
simplified or invented, and each feature keeps its map ID. Heights come from the terrain.

A facility with more than one course maps two holes with the same number. The script then lists
the routes and stops. --course keeps the routes whose name, number or course tag contains that
text. The other courses' greens, tees, fairways and bunkers stay in the data with hole null,
unless --only-this-course leaves them out. --skip-features drops a map object that is mislabelled.
"""
import argparse
import json
import math
import re
import xml.etree.ElementTree as ET

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from course_lib import FORMAT, Terrain, Work, largest, note_source, read, ring_of, route_line, set_outline

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--named-holes', action='store_true', help='Keep only hole routes that have a name')
ap.add_argument('--course', help='Keep only hole routes of the course with this in its map tags')
ap.add_argument('--only-this-course', action='store_true', help="Leave out the other courses' features")
ap.add_argument('--title', help='Name for the data. Default: the property')
ap.add_argument('--skip-features', default='', help='Map IDs (osm-way-123) to leave out')
ap.add_argument('--skip-holes', default='', help='Map way IDs of hole routes to leave out')
ap.add_argument('--rebuild', action='store_true', help='Start again; run the later steps again afterwards')
ap.add_argument('--clearance-m', type=float, default=100, help='Terrain kept beyond the course bounds')
a = ap.parse_args()
work = Work(a.work)
site, terrain = work.site, Terrain(work)
if work.course_file.exists() and not a.rebuild:
    raise SystemExit(f'{work.course_file} exists and later steps have added to it. --rebuild starts again and keeps it as course.previous.json')

# The map, in site metres.
root = ET.parse(work.map_file).getroot()
to = Transformer.from_crs('EPSG:4326', site['crs'], always_xy=True)
ids = [n.get('id') for n in root.findall('node')]
e, n = to.transform([float(q.get('lon')) for q in root.findall('node')], [float(q.get('lat')) for q in root.findall('node')])
node = {i: (x - site['originEasting'], site['originNorthing'] - y) for i, x, y in zip(ids, e, n)}
tags_of = lambda el: {t.get('k'): t.get('v') for t in el.findall('tag')}
pins = [Point(node[q.get('id')]) for q in root.findall('node') if tags_of(q).get('golf') == 'pin']
ways = {}
for w in root.findall('way'):
    refs = [r.get('ref') for r in w.findall('nd')]
    if len(refs) >= 2 and all(r in node for r in refs):
        ways[w.get('id')] = (refs, tags_of(w))


def rings(refs_list):
    """Join way pieces end to end into closed rings."""
    pending, out = [list(r) for r in refs_list], []
    while pending:
        ring = pending.pop(0)
        while ring[0] != ring[-1]:
            for k, other in enumerate(pending):
                if ring[-1] in (other[0], other[-1]):
                    ring += other[1:] if other[0] == ring[-1] else other[-2::-1]
                    pending.pop(k)
                    break
            else:
                break
        if ring[0] == ring[-1] and len(ring) >= 4:
            out.append(Polygon([node[r] for r in ring]).buffer(0))
    return out


elements = []                                             # (id, tags, geometry); polygons carry their islands
for i, (refs, t) in ways.items():
    if t:
        closed = refs[0] == refs[-1] and len(refs) >= 4
        is_line = not closed or t.get('golf') == 'hole' or ('highway' in t and t.get('area') != 'yes') or t.get('golf') in ('cartpath', 'path')
        elements.append((f'osm-way-{i}', t, LineString([node[r] for r in refs]) if is_line else Polygon([node[r] for r in refs]).buffer(0)))
for rel in root.findall('relation'):
    t = tags_of(rel)
    if t.get('type') == 'multipolygon' and len(t) > 1:
        member = {'outer': [], 'inner': []}
        for m in rel.findall('member'):
            if m.get('type') == 'way' and m.get('ref') in ways:
                member['inner' if m.get('role') == 'inner' else 'outer'].append(ways[m.get('ref')][0])
        holes_in = rings(member['inner'])
        outer = rings(member['outer'])
        for k, shape in enumerate(outer):
            cut = shape.difference(unary_union(holes_in)) if holes_in else shape
            elements.append((f"osm-relation-{rel.get('id')}" + (f'-{k + 1}' if len(outer) > 1 else ''), t, cut))

boundary = work.boundary()
g = terrain.grid['bounds']
window = box(g['minX'], g['minZ'], g['maxX'], g['maxZ'])
KIND = {'tee': 'tees', 'green': 'greens', 'fairway': 'fairways', 'rough': 'rough', 'bunker': 'bunkers', 'water_hazard': 'water',
        'lateral_water_hazard': 'water', 'driving_range': 'drivingRange'}
LINEKIND = {'cartpath': 'cartPaths', 'path': 'cartPaths'}


def kind_of(t, shape):
    golf = t.get('golf')
    if golf in KIND:
        return KIND[golf]
    if shape.geom_type == 'LineString':
        if golf in LINEKIND:
            return LINEKIND[golf]
        if t.get('waterway') in ('stream', 'river', 'ditch', 'drain', 'canal'):
            return 'streams'
        if 'highway' in t:
            return 'roads'
        return None
    if t.get('natural') == 'water' or t.get('waterway') == 'riverbank':
        return 'water'
    if t.get('natural') in ('wood', 'scrub') or t.get('landuse') == 'forest':
        return 'woods'
    if t.get('landuse') == 'flowerbed':
        return 'flowerBeds'
    if t.get('natural') == 'sand':
        return 'sand'
    if t.get('man_made') == 'bridge':
        return 'bridges'
    return None


routes, feats = [], {k: [] for k in ('tees', 'greens', 'fairways', 'rough', 'bunkers', 'water', 'streams', 'cartPaths', 'bridges', 'roads', 'woods', 'flowerBeds', 'forestFloor', 'sand', 'drivingRange')}
near = boundary.buffer(10)
unwanted = set(filter(None, a.skip_features.split(',')))
for i, t, shape in elements:
    if shape.is_empty or i in unwanted:
        continue
    if t.get('golf') == 'hole':
        if shape.intersects(boundary):
            routes.append((i, t, shape))
        continue
    kind = kind_of(t, shape)
    if kind is None:
        continue
    # Play belongs to this property; water, woods and roads run past its edge and are cut at the window.
    if kind in ('tees', 'greens', 'fairways', 'rough', 'bunkers', 'flowerBeds', 'drivingRange'):
        if not shape.representative_point().within(near):
            continue
    elif not shape.intersects(window):
        continue
    if not shape.within(window):
        shape = shape.intersection(window)
    parts = [p for p in getattr(shape, 'geoms', [shape]) if p.geom_type == ('LineString' if kind in ('streams', 'cartPaths', 'roads') else 'Polygon')]
    for k, part in enumerate(parts):
        if part.geom_type == 'Polygon' and part.area < 2 or part.length < 1:
            continue
        f = {'id': i + (f'-part{k + 1}' if len(parts) > 1 else ''), 'status': 'mapped', **({'name': t['name']} if t.get('name') else {})}
        if part.geom_type == 'LineString':
            f['line'] = ring_of(part.coords) if part.coords[0] != part.coords[-1] else ring_of(part.coords) + [list(np.round(part.coords[0], 3))]
            width = t.get('width', '').replace('m', '').strip()
            f['widthM'] = float(width) if width.replace('.', '', 1).isdigit() else {'cartPaths': 2.4, 'streams': 2.0}.get(kind, {'motorway': 12, 'primary': 12, 'secondary': 10, 'footway': 1.5, 'path': 1.5, 'service': 4}.get(t.get('highway'), 6))
            f['widthStatus'] = 'mapped' if width else 'typical'
            f['bridge'] = t.get('bridge') not in (None, 'no')
            f['surface'] = t.get('surface')
            if kind == 'roads':
                f['class'] = t['highway']
        else:
            set_outline(f, part)
        feats[kind].append({k: v for k, v in f.items() if v not in (None, False)})

# Which routes are this course's?
skip = {s.strip().removeprefix('osm-way-') for s in a.skip_holes.split(',') if s.strip()}
label = lambda t: ' | '.join(dict.fromkeys(t[k] for k in ('golf:course:name', 'course:name', 'golf:course', 'course', 'name', 'ref') if t.get(k)))


def number_of(t):
    """Hole number from tags such as ref=7, ref="Black - 7" or name="Lido 7"."""
    for text in (t.get('ref', ''), t.get('name', '')):
        found = re.findall(r'\d+', text)
        if found and 1 <= int(found[-1]) <= 36:
            return int(found[-1])
    return None


kept = []
for i, t, line in routes:
    name = t.get('name', '')
    if i.removeprefix('osm-way-') in skip or (a.named_holes and not name) or (a.course and a.course.lower() not in label(t).lower()):
        continue
    if number_of(t) is None:
        print(f'left out: {i} has no hole number ({name or "unnamed"})')
        continue
    kept.append((number_of(t), i, t, line))
kept.sort(key=lambda r: r[0])
numbers = [k[0] for k in kept]
if not numbers or len(set(numbers)) != len(numbers):
    print('Hole routes on this property (choose one course with --course, --named-holes or --skip-holes):')
    for i, t, line in sorted(routes, key=lambda r: (number_of(r[1]) or 99, r[0])):
        print(f"  {number_of(t) or '?':>3}  par {t.get('par', '?')}  {line.length:4.0f} m  {i}  {label(t)}")
    raise SystemExit('No numbered hole routes' if not numbers else 'Two routes share a hole number')
if numbers != list(range(1, len(numbers) + 1)):
    print(f'WARNING: hole numbers are {numbers}; some holes are not mapped')

chosen = {k[1] for k in kept}
others = [line for i, t, line in routes if i not in chosen]             # a neighbouring course on the same property
if a.only_this_course and others:
    mine, theirs = unary_union([k[3] for k in kept]), unary_union(others)
    for kind in ('tees', 'greens', 'fairways', 'bunkers'):
        feats[kind] = [f for f in feats[kind] if Polygon(f['outline']).distance(mine) <= Polygon(f['outline']).distance(theirs)]
height = lambda x, z: round(float(terrain.at(x, z)), 2)
green_shape = {f['id']: Polygon(f['outline']) for f in feats['greens']}
end = lambda line: Point(line.coords[-1])
pairs = sorted((green_shape[f].distance(end(line)), k, f) for k, (_, _, _, line) in enumerate(kept) for f in green_shape)
green_of = {}
for d, k, f in pairs:
    if d <= 35 and k not in green_of and f not in green_of.values():
        green_of[k] = f
holes = []
for k, (number, i, t, line) in enumerate(kept):
    if k not in green_of:                                 # some mappers draw a route green to tee
        back = [f for f in green_shape if f not in green_of.values() and green_shape[f].distance(Point(line.coords[0])) <= 35]
        if back and not any(green_shape[f].distance(end(line)) <= 35 for f in green_shape):
            line, green_of[k] = LineString(line.coords[::-1]), back[0]
            print(f'hole {number}: route was drawn green to tee; reversed')
    holes.append({'number': number, 'name': t.get('name'), 'par': int(t['par']) if t.get('par', '').isdigit() else None,
                  'strokeIndex': int(t['handicap']) if t.get('handicap', '').isdigit() else None, 'id': i,
                  'route': [[round(x, 3), round(z, 3), height(x, z)] for x, z in line.coords], 'lengthM': round(line.length, 1),
                  'green': green_of.get(k), 'tees': []})
lines = [route_line(h) for h in holes]
for f in feats['greens']:
    f['hole'] = next((h['number'] for h in holes if h['green'] == f['id']), None)
    shape = green_shape[f['id']]
    mapped = [p for p in pins if shape.contains(p)]
    c = mapped[0] if mapped else shape.centroid if shape.contains(shape.centroid) else shape.representative_point()
    f['pin'], f['pinStatus'] = [round(c.x, 2), round(c.y, 2), height(c.x, c.y)], 'mapped' if mapped else 'centre of the green'
for f in feats['tees']:
    c = Polygon(f['outline']).centroid
    best = None
    for h, line in zip(holes, lines):
        opening = LineString([p[:2] for p in h['route'][:2]])
        d, along = opening.distance(c), opening.project(c)
        (x0, z0), (x1, z1) = opening.coords[0], opening.coords[-1]
        behind = ((c.x - x0) * (x1 - x0) + (c.y - z0) * (z1 - z0)) / max(opening.length, 1e-6)
        if d <= (60 if behind < 0 else 25) and behind <= min(.5 * line.length, 180) and (best is None or d < best[0]):
            best = (d, h, behind)
    if best and any(LineString(o.coords[:2]).distance(c) < best[0] for o in others):
        best = None
    f['hole'] = best[1]['number'] if best else None
    if best:
        rest = best[1]['lengthM'] - best[2]
        f['toGreenM'] = round(rest, 1)
        best[1]['tees'].append(f['id'])
for h in holes:
    order = {f['id']: f['toGreenM'] for f in feats['tees'] if f.get('hole') == h['number']}
    h['tees'].sort(key=lambda i: -order[i])
for kind, reach in (('bunkers', 65), ('fairways', 40), ('water', 60)):
    for f in feats[kind]:
        shape = Polygon(f['outline'])
        own = {g['hole']: Polygon(g['outline']).distance(shape) for g in feats['greens'] if g.get('hole')} if kind == 'bunkers' else {}
        d = [min(line.distance(shape), own.get(holes[j]['number'], 1e9) if j < len(holes) else 1e9) if kind != 'fairways' else -line.intersection(shape).length or line.distance(shape) for j, line in enumerate(lines + others)]
        j = int(np.argmin(d))
        f['hole'] = holes[j]['number'] if j < len(holes) and d[j] <= reach else None
for kind in ('tees', 'greens', 'bunkers', 'fairways'):
    for f in feats[kind]:
        f['elevationM'] = round(float(np.median(terrain.inside(Polygon(f['outline'])))), 2)
for f in feats['water']:
    z = terrain.inside(Polygon(f['outline'], f.get('inner', [])))
    f['surfaceM'], f['depthM'], f['depthStatus'] = round(float(np.percentile(z, 25)), 2), None, 'unknown: no public source gives it'
    if np.percentile(z, 90) - np.percentile(z, 10) > .6:
        f['sloping'] = [round(float(np.percentile(z, 10)), 2), round(float(np.percentile(z, 90)), 2)]
for f in feats['bunkers']:
    f['depthM'], f['depthStatus'] = None, 'unknown: read it from ground photographs'

played = unary_union([Polygon(f['outline']) for k in ('tees', 'greens', 'fairways', 'bunkers') for f in feats[k]] + lines)
b = played.buffer(60).bounds
bounds = {'minX': max(g['minX'] + a.clearance_m, math.floor(b[0])), 'minZ': max(g['minZ'] + a.clearance_m, math.floor(b[1])),
          'maxX': min(g['maxX'] - a.clearance_m, math.ceil(b[2])), 'maxZ': min(g['maxZ'] - a.clearance_m, math.ceil(b[3]))}
src = terrain.manifest['source']
course = {'format': FORMAT, 'name': a.title or site['name'], 'address': site['address'],
          'par': sum(h['par'] for h in holes) if all(h['par'] for h in holes) else None, 'lengthM': round(sum(h['lengthM'] for h in holes), 1),
          'frame': {'crs': site['crs'], 'verticalCrs': src['verticalCrs'], 'originEasting': site['originEasting'], 'originNorthing': site['originNorthing'],
                    'originLonLat': site['originLonLat'], 'axes': 'metres; x east, z south, heights up',
                    'toProjected': 'easting = originEasting + x; northing = originNorthing - z'},
          'bounds': bounds, 'holes': holes,
          'walks': [{'from': p['number'], 'to': q['number'], 'line': [p['route'][-1], q['route'][0]], 'status': 'straight line, not a surveyed path'} for p, q in zip(holes, holes[1:])],
          'features': feats, 'trees': [], 'buildings': [], 'models': []}
made = read(work.dir / 'map.json')['retrieved'] if (work.dir / 'map.json').exists() else None
note_source(course, 'map', what='boundary, hole routes, pars and the outlines of every mapped feature', source='OpenStreetMap', url='https://www.openstreetmap.org/' + site['osmId'].replace('-', '/'),
            date=made, licence='ODbL 1.0', credit='(c) OpenStreetMap contributors')
note_source(course, 'elevation', what='bare-earth ground heights', source=src['label'], url=src['location'], date=src['collected'], licence=src['license'])
if work.course_file.exists():
    work.course_file.replace(work.dir / 'course.previous.json')
    (work.dir / 'before-changes.json').unlink(missing_ok=True)
work.save(course)
print(f"{len(holes)} holes, par {course['par']}, {course['lengthM']:.0f} m ({course['lengthM'] / .9144:.0f} yd)")
print('  ' + ', '.join(f'{k} {len(v)}' for k, v in feats.items() if v))
for h in holes:
    flag = '' if h['green'] and h['tees'] else '   <- ' + ' and '.join(filter(None, ('' if h['green'] else 'no green', '' if h['tees'] else 'no tee'))) + ' matched'
    print(f"  {h['number']:2d}  par {h['par']}  {h['lengthM']:4.0f} m {h['lengthM'] / .9144:4.0f} yd  {len(h['tees'])} tees  {h['name'] or ''}{flag}")
