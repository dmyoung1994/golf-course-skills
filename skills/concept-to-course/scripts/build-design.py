"""Step 4: turn design.json into ground, outlines and trees: the same course.json course-import makes.

  build-design.py --work WORK [--no-trees]

Starts from the untouched land every time, so run it after each edit. In order: fairways are
eased into the ground, tees and greens built, lakes and streams dug, bunkers cut, then paths,
buildings and planting fitted round the golf. Everything is cut into the elevation itself, so
the height file is the finished ground, bunker floors and lake beds included.
"""
import argparse
import math

import cv2
import numpy as np
from scipy import ndimage
from scipy.interpolate import PchipInterpolator
from rasterio.features import shapes as raster_shapes
from rasterio.transform import Affine
from scipy.spatial import cKDTree
from shapely import contains_xy, distance, points
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from design_lib import Design, Line, largest, noise, on_site, polygon, read, rock_shape, rounded, smoothstep, write
from course_lib import AREAS, FORMAT, LINES, note_source, polygon_of, set_outline

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--no-trees', action='store_true', help='Faster, while shaping the golf')
a = ap.parse_args()
work = Design(a.work)
D, land = work.design, work.land
H, cell, X0, Z0 = land.heights.astype('f8').copy(), land.step, land.x0, land.z0
natural = H.copy()
SHORE = Polygon()                                         # the sea and its cliff edge: no fairway hangs over it
if land.manifest.get('sea') is not None:
    wet = cv2.dilate((natural[::4, ::4] <= land.manifest['sea']).astype(np.uint8), np.ones((3, 3), np.uint8))
    SHORE = unary_union([Polygon(g['coordinates'][0], g['coordinates'][1:]) for g, v in raster_shapes(wet, mask=wet > 0, transform=Affine(4 * cell, 0, X0 - 2 * cell, 0, 4 * cell, Z0 - 2 * cell))]).simplify(2).buffer(D.get('cliffSetbackM', 9))
rng = np.random.default_rng(int(D.get('seed', 1)) + 77)
if not D.get('holes') or any('route' not in h for h in D['holes']):
    raise SystemExit('Every hole needs a route: trace-plan.py writes them from the pictures')
HOLES = sorted(D['holes'], key=lambda h: h['number'])
lines = {h['number']: Line(h['route']) for h in HOLES}
F = {k: [] for k in (*AREAS, *LINES)}
warnings = []
DESIGNED = 'designed'


def window(shape, pad):
    """Array slice and cell-centre coordinates covering a shape and some ground round it."""
    x0, z0, x1, z1 = shape.bounds
    c0, r0 = max(0, int((x0 - pad - X0) / cell)), max(0, int((z0 - pad - Z0) / cell))
    c1, r1 = min(H.shape[1], int((x1 + pad - X0) / cell) + 2), min(H.shape[0], int((z1 + pad - Z0) / cell) + 2)
    if c1 <= c0 or r1 <= r0:
        raise SystemExit(f'Something lies off the land near x {x0:.0f}, z {z0:.0f}')
    xs, zs = X0 + np.arange(c0, c1) * cell, Z0 + np.arange(r0, r1) * cell
    return (slice(r0, r1), slice(c0, c1)), *np.meshgrid(xs, zs)


def signed(shape, X, Z):
    """Metres outside (+) or inside (-) an outline, smooth to a fraction of a cell."""
    fine = np.zeros((X.shape[0] * 4, X.shape[1] * 4), np.uint8)
    o = np.array([X[0, 0] - cell / 2, Z[0, 0] - cell / 2])
    for g in getattr(shape, 'geoms', [shape]):
        for ring, v in ((g.exterior, 1), *((i, 0) for i in g.interiors)):
            cv2.fillPoly(fine, [np.round(((np.array(ring.coords) - o) / cell * 4 - .5) * 16).astype(np.int32)], v, shift=4)
    d = cv2.distanceTransform(1 - fine, cv2.DIST_L2, 5) - cv2.distanceTransform(fine, cv2.DIST_L2, 5)
    return cv2.resize(d, X.shape[::-1], interpolation=cv2.INTER_AREA).astype('f8') * cell / 4


def add(kind, identifier, shape, /, **extra):
    f = {'id': identifier, 'status': DESIGNED, **{k: v for k, v in extra.items() if v is not None}}
    set_outline(f, shape, 2)
    F[kind].append(f)
    return f


def oval(size, kind='oval', wobble=.05, r=rng):
    """Control ring [forward, right] for a shape of the given length (forward) and width."""
    t = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    f, s = np.cos(t), np.sin(t)
    power = {'square': 4.5}.get(kind, 2.3)
    k = (np.abs(f) ** power + np.abs(s) ** power) ** (-1 / power)
    f, s = f * k, s * k
    if kind == 'hourglass':
        s = s * (1 - .34 * np.exp(-(f / .34) ** 2))
    if kind == 'pear':
        s = s * (1 + .30 * f)
    if kind in ('kidney', 'boomerang'):
        bend = .30 if kind == 'kidney' else .62
        s = s * .80 + bend * (f * f - .4)
    k = 1 + wobble * sum(r.normal() / n ** .6 * np.cos(n * t + r.uniform(0, 6.28)) for n in (2, 3, 4, 5))
    return np.column_stack([f * k * size[0] / 2, s * k * size[1] / 2])


def blob(size, lobes, r=rng):
    """Bunker outline: overlapping bays strung along the long axis, like spadework rather than a stamp."""
    long, wide = size
    if lobes <= 1 or long < 5:
        return polygon(rounded(oval(size, 'oval', .07, r), passes=1))
    half = wide / 2
    at = np.linspace(-(long / 2 - half * .9), long / 2 - half * .9, lobes) + r.normal(0, .05 * long, lobes)
    off = np.array([(-1) ** k for k in range(lobes)]) * half * r.uniform(.12, .42, lobes) * r.choice([-1, 1])
    rad = half * r.uniform(.72, 1.0, lobes)
    parts = [Point(x, y).buffer(q) for x, y, q in zip(at, off, rad)] + [LineString(np.column_stack([at, off * .6])).buffer(half * .5)]
    return largest(unary_union(parts).buffer(half * .35).buffer(-half * .7).buffer(half * .35))


def placed(h, spec, shape=None, origin=0):
    """Site polygon of something given as along/side/size/angle or as an outline of [along, side]."""
    line = lines[h['number']]
    if 'outline' in spec:
        return polygon(rounded([line.at(origin + p[0], p[1]) for p in spec['outline']]))
    ring = np.array((shape or polygon(rounded(oval(spec['size'], spec.get('shape', 'oval')), passes=1))).exterior.coords)[:-1]
    return polygon(line.place(ring, origin + spec['along'], spec['side'], spec.get('angle', 0)))


# Shared vocabulary for things that can be given from the tee or from the green.
origin_of = lambda h, spec: lines[h['number']].length if spec.get('from') == 'green' else 0

# 1. Outlines first, so every cut knows its neighbours.
TEES = D.get('tees', [{'name': 'back', 'of': 1}, {'name': 'middle', 'of': .9}, {'name': 'forward', 'of': .72}])
for h in HOLES:
    n, line = h['number'], lines[h['number']]
    g = h.get('green', {})
    deep, wide = g.get('size', [32, 25])
    h['_green'] = placed(h, {'along': 0, 'side': 0, 'angle': 0, 'size': [deep, wide]} | g, None if 'outline' in g else polygon(rounded(oval([deep, wide], g.get('shape', 'oval')), passes=1)), line.length)
    f = add('greens', f'hole-{n}-green', h['_green'], hole=n, why=g.get('why'))
    h['_tees'] = []
    for k, t in enumerate(h.get('tees', TEES)):
        along = t['along'] if 'along' in t else line.length * (1 - t['of'])
        traced = 'outline' in t
        side = t.get('side', 0 if k == 0 else (6 if k % 2 else -6) * (along < 60 or n % 2 * 2 - 1))
        size = t.get('size', [11, 8])
        def pad(along):
            aim = line.at(min(240, line.length), 0) - line.at(along, side)
            d = line.heading(along)
            return polygon(line.place(oval(size, 'square', 0), along, side, math.degrees(math.atan2(d[0] * aim[1] - d[1] * aim[0], d @ aim))))
        shape = placed(h, t) if traced else pad(along)
        if 'of' in t and k and shape.intersects(SHORE):   # a tee nobody placed moves back from the sea, or is left out
            others = unary_union([q.buffer(2) for q, _ in h['_tees']])
            along = next((q for q in np.arange(along, 0, -2.0) if not pad(q).intersects(SHORE) and not pad(q).intersects(others)), None)
            if along is None:
                warnings.append(f'hole {n}: no dry ground for a {t["name"]} tee, so it has none')
                continue
            shape = pad(along)
        rest = LineString([line.at(q) for q in np.arange(max(0, along), line.length, 4)] + [line.at(line.length)]).length if along < line.length - 8 else 0
        add('tees', f'hole-{n}-tee-{t.get("name", k + 1)}', shape, hole=n, name=t.get('name'), toGreenM=round(rest + abs(min(0, along)), 1))
        h['_tees'].append((shape, t))
    strips = h.get('fairway', {'from': 130, 'width': 32} if h.get('par', 4) > 3 else None)
    for j, s in enumerate(strips if isinstance(strips, list) else [strips] if strips else []):
        to = s.get('to', line.length - .5 * deep)
        if 'outline' in s:
            shape = polygon([line.at(*p) for p in rounded(s['outline'], True, 2)])
            shape = largest(shape.difference(SHORE).buffer(-2).buffer(2)) if shape.intersects(SHORE) else shape
            add('fairways', f'hole-{n}-fairway' + ('' if j == 0 else f'-{j + 1}'), shape, hole=n, edge='designed')
            continue
        prof = np.array(s['profile'], float) if 'profile' in s else np.array([[s.get('from', 130), s.get('width', 32), 0], [to, s.get('width', 32) * .8, 0]])
        if prof.shape[1] == 2:
            prof = np.column_stack([prof, np.zeros(len(prof))])
        if len(prof) < 2 or (np.diff(prof[:, 0]) <= 0).any():
            raise SystemExit(f'hole {n}: fairway profile needs two or more rows with "along" increasing')
        at = np.arange(prof[0, 0], prof[-1, 0] + .1, 2.0)
        w, o = PchipInterpolator(prof[:, 0], prof[:, 1])(at), PchipInterpolator(prof[:, 0], prof[:, 2])(at)
        u = rng.uniform(0, 6.28, 4)                       # mowers do not cut with a ruler
        w = w * (1 + .05 * np.sin(at / 31 + u[0]) + .035 * np.sin(at / 17 + u[1]))
        o = o + .04 * w * np.sin(at / 41 + u[2])
        ends = np.clip(np.minimum(at - at[0], at[-1] - at) / np.maximum(w / 2, 1), 0, 1)
        w = w * np.sqrt(np.clip(1 - (1 - ends) ** 2, .02, 1))
        shape = largest(unary_union([Point(line.at(p, q)).buffer(max(.6, r / 2), 10) for p, q, r in zip(at, o, w)]).buffer(6).buffer(-6).buffer(-3).buffer(3)).simplify(.15)
        add('fairways', f'hole-{n}-fairway' + ('' if j == 0 else f'-{j + 1}'), shape, hole=n, edge='designed')
greens = {h['number']: h['_green'] for h in HOLES}
pads = unary_union([s.buffer(3) for h in HOLES for s, _ in h['_tees']] + [g.buffer(5) for g in greens.values()])

wet = []
for k, w in enumerate(D.get('water', [])):
    host = next((h for h in HOLES if h['number'] == w.get('hole')), None)
    if 'line' in w:
        pts = [lines[host['number']].at(*p) for p in w['line']] if host else w['line']
        wet.append((w, LineString(rounded(pts, False, 3)), host))
    else:
        shape = placed(host, w, None, origin_of(host, w)) if host else polygon(rounded(w['outline'])) if 'outline' in w else Polygon(np.array(w['at']) + rounded(oval(w['size'], w.get('shape', 'kidney'), .1), passes=1))
        for i in w.get('islands', []):
            shape = shape.difference(polygon(rounded([lines[host['number']].at(*p) for p in i] if host else i)))
        wet.append((w, largest(shape.difference(pads)) if w.get('trimToGolf', True) else shape, host))

# 2. Fairways: take the small lumps out of the ground, keep its big shapes.
soft = ndimage.gaussian_filter(H, 11 / cell)
for f in F['fairways']:
    s = polygon_of(f)
    at, X, Z = window(s, 30)
    w = .8 * smoothstep(1 - signed(s, X, Z) / 22)
    H[at] = H[at] * (1 - w) + soft[at] * w
for h in HOLES:
    for q in h.get('mounds', []):
        s = placed(h, {'size': [30, 14]} | q, None, origin_of(h, q))
        grow = max(6, abs(q['heightM']) * 4)
        at, X, Z = window(s, grow)
        d = signed(s, X, Z)
        H[at] += q['heightM'] * smoothstep(.5 - d / (2 * grow * .6 + 1e-6))

# 3. Tees, then greens.
for h in HOLES:
    line = lines[h['number']]
    for s, t in h['_tees']:
        at, X, Z = window(s, 26)
        d = signed(s, X, Z)
        level = float(np.percentile(H[at][d < 1], 70)) + t.get('raiseM', .5)
        aim = np.array(line.at(30)) - np.array([s.centroid.x, s.centroid.y])
        aim = aim / max(np.hypot(*aim), 1e-6)
        pad = level - .01 * ((X - s.centroid.x) * aim[0] + (Z - s.centroid.y) * aim[1])
        reach = np.clip(np.abs(pad - H[at]) * 4.5, 4, max(4.5, min(25, t.get('bankM', 25))))
        w = smoothstep(1 - (d - 1) / reach)
        H[at] = H[at] * (1 - w) + pad * w
TOWARD = {'front': 180, 'back': 0, 'right': 90, 'left': 270}
for h in HOLES:
    n, line, g, s = h['number'], lines[h['number']], h.get('green', {}), h['_green']
    at, X, Z = window(s, 45)
    d = signed(s, X, Z)
    centre, face = line.at(line.length), line.heading(line.length)
    right = np.array([-face[1], face[0]])
    u = (X - centre[0]) * face[0] + (Z - centre[1]) * face[1]            # toward the back of the green
    v = (X - centre[0]) * right[0] + (Z - centre[1]) * right[1]          # toward its right
    tilt = {'percent': 2, 'toward': 'front'} | g.get('tilt', {})
    t = math.radians(TOWARD.get(tilt['toward'], tilt['toward']))
    under = H[at][d < 0]
    surface = float(np.median(under)) + g.get('raiseM', .6) - tilt['percent'] / 100 * (u * math.cos(t) + v * math.sin(t))
    for c in g.get('contours', []):
        kind, high = c['kind'], c['heightM']
        if kind in ('ridge', 'swale'):
            way = LineString(c['points'])
            px = np.column_stack([u.ravel(), v.ravel()])
            far = distance(way, points(px)).reshape(u.shape)
            surface = surface + (high if kind == 'ridge' else -abs(high)) * np.exp(-(far / (c.get('widthM', 8) * .6)) ** 2)
        elif kind in ('mound', 'hollow'):
            far = np.hypot(u - c['at'][0], v - c['at'][1])
            surface = surface + (high if kind == 'mound' else -abs(high)) * np.exp(-(far / (c.get('widthM', 12) * .5)) ** 2)
        elif kind == 'tier':                              # ground beyond a line through "at", facing "toward", is higher
            q = math.radians(TOWARD.get(c.get('toward', 'back'), c.get('toward', 'back')))
            past = (u - c['at'][0]) * math.cos(q) + (v - c['at'][1]) * math.sin(q)
            surface = surface + high * smoothstep(past / c.get('rampM', 6) + .5)
        elif kind == 'falseFront':
            edge = u - float(u[d < 0].min())
            surface = surface - abs(high) * smoothstep(1 - edge / c.get('depthM', 7))
        else:
            raise SystemExit(f'hole {n}: green contour "{kind}" is not ridge, swale, mound, hollow, tier or falseFront')
    rim = np.clip(np.abs(surface - H[at]) * g.get('tieIn', 5), 8, 42)
    w = smoothstep(1 - (d - 1.5) / rim)
    H[at] = H[at] * (1 - w) + surface * w

# 4. Water.
sea = land.manifest.get('sea')
gx, gz = X0 + np.arange(H.shape[1]) * cell, Z0 + np.arange(H.shape[0]) * cell
if sea is not None:
    under = ndimage.binary_opening(natural <= sea, iterations=2)
    for g, _ in raster_shapes(under.astype(np.uint8), mask=under, transform=Affine(cell, 0, X0 - cell / 2, 0, cell, Z0 - cell / 2)):
        s = Polygon(g['coordinates'][0], [r for r in g['coordinates'][1:] if Polygon(r).area > 12])
        if s.area > 2000:
            s = s.buffer(cell).buffer(-cell).simplify(.7 * cell).difference(pads)
            add('water', f'sea-{len(F["water"]) + 1}', largest(s), name='sea', hole=None, surfaceM=round(sea, 2), depthM=round(float(sea - natural.min()), 1), depthStatus='carved in the elevation')
for k, (w, s, host) in enumerate(wet):
    name = w.get('id', f'water-{k + 1}')
    deep = w.get('depthM', 2.2 if s.geom_type == 'Polygon' else .7)
    if s.geom_type == 'LineString':
        wide = w.get('widthM', 3)
        along = np.arange(0, s.length, cell)
        pts = np.array([s.interpolate(q).coords[0] for q in along])
        bed = ndimage.map_coordinates(ndimage.gaussian_filter(H, 3 / cell), [(pts[:, 1] - Z0) / cell, (pts[:, 0] - X0) / cell], order=1, mode='nearest')
        if bed[-1] > bed[0]:
            warnings.append(f'{name}: written from its low end; the line should run downstream')
            bed = np.minimum.accumulate(bed[::-1])[::-1]
        else:
            bed = np.minimum.accumulate(bed)
        bed = ndimage.gaussian_filter1d(bed, 12 / cell, mode='nearest')
        at, X, Z = window(s, 30)
        _, near = cKDTree(pts).query(np.column_stack([X.ravel(), Z.ravel()]))
        level = bed[near].reshape(X.shape) - .35
        d = signed(s.buffer(wide / 2), X, Z)
        cut = np.where(d < 0, level - deep * smoothstep(-d / max(wide * .4, .8)), level + .1 + np.maximum(d, 0) * w.get('bank', .45))
        H[at] = np.where(d < 0, cut, np.minimum(H[at], cut))
        F['streams'].append({'id': name, 'status': DESIGNED, 'line': [[round(float(x), 2), round(float(z), 2)] for x, z in s.simplify(.3).coords], 'widthM': wide, 'widthStatus': DESIGNED,
                             'surfaceM': [round(float(np.interp(s.project(Point(p)), along, bed)) - .35, 2) for p in s.simplify(.3).coords], 'depthM': deep})
        continue
    if s.is_empty or s.area < 20:
        warnings.append(f'{name}: nothing left of it after keeping clear of tees and greens')
        continue
    at, X, Z = window(s, 70)
    d = signed(s, X, Z)
    shore = H[at][(d > 0) & (d < 4)]
    level = w.get('levelM', round(float(np.percentile(shore, 12)) - .35, 2))
    steep = {'natural': .16, 'steep': .55, 'wall': 4.0}[w.get('bank', 'natural')]
    floor = level - deep * smoothstep(-d / max(3.0, min(14, math.sqrt(s.area) / 5)))
    tight = signed(pads, X, Z) if not pads.is_empty else np.full(d.shape, 99.)
    cut = np.where(d < 0, floor, np.maximum(np.minimum(H[at], level + .25 + d * np.where(tight < 6, 1.2, steep)), level + .25 * smoothstep(d)))
    hold = level + .45 + .02 * d                          # low shores are built up to hold the water in
    lift = np.where((d >= 0) & (cut < hold), (hold - cut) * smoothstep(1 - (d - 8) / 22), 0)
    if lift.max() > 3:
        warnings.append(f'{name}: needs a dam {lift.max():.1f} m high; move it to lower ground or set levelM')
    H[at] = cut + lift
    nearest = min(lines, key=lambda q: lines[q].shape.distance(s))
    add('water', name, s, name=w.get('name'), hole=host['number'] if host else nearest if lines[nearest].shape.distance(s) < 60 else None, surfaceM=level, depthM=deep, depthStatus='carved in the elevation', why=w.get('why'))

for k, q in enumerate(D.get('land', {}).get('rocks', [])):  # already in the ground's shape; listed so an engine can dress them
    s = rock_shape(q, lines)
    F.setdefault('rocks', [])
    add('rocks', q.get('id', f'rock-{k + 1}'), s, hole=q.get('hole'), heightM=q['heightM'])

# 5. Bunkers, cut into the finished surfaces.
all_greens = unary_union(list(greens.values()))
lakes = unary_union([polygon_of(f) for f in F['water']]) if F['water'] else Polygon()
for h in HOLES:
    n, line = h['number'], lines[h['number']]
    for k, q in enumerate(h.get('bunkers', [])):
        kind = q.get('kind', 'bunker')
        size = q.get('size', [4.5, 4] if kind == 'pot' else [40, 22] if kind == 'waste' else [15, 8])
        r = np.random.default_rng(int(D.get('seed', 1)) * 1000 + n * 50 + k)
        lobes = q.get('lobes', 1 if kind == 'pot' else max(1, min(6, round(max(size) / max(min(size), 1) * 1.5))))
        s = placed(h, q | {'size': size}, None if 'outline' in q else blob(size, lobes, r) if size[0] >= size[1] else polygon(np.array(blob(size[::-1], lobes, r).exterior.coords)[:-1, ::-1]), origin_of(h, q))
        clear = largest(s.difference(all_greens.buffer(1.6)).difference(lakes.buffer(1.5)))
        if clear.area < .6 * s.area:
            warnings.append(f'hole {n} bunker {k + 1}: mostly on a green or in water; moved nothing, cut what was left')
        s = largest(clear.buffer(-.4).buffer(.4))
        if s.is_empty or s.area < 4:
            continue
        deep = q.get('depthM', {'pot': 1.6, 'waste': .5}.get(kind, 1.1))
        at, X, Z = window(s, 14)
        d = signed(s, X, Z)
        here = ndimage.gaussian_filter(H[at], 1.5 / cell)
        rim = float(np.percentile(H[at][(d > 0) & (d < 2.5)], 35))
        wall = deep * {'pot': .45, 'waste': 4}.get(kind, 1.5)
        floor = .45 * here + .55 * rim - deep
        lip = q.get('lipM', {'pot': .1, 'waste': 0}.get(kind, .25))
        c = s.centroid
        away = ((X - c.x) * line.heading(origin_of(h, q) + q.get('along', 0))[0] + (Z - c.y) * line.heading(origin_of(h, q) + q.get('along', 0))[1]) / (max(size) / 2)
        H[at] += lip * smoothstep(.5 + away) * np.exp(-((d - 1.2) / 2.2) ** 2) * (d > -1.5) * smoothstep(signed(all_greens, X, Z) / 2 if not all_greens.is_empty else 1)
        w = smoothstep(-d / max(wall, .8 * cell))
        H[at] = np.where(d < 0, H[at] * (1 - w) + np.minimum(H[at], floor) * w, H[at])
        extra = dict(hole=n, depthM=deep, depthStatus='carved in the elevation', kind=kind, why=q.get('why'), along=round(origin_of(h, q) + q.get('along', 0), 1), side=q.get('side'))
        add('sand' if kind == 'waste' else 'bunkers', f'hole-{n}-{"waste" if kind == "waste" else "bunker"}-{k + 1}', s, **extra)
H[...] = np.maximum(H, natural.min() - 30)
if sea is not None:                                       # tees, greens and bunkers may have been built out over the water's edge
    F['water'] = [f for f in F['water'] if f.get('name') != 'sea']
    under = ndimage.binary_opening(H <= sea, iterations=2)
    for g, _ in raster_shapes(under.astype(np.uint8), mask=under, transform=Affine(cell, 0, X0 - cell / 2, 0, cell, Z0 - cell / 2)):
        s = Polygon(g['coordinates'][0], [r for r in g['coordinates'][1:] if Polygon(r).area > 12])
        if s.area > 2000:
            add('water', f'sea-{len(F["water"]) + 1}', largest(s.simplify(.7 * cell)), name='sea', hole=None, surfaceM=round(sea, 2), depthM=round(float(sea - natural.min()), 1), depthStatus='carved in the elevation')
low = math.floor(H.min())
work.terrain_file.parent.mkdir(parents=True, exist_ok=True)
(H - low).astype('<f4').tofile(work.terrain_file.parent / 'heights.f32')
m = dict(land.manifest)
m['grid'] = m['grid'] | {'heightOriginM': low, 'minM': float(H.min()), 'maxM': float(H.max())}
write(work.terrain_file, m)
height = lambda x, z: round(float(ndimage.map_coordinates(H, [[(z - Z0) / cell], [(x - X0) / cell]], order=1, mode='nearest')[0]), 2)

# 6. Pins: every quiet spot a hole could be cut, well apart, the widest first.
slope_z, slope_x = np.gradient(ndimage.gaussian_filter(H, .7 / cell), cell)
slope = np.hypot(slope_x, slope_z)
for h in HOLES:
    f = next(q for q in F['greens'] if q['hole'] == h['number'])
    s = h['_green']
    at, X, Z = window(s, 2)
    d = signed(s, X, Z)
    quiet = ndimage.maximum_filter(slope[at], footprint=np.hypot(*np.mgrid[-2:3, -2:3]) <= 2.2)
    ok = (d < -3.5) & (quiet < .036)
    if h.get('green', {}).get('pin'):
        p = lines[h['number']].at(lines[h['number']].length + h['green']['pin'][0], h['green']['pin'][1])
        pins, status = [p], 'designed'
    else:
        pins, status = [], 'the quietest spot found on the green'
    score = np.where(ok, -d - 60 * quiet, -1e9)
    while len(pins) < 8 and score.max() > -1e8:
        i = np.unravel_index(int(np.argmax(score)), score.shape)
        pins.append(np.array([X[i], Z[i]]))
        for p in pins:
            score = np.where(np.hypot(X - p[0], Z - p[1]) < 5.5, -1e9, score)
    f['pinnableShare'] = round(float(ok.sum() / max((d < 0).sum(), 1)), 2)
    if not pins:
        warnings.append(f"hole {h['number']}: nowhere quiet enough for a pin; calm the green's tilt or contours")
        pins, status = [np.array([s.representative_point().x, s.representative_point().y])], 'no quiet spot: middle of the green'
    f['pins'] = [[round(float(p[0]), 2), round(float(p[1]), 2), height(*p)] for p in pins]
    f['pin'], f['pinStatus'] = f['pins'][0], status
for kind in ('tees', 'greens', 'bunkers', 'fairways'):
    for f in F[kind]:
        s = polygon_of(f)
        at, X, Z = window(s, 1)
        inside = contains_xy(s, X, Z)
        f['elevationM'] = round(float(np.median(H[at][inside])) if inside.any() else height(s.centroid.x, s.centroid.y), 2)
golf = unary_union([polygon_of(f) for k in ('fairways', 'greens', 'tees') for f in F[k]])
band = golf.buffer(D.get('roughM', 14)).difference(lakes)
for k, g in enumerate(sorted((g for g in getattr(band, 'geoms', [band]) if g.geom_type == 'Polygon' and g.area > 60), key=lambda g: -g.area)):
    add('rough', f'rough-{k + 1}', g.simplify(.4))
for h in HOLES:
    for k, q in enumerate(h.get('beds', [])):
        add('flowerBeds', f"hole-{h['number']}-bed-{k + 1}", largest(placed(h, {'size': [12, 5]} | q, None, origin_of(h, q)).difference(golf)), hole=h['number'], plants=q.get('plants'))
if D.get('range'):
    r = D['range']
    p, t = np.array(r['at'], float), math.radians(r.get('towardDeg', 0))
    d = np.array([math.sin(t), -math.cos(t)])
    q = oval(r.get('size', [270, 90]), 'square', .02)
    add('drivingRange', 'range', polygon(p + (q[:, :1] + r.get('size', [270, 90])[0] / 2) * d + q[:, 1:] * np.array([-d[1], d[0]])))

# 7. Buildings.
buildings = []
house = D.get('clubhouse')
for k, b in enumerate(([house | {'name': house.get('name', 'Clubhouse'), 'use': 'clubhouse'}] if house else []) + D.get('buildings', [])):
    w, dd = b.get('size', [42, 18])
    t = math.radians(b.get('angle', 0))
    ring = np.array([[-w / 2, -dd / 2], [w / 2, -dd / 2], [w / 2, dd / 2], [-w / 2, dd / 2]]) @ np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]]) + b['at']
    s = polygon(ring)
    at, X, Z = window(s, 14)
    d = signed(s, X, Z)
    if golf.intersects(s):
        warnings.append(f"{b.get('name', 'building')} stands on the golf")
    level = float(np.median(H[at][d < 0]))
    w = smoothstep(1 - (d - 2) / 11)
    H[at] = H[at] * (1 - w) + level * w
    buildings.append({'id': f'building-{k + 1}', 'name': b.get('name'), 'use': b.get('use'), 'outline': [[round(float(x), 2), round(float(z), 2)] for x, z in ring], 'baseM': round(level, 2),
                      'heightM': b.get('heightM', 8), 'heightStatus': DESIGNED, 'onProperty': True, 'roofRgb': b.get('roofRgb')})
    buildings[-1] = {k: v for k, v in buildings[-1].items() if v is not None}
(H - low).astype('<f4').tofile(work.terrain_file.parent / 'heights.f32')

# 8. Cart paths: the cheapest dry way from each tee past the landing area to the green and on.
if D.get('cartPaths', True):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    q = 5
    fences = {3: F['greens'] + F['tees'], 2: F['bunkers'] + F['sand'], 1: F['fairways']}
    for i, h in enumerate(HOLES):
        line, n = lines[h['number']], h['number']
        nxt = HOLES[i + 1] if i + 1 < len(HOLES) else None
        end = lines[nxt['number']].at(-4, 9) if nxt else np.array(house['at']) + [0, 24] if house else line.at(line.length + 25, 20)
        area = LineString([*line.shape.coords, tuple(end)]).buffer(80).envelope
        gx0, gz0, gx1, gz1 = area.bounds
        xs, zs = np.arange(gx0, gx1, q), np.arange(gz0, gz1, q)
        GX, GZ = np.meshgrid(xs, zs)
        cost = np.ones(GX.shape)
        for weight, group in ((60, [g for g in F['greens'] + F['tees']]), (40, F['bunkers'] + F['sand']), (14, F['fairways']), (90, F['water']), (200, buildings)):
            for f in group:
                s = polygon_of(f).buffer({60: 7, 40: 3, 14: 5, 90: 4, 200: 5}[weight])
                if s.intersects(area):
                    cost = np.maximum(cost, np.where(contains_xy(s, GX, GZ), weight, 0))
        for f in F['streams']:
            s = LineString(f['line']).buffer(f['widthM'] / 2 + 2)
            if s.intersects(area):
                cost = np.maximum(cost, np.where(contains_xy(s, GX, GZ), 9, 0))
        ground_h = ndimage.map_coordinates(H, [(GZ - Z0) / cell, (GX - X0) / cell], order=1, mode='nearest')
        if not SHORE.is_empty:                            # carts stay on the land they start from; an island green has no path
            dry = ~contains_xy(SHORE.buffer(-5), GX, GZ)
            cost = np.where(dry, cost, 400)
            ashore = ndimage.label(dry)[0]
        rows, cols = GX.shape
        idx = np.arange(rows * cols).reshape(rows, cols)
        I, J, V = [], [], []
        for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
            A = idx[:rows - dr, max(0, -dc):cols - max(0, dc)]
            B = idx[dr:, max(0, dc):cols + min(0, dc)]
            far = q * math.hypot(dr, dc)
            rise = np.abs(ground_h.ravel()[A] - ground_h.ravel()[B]) / far
            c = far * (cost.ravel()[A] + cost.ravel()[B]) / 2 * (1 + (rise / .10) ** 2)
            I += [A.ravel(), B.ravel()]; J += [B.ravel(), A.ravel()]; V += [c.ravel(), c.ravel()]
        graph = coo_matrix((np.concatenate(V), (np.concatenate(I), np.concatenate(J))), shape=(rows * cols,) * 2).tocsr()
        cellof = lambda p: int(np.clip(round((p[1] - gz0) / q), 0, rows - 1)) * cols + int(np.clip(round((p[0] - gx0) / q), 0, cols - 1))
        hand = h.get('pathSide') or (1 if line.locate(*end)[1] >= 0 else -1)
        hand = {'left': -1, 'right': 1}.get(hand, hand)
        half = 26 if h.get('par', 4) > 3 else 20
        stops = [line.at(-4, 9 * 1)] + [line.at(p, hand * half) for p in (np.arange(150, line.length - 60, 130) if h.get('par', 4) > 3 else [])] + [line.at(line.length, hand * (h['_green'].length / 6.28 + 12)), end]
        if not SHORE.is_empty:
            home = ashore.ravel()[cellof(stops[0])]
            stops = [p for p in stops if home and ashore.ravel()[cellof(p)] == home]
        way = []
        for p, r in zip(stops, stops[1:]):
            _, back = dijkstra(graph, indices=cellof(p), return_predecessors=True)
            j, leg = cellof(r), []
            while j >= 0:
                leg.append(j)
                j = back[j]
            way += leg[::-1]
        kept, where = [], {}
        for j in way:                                     # drop the there-and-back spurs between stops
            if j in where:
                for gone in kept[where[j] + 1:]:
                    where.pop(gone)
                kept = kept[:where[j] + 1]
            else:
                where[j] = len(kept)
                kept.append(j)
        pts = np.array([[GX.ravel()[j], GZ.ravel()[j]] for j in kept])
        if len(pts) < 4:
            continue
        path = LineString(rounded(LineString(pts).simplify(4).coords, False, 3)).simplify(.25)
        over = path.intersection(unary_union([polygon_of(f) for f in F['water']] + [LineString(f['line']).buffer(f['widthM'] / 2 + .5) for f in F['streams']])) if F['water'] or F['streams'] else None
        F['cartPaths'].append({'id': f'hole-{n}-path', 'status': DESIGNED, 'hole': n, 'line': [[round(x, 2), round(z, 2)] for x, z in path.coords], 'widthM': D.get('pathWidthM', 2.4), 'widthStatus': DESIGNED, 'surface': D.get('pathSurface', 'concrete')})
        for k, g in enumerate(getattr(over, 'geoms', [over]) if over is not None and not over.is_empty else []):
            if g.geom_type == 'LineString' and 1 < g.length < 90:
                add('bridges', f'hole-{n}-bridge-{k + 1}', g.buffer(1.6, cap_style=2).union(LineString([g.interpolate(0), g.interpolate(g.length)]).buffer(1.6, cap_style=3)).convex_hull if g.length < 25 else g.buffer(1.7), hole=n)

played = unary_union([polygon_of(f) for k in ('tees', 'greens', 'fairways', 'bunkers') for f in F[k]] + [q.shape for q in lines.values()]).buffer(D.get('boundsM', 70)).bounds
gmax = (X0 + (H.shape[1] - 1) * cell, Z0 + (H.shape[0] - 1) * cell)
bounds = {'minX': max(math.ceil(X0 + 2), math.floor(played[0])), 'minZ': max(math.ceil(Z0 + 2), math.floor(played[1])), 'maxX': min(math.floor(gmax[0] - 2), math.ceil(played[2])), 'maxZ': min(math.floor(gmax[1] - 2), math.ceil(played[3]))}

outside = [f['id'] for f in F.get('rocks', []) if not box(bounds['minX'], bounds['minZ'], bounds['maxX'], bounds['maxZ']).intersects(polygon_of(f))]
if outside:
    warnings.append(f"{', '.join(outside)} lie outside the exported area, so they are listed but not in its rasters: raise boundsM ({D.get('boundsM', 70)}) if you want them")

# 9. Planting.
trees = []
P = {'cover': 0, 'mix': [{'species': None, 'share': 1, 'heightM': [8, 16]}]} | D.get('planting', {})
if not a.no_trees:
    mix = P['mix']
    step = 4
    X, Z = np.meshgrid(np.arange(X0 + 4, gmax[0] - 4, step), np.arange(Z0 + 4, gmax[1] - 4, step))
    h4 = ndimage.map_coordinates(H, [(Z - Z0) / cell, (X - X0) / cell], order=1)
    cover = np.full(X.shape, float(P.get('cover', .5)))
    grain = noise(np.random.default_rng(int(D.get('seed', 1)) + 5), X.shape, P.get('clumpM', 90) / step) + .5 * noise(np.random.default_rng(int(D.get('seed', 1)) + 6), X.shape, P.get('clumpM', 90) / 3 / step)
    cover = np.where(cover >= .98, 1, np.where(cover <= .02, 0, smoothstep((np.argsort(np.argsort(-grain, axis=None)).reshape(X.shape) / X.size - cover) / -.12 + .5)))
    def on(shape, grow=0):
        s = shape.buffer(grow) if grow else shape
        return contains_xy(s, X, Z)
    for s in P.get('stands', []) + [q | {'hole': h['number']} for h in HOLES for q in h.get('stands', [])]:
        host = next((h for h in HOLES if h['number'] == s.get('hole')), None)
        shape = placed(host, {'size': [60, 25]} | s, None, origin_of(host, s)) if host else polygon(rounded(s['outline']))
        cover = np.where(on(shape), s.get('cover', .9), cover)
    for s in P.get('clearings', []):
        cover = np.where(on(polygon(rounded(s))), 0, cover)
    # Golf keeps its room: the strip beside play, the tee shot's widening view, greens and water's edge.
    keep = [polygon_of(f).buffer(P.get('fairwayClearM', 9)) for f in F['fairways']] + [polygon_of(f).buffer(P.get('greenClearM', 13)) for f in F['greens']] + [polygon_of(f).buffer(8) for f in F['tees']]
    keep += [polygon_of(f).buffer(4) for k in ('bunkers', 'sand', 'flowerBeds', 'drivingRange') for f in F[k]] + [polygon_of(f).buffer(P.get('shoreClearM', 5)) for f in F['water']] + [polygon_of(b).buffer(9) for b in buildings]
    keep += [LineString(f['line']).buffer(f['widthM'] / 2 + 2) for f in F['cartPaths'] + F['streams']]
    for h in HOLES:
        line = lines[h['number']]
        first = min(line.length, 250)
        for s, t in h['_tees']:
            c, e = np.array([s.centroid.x, s.centroid.y]), line.at(max(line.locate(s.centroid.x, s.centroid.y)[0] + 40, min(first, line.length)))
            d = (e - c) / max(np.hypot(*(e - c)), 1)
            r = np.array([-d[1], d[0]])
            keep.append(Polygon([c - r * 7 - d * 4, c + r * 7 - d * 4, e + r * 17, e - r * 17]))
        keep.append(line.shape.buffer(P.get('corridorM', 16)))
    for c in P.get('views', []):                          # sight lines to keep open, as [from, to, width]
        keep.append(LineString(c[:2]).buffer(c[2] / 2))
    shut = unary_union(keep)
    cover = np.where(on(shut), 0, cover)
    if sea is not None:
        cover = np.where(h4 < sea + P.get('aboveSeaM', 2.5), 0, cover)
        inland = ndimage.distance_transform_edt(natural[::max(1, int(step / cell)), ::max(1, int(step / cell))] > sea) * max(1, int(step / cell)) * cell
        inland = cv2.resize(inland.astype('f4'), X.shape[::-1])
        cover = cover * smoothstep(inland / P.get('saltM', 60))
    r = np.random.default_rng(int(D.get('seed', 1)) + 9)
    wetness = -(h4 - ndimage.gaussian_filter(h4, 60 / step))
    rank = lambda q: (np.argsort(np.argsort(q, axis=None)).reshape(q.shape) / q.size)
    prefer = {'low': rank(wetness), 'high': 1 - rank(wetness), 'any': np.full(X.shape, .5), 'edge': rank(-np.abs(cover - .5)), 'water': None}
    if any(s.get('where') == 'water' for s in mix):
        src = np.ones(X.shape, bool)
        for f in F['water'] + F['streams']:
            src &= ~on((polygon_of(f) if 'outline' in f else LineString(f['line'])).buffer(step))
        prefer['water'] = np.exp(-ndimage.distance_transform_edt(src) * step / 25) if not src.all() else np.zeros(X.shape)
    weights = np.stack([s['share'] * (.12 + prefer[s.get('where', 'any')] ** 2 * 3) for s in mix])
    weights = np.cumsum(weights / weights.sum(0), 0)
    crowd = P.get('spacing', .62)                         # share of the two crown radii kept between trunks
    area = step * step
    mean_r = sum(s['share'] * np.mean(s['heightM']) * s.get('crownOfHeight', .26) for s in mix) / sum(s['share'] for s in mix)
    tries = int(cover.sum() * area / (math.pi * (mean_r * crowd) ** 2) * 3.2)
    cells = r.choice(X.size, size=min(tries, 400000), p=(cover / cover.sum()).ravel()) if cover.sum() > 0 else []
    x, z = X.ravel()[cells] + r.uniform(-step / 2, step / 2, len(cells)), Z.ravel()[cells] + r.uniform(-step / 2, step / 2, len(cells))
    kind = (r.random(len(cells))[None] > weights.reshape(len(mix), -1)[:, cells]).sum(0) if len(cells) else np.array([], int)
    tall = np.empty(len(cells))
    crown = np.empty(len(cells))
    for k, s in enumerate(mix):
        q = kind == k
        lo, hi = s['heightM']
        tall[q] = lo + (hi - lo) * r.beta(2.2, 1.8, q.sum())
        crown[q] = tall[q] * s.get('crownOfHeight', .26) * r.uniform(.82, 1.18, q.sum())
    order = np.argsort(-crown * r.uniform(.7, 1, len(crown)))
    grid, size = {}, max(3.0, 2 * crowd * (crown.max() if len(crown) else 3))
    planted = []
    for h in HOLES:                                       # single trees the design asks for by name
        for t in h.get('trees', []):
            s = next((s for s in mix if s['species'] == t.get('species')), mix[0])
            p = lines[h['number']].at(origin_of(h, t) + t['along'], t['side'])
            hh = t.get('heightM', s['heightM'][1])
            planted.append((p[0], p[1], hh, t.get('crownRadiusM', hh * s.get('crownOfHeight', .26)), mix.index(s), t.get('why', 'placed')))
    for p in planted:
        grid.setdefault((int(p[0] // size), int(p[1] // size)), []).append(p[:2] + (p[3],))
    ok = ~contains_xy(shut, x, z) if len(cells) else []
    for i in order:
        if not ok[i]:
            continue
        gi, gj, rad, fine = int(x[i] // size), int(z[i] // size), crown[i], True
        for u in (gi - 1, gi, gi + 1):
            for v in (gj - 1, gj, gj + 1):
                for q in grid.get((u, v), ()):
                    if (q[0] - x[i]) ** 2 + (q[1] - z[i]) ** 2 < (crowd * (q[2] + rad)) ** 2:
                        fine = False
                        break
                if not fine:
                    break
            if not fine:
                break
        if fine:
            grid.setdefault((gi, gj), []).append((x[i], z[i], rad))
            planted.append((x[i], z[i], tall[i], rad, kind[i], None))
    if len(planted) > P.get('limit', 60000):
        warnings.append(f"{len(planted)} trees: more than planting.limit; the far ones were left out")
        planted.sort(key=lambda p: min(q.shape.distance(Point(p[0], p[1])) for q in lines.values()))
        planted = planted[:P.get('limit', 60000)]
    heights = ndimage.map_coordinates(H, [[(p[1] - Z0) / cell for p in planted], [(p[0] - X0) / cell for p in planted]], order=1, mode='nearest') if planted else []
    for k, (p, g) in enumerate(zip(planted, heights)):
        s = mix[int(p[4])]
        t = {'id': f'tree-{k + 1:05d}', 'x': round(float(p[0]), 2), 'z': round(float(p[1]), 2), 'groundM': round(float(g), 2), 'heightM': round(float(p[2]), 1), 'crownRadiusM': round(float(p[3]), 2),
             'shape': s.get('shape', 'rounded'), 'species': s['species'], 'inBounds': bool(bounds['minX'] <= p[0] <= bounds['maxX'] and bounds['minZ'] <= p[1] <= bounds['maxZ'])}
        if p[5]:
            t['why'] = p[5]
        trees.append(t)
    # Where crowns close over, the ground is woodland.
    mask = np.zeros(H.shape, np.uint8)
    for t in trees:
        cv2.circle(mask, (int(round((t['x'] - X0) / cell)), int(round((t['z'] - Z0) / cell))), max(1, int(round((t['crownRadiusM'] + 1.5) / cell))), 1, -1)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(9 / cell) | 1,) * 2)
    mask = cv2.morphologyEx(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k), cv2.MORPH_OPEN, k)
    for c in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        if len(c) > 3 and cv2.contourArea(c) * cell ** 2 > 700:
            s = largest(polygon(np.column_stack([gx[c[:, 0, 0]], gz[c[:, 0, 1]]])).simplify(1.2).difference(golf.buffer(3)))
            if s.area > 500:
                add('woods', f'wood-{len(F["woods"]) + 1}', s)

# 9b. What covers the ground between holes: bare rock where it is steep, low scrub in drifts.
room = unary_union([polygon_of(f).buffer(r) for k, r in (('tees', 3), ('greens', 6), ('fairways', 3), ('bunkers', 1.5), ('sand', 1), ('flowerBeds', 1), ('drivingRange', 2)) for f in F[k]]
                   + [polygon_of(f).buffer(.3) for f in F['water']] + [polygon_of(b).buffer(3) for b in buildings] + [LineString(f['line']).buffer(f['widthM'] / 2 + .8) for f in F['cartPaths'] + F['streams']])
x0, z0, x1, z1 = bounds['minX'], bounds['minZ'], bounds['maxX'], bounds['maxZ']
step = 2.0
X, Z = np.meshgrid(np.arange(x0 + step / 2, x1, step), np.arange(z0 + step / 2, z1, step))
look = lambda field: ndimage.map_coordinates(field, [(Z - Z0) / cell, (X - X0) / cell], order=1, mode='nearest')
h2, steep = look(H), look(np.hypot(*np.gradient(ndimage.gaussian_filter(H, 1.2 / cell), cell)))
open_ground = ~contains_xy(room, X, Z) & ((h2 > sea + .3) if sea is not None else True)


def patches(mask, least):
    """Outlines of the mask's patches of at least `least` square metres, corners rounded."""
    for g, _ in raster_shapes(mask.astype(np.uint8), mask=mask, transform=Affine(step, 0, x0, 0, step, z0)):
        s = polygon_of({'outline': g['coordinates'][0][:-1], 'inner': [r[:-1] for r in g['coordinates'][1:]]}).buffer(step).buffer(-1.6 * step).buffer(.8 * step).difference(room)
        for q in getattr(s, 'geoms', [s]):
            if q.geom_type == 'Polygon' and q.area >= least:
                yield q.simplify(.4)


rocky = ndimage.binary_closing(steep > math.tan(math.radians(D.get('rockAboveDeg', 38)))) & open_ground
for s in patches(rocky, 40):
    inside_ = contains_xy(s, X, Z)
    if not inside_.any() or np.ptp(h2[inside_]) < 3:
        continue
    gz_, gx_ = np.gradient(h2, step)
    add('cliffs', f'cliff-{len(F.setdefault("cliffs", [])) + 1}', s, heightM=round(float(np.ptp(h2[inside_])), 1),
        facesDeg=round(math.degrees(math.atan2(-gx_[inside_].mean(), gz_[inside_].mean())) % 360))
S = {'cover': {'heath': .3, 'dunes': .2, 'desert': .15, 'forest': .2, 'prairie': .05}.get(P.get('ground') or D.get('land', {}).get('style'), 0), 'heightM': [.4, 1.2], 'patchM': 14} | (P.get('scrub') or {})
thick = np.full(X.shape, float(S['cover']))
for s in S.get('areas', []):
    host = next((h for h in HOLES if h['number'] == s.get('hole')), None)
    shape = placed(host, {'size': [60, 25]} | s, None, origin_of(host, s)) if host else polygon(rounded(s['outline']))
    thick = np.where(contains_xy(shape, X, Z), s.get('cover', .7), thick)
if thick.max() > 0:
    r = np.random.default_rng(int(D.get('seed', 1)) + 17)
    drift = noise(r, X.shape, S['patchM'] / step) + .6 * noise(r, X.shape, S['patchM'] * 4 / step)
    ranked = np.argsort(np.argsort(drift, axis=None)).reshape(X.shape) / X.size
    for s in patches((ranked > 1 - thick) & open_ground & ~rocky, 10):
        lo, hi = S['heightM']
        add('scrub', f'scrub-{len(F.setdefault("scrub", [])) + 1}', s, heightM=round(float(lo + (hi - lo) * r.beta(2, 2)), 2), species=S.get('species'))

# 10. Write it all down.
site = read(work.site_file) if work.site_file.exists() else {}
src = land.manifest['source']
holes = []
for h in HOLES:
    n, line = h['number'], lines[h['number']]
    holes.append({'number': n, 'name': h.get('name'), 'par': h.get('par'), 'strokeIndex': h.get('strokeIndex'), 'id': f'hole-{n}', 'route': [[round(float(x), 2), round(float(z), 2), height(x, z)] for x, z in h['route']],
                  'lengthM': round(LineString(h['route']).length, 1), 'green': f'hole-{n}-green', 'tees': [f['id'] for f in sorted((f for f in F['tees'] if f['hole'] == n), key=lambda f: -f['toGreenM'])], 'idea': h.get('idea')})
    holes[-1] = {k: v for k, v in holes[-1].items() if v is not None or k in ('name', 'strokeIndex')}
env = dict(D.get('environment', {}))
if 'windMps' in (env.get('sea') or {}):                   # a sea the wind has had time to raise (Pierson-Moskowitz), less near a shore
    env['sea'] = {'waveHeightM': round(min(8, .16 * env['sea']['windMps'] ** 2 / 9.81), 1)} | env['sea']
course = {'format': FORMAT, 'kind': 'designed', 'name': D['name'], 'address': site.get('address'), 'par': sum(h['par'] for h in holes), 'lengthM': round(sum(h['lengthM'] for h in holes), 1),
          'frame': {'crs': site.get('crs'), 'verticalCrs': src['verticalCrs'], 'originEasting': site.get('originEasting', 0), 'originNorthing': site.get('originNorthing', 0), 'originLonLat': site.get('originLonLat'),
                    'axes': 'metres; x east, z south, heights up', 'toProjected': 'easting = originEasting + x; northing = originNorthing - z'},
          'bounds': bounds, 'holes': holes, 'walks': [{'from': p['number'], 'to': q['number'], 'line': [p['route'][-1], q['route'][0]], 'status': 'straight line'} for p, q in zip(holes, holes[1:])],
          'features': F, 'trees': trees, 'buildings': buildings, 'models': [], 'carved': ['bunkers', 'water', 'streams'],
          'environment': {k: {'value': v, 'evidence': 'design.json', 'confidence': 'designed'} for k, v in env.items()}}
pictures = sorted({str(q['traced']) for h in HOLES for k in ('bunkers', 'tees', 'trees', 'fairway') for q in (h.get(k) if isinstance(h.get(k), list) else []) if q.get('traced')} | {str(h['green']['traced']) for h in HOLES if h.get('green', {}).get('traced')})
note_source(course, 'design', what='routing, every golf feature, planting and buildings', source='original design' + (', read from ' + ', '.join(pictures) if pictures else ''), licence=D.get('licence', 'whoever made it decides; none stated'))
note_source(course, 'elevation', what='the ground before it was shaped', source=src['label'], url=src['location'], date=src['collected'], licence=src['license'])
if trees:
    note_source(course, 'trees', what='trees', source='planted by the design', licence=D.get('licence', 'whoever made it decides; none stated'))
work.save(course)
moved = H - natural
print(f"{D['name']}: {len(holes)} holes, par {course['par']}, {course['lengthM']:.0f} m ({course['lengthM'] / .9144:.0f} yd)")
print('  ' + ', '.join(f'{k} {len(v)}' for k, v in F.items() if v) + f', trees {len(trees)}')
print(f'  earth moved: {np.maximum(moved, 0).sum() * cell ** 2 / 1000:.0f} thousand m3 of fill, {np.maximum(-moved, 0).sum() * cell ** 2 / 1000:.0f} of cut')
for w in warnings:
    print('  WARNING ' + w)
