"""Step 7: every tree the lidar measured: position, height and crown width.

  find-trees.py --work WORK [--still-standing NAME[,NAME]] [--canopy-below 118] [--min-height-m 3]
                [--drop=X,Z]... [--fill-canopy]

Builds a canopy height model above the same cloud's ground, finds tree tops, and grows each
crown. Roofs and cells inside building footprints are masked. Crowns centred on a green or a
bunker, or standing on a tee, are overhang rather than trunks and are dropped.

Lidar is years old. --still-standing names a newer aerial: a crown with no canopy there now is
dropped. Give several to cover the whole course: each crown is judged by the first that
shows it. The brightness that separates canopy from turf is found from the course itself;
check WORK/review/trees-NAME.png (kept green, dropped red) and set --canopy-below if it is wrong.
In close-set woods one crown stands for several trees, and holes show between the crowns.
--fill-canopy puts more trees where the lidar has canopy that no crown reaches: the height is
measured there, the single tree is not, and its "status" says inferred.
--drop takes out single trees you have seen are gone, by position (their numbers change between runs).
Species cannot be read from lidar. "shape" is conical (pine, fir, cypress) or rounded, from the
crown's profile, and nothing more.
"""
import argparse
import math

import cv2
import numpy as np
import rasterio
from scipy import ndimage
from shapely import contains_xy
from shapely.geometry import LineString
from shapely.ops import unary_union

from course_lib import Terrain, Work, note_source, polygon_of, read

CELL = .5
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--still-standing', metavar='IMAGE[,IMAGE]')
ap.add_argument('--canopy-below', type=float)
ap.add_argument('--drop', action='append', default=[], metavar='X,Z', help='Repeat it for more; keep the = sign, as positions can be negative')
ap.add_argument('--fill-canopy', action='store_true', help='Add inferred trees where measured canopy lies outside every crown')
ap.add_argument('--min-height-m', type=float, default=3)
ap.add_argument('--min-radius-m', type=float, default=1.2)
ap.add_argument('--tee-clearance-m', type=float, default=3.5, help='Crown positions are good to about this, so a trunk nearer a tee is a mistake')
a = ap.parse_args()
work = Work(a.work)
course, terrain = work.course, Terrain(work)
files = sorted((work.dir / 'lidar').glob('p*/points.npz'))
if not files:
    raise SystemExit('No lidar: run get-lidar.py')
if not course['buildings']:
    print('WARNING: no buildings in course.json; run add-buildings.py first or roofs may become trees')
p = np.concatenate([np.load(f)['points'] for f in files])
min_x, min_z = p[:, 0].min(), p[:, 1].min()
w, h = int((p[:, 0].max() - min_x) / CELL) + 1, int((p[:, 1].max() - min_z) / CELL) + 1
col, row, cls = ((p[:, 0] - min_x) / CELL).astype(int), ((p[:, 1] - min_z) / CELL).astype(int), p[:, 3].astype(int)
flat = row * w + col
m = cls == 2
n = np.bincount(flat[m], minlength=w * h).reshape(h, w)
total = np.bincount(flat[m], p[m, 2], minlength=w * h).reshape(h, w)
if (n > 0).mean() < .15:
    raise SystemExit('Too few classified ground returns to measure heights from')
near = ndimage.distance_transform_edt(n == 0, return_distances=False, return_indices=True)
ground = ndimage.gaussian_filter((total / np.maximum(n, 1))[near[0], near[1]], 1)
top = np.full((h, w), -np.inf)
m = ~np.isin(cls, (2, 6, 7, 9, 18))
np.maximum.at(top.ravel(), flat[m], p[m, 2])
roof = np.zeros((h, w), np.uint8)
roof[row[cls == 6], col[cls == 6]] = 1
cv2.fillPoly(roof, [np.int32([((x - min_x) / CELL, (z - min_z) / CELL) for x, z in b['outline']]) for b in course['buildings']], 1)
roof = ndimage.binary_dilation(roof, iterations=2)
seen = np.isfinite(top) | (n > 0)                         # a cell no pulse landed in is unknown, not bare: ask the nearest within 1 m
away, (jr, jc) = ndimage.distance_transform_edt(~seen, return_indices=True)
raw = np.where(np.isfinite(top) & ~roof, top - ground, 0).clip(0, 90)
raw = np.where(away <= 1 / CELL, raw[jr, jc], 0) * ~roof
canopy = ndimage.grey_closing(raw, size=3)
smooth = ndimage.gaussian_filter(canopy, 1.2)
CLASSES = ((a.min_height_m, 10, 3), (10, 20, 5), (20, 95, 7))                   # a taller tree claims more room
tops = np.zeros_like(smooth, bool)
for lo, hi, across in CLASSES:
    tops |= (smooth >= lo) & (smooth < hi) & (smooth == cv2.dilate(smooth, np.ones((int(across / CELL) | 1,) * 2, np.uint8)))
markers, count = ndimage.label(tops, np.ones((3, 3)))
if not count:
    raise SystemExit('No trees found')
tall = smooth >= min(2, a.min_height_m * .7)


def crowns():
    """Every tall cell climbs the steepest way up until it reaches a tree top."""
    cell = np.arange(h * w).reshape(h, w)
    best, up = smooth.copy(), cell.copy()

    def look(rows, cols, values):                         # raise the cells at rows, cols where a neighbour is higher
        higher = values[0] > best[rows, cols]
        best[rows, cols] = np.where(higher, values[0], best[rows, cols])
        up[rows, cols] = np.where(higher, values[1], up[rows, cols])
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            to, of = (slice(max(0, -dr), h - max(0, dr)), slice(max(0, -dc), w - max(0, dc))), (slice(max(0, dr), h + min(0, dr)), slice(max(0, dc), w + min(0, dc)))
            look(*to, (smooth[of], cell[of]))
    # A bump that is not a tree top has a higher cell within its own reach: carry on from there.
    for lo, hi, across in CLASSES:
        r, c = np.nonzero((up == cell) & tall & ~tops & (smooth < hi) & (smooth >= (lo if lo > a.min_height_m else 0)))
        high, to = smooth[r, c], cell[r, c]
        reach = (int(across / CELL) | 1) // 2
        for dr in range(-reach, reach + 1):
            for dc in range(-reach, reach + 1):
                i, j = np.clip(r + dr, 0, h - 1), np.clip(c + dc, 0, w - 1)
                better = smooth[i, j] > high
                high, to = np.where(better, smooth[i, j], high), np.where(better, cell[i, j], to)
        up[r, c] = to
    up[tops] = cell[tops]
    up = up.ravel()
    while True:
        further = up[up]
        if np.array_equal(further, up):
            return np.where(tall, markers.ravel()[up].reshape(h, w), 0)
        up = further


region = crowns()
labels = np.arange(1, count + 1)
peak, area = np.full(count + 1, -np.inf), np.bincount(region.ravel(), minlength=count + 1)[1:] * CELL ** 2
centre, boxes = ndimage.center_of_mass(markers > 0, markers, labels), ndimage.find_objects(region, max_label=count)
F = course['features']
np.maximum.at(peak, region[region > 0], canopy[region > 0])
peak = peak[1:]
no_trunk = unary_union([polygon_of(f) for k in ('greens', 'bunkers') for f in F[k]]).buffer(.01)
tees = unary_union([polygon_of(f) for f in F['tees']]).buffer(a.tee_clearance_m)
spots = np.round(np.array([[min_x + (c + .5) * CELL, min_z + (r + .5) * CELL] for r, c in centre]), 2)
over_golf, over_tee = (contains_xy(s, spots[:, 0], spots[:, 1]) for s in (no_trunk, tees))
trees, dropped = [], {'small': 0, 'on a green or bunker': 0, 'on a tee': 0, 'no longer standing': 0}
for k in range(count):
    r, c = centre[k]
    x, z, height = round(float(min_x + (c + .5) * CELL), 2), round(float(min_z + (r + .5) * CELL), 2), float(peak[k])
    if boxes[k] is None:
        continue
    mask = region[boxes[k]] == k + 1
    part = canopy[boxes[k]]
    radius = math.sqrt(max((mask & (part >= height * .35)).sum() * CELL ** 2, area[k] * .5) / math.pi)
    if height < a.min_height_m or radius < a.min_radius_m:
        dropped['small'] += 1
        continue
    if over_golf[k]:
        dropped['on a green or bunker'] += 1
        continue
    if over_tee[k]:
        dropped['on a tee'] += 1
        continue
    rr, cc = np.nonzero(mask)
    off = np.hypot((cc + boxes[k][1].start + .5) * CELL + min_x - x, (rr + boxes[k][0].start + .5) * CELL + min_z - z) / radius
    ring = part[rr, cc][(off > .35) & (off < .65)]
    profile = float(np.median(ring) / height) if ring.size else None
    trees.append({'x': x, 'z': z, 'heightM': round(height, 1), 'crownRadiusM': round(radius, 2),
                  'shape': 'unknown' if profile is None else 'conical' if profile < .72 else 'rounded'})
if a.fill_canopy:                                         # widest gap first, so few trees close them
    wet = unary_union([polygon_of(f) for f in F['water']] + [LineString(f['line']).buffer(f['widthM'] / 2) for k in ('cartPaths', 'roads') for f in F[k]])
    open_ = cv2.morphologyEx((canopy >= max(5, a.min_height_m)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    disc = lambda x, z, r: cv2.circle(open_, (int((x - min_x) / CELL), int((z - min_z) / CELL)), max(1, round(r / CELL)), 0, -1)
    for t in trees:
        disc(t['x'], t['z'], .92 * t['crownRadiusM'])
    gap = cv2.distanceTransform(cv2.copyMakeBorder(open_, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0), cv2.DIST_L2, 5)[1:-1, 1:-1] * CELL
    r, c = np.nonzero((gap >= 1.5) & (gap == cv2.dilate(gap, np.ones((5, 5), np.uint8))))
    x, z = np.round(min_x + (c + .5) * CELL, 2), np.round(min_z + (r + .5) * CELL, 2)
    free = ~(contains_xy(no_trunk, x, z) | contains_xy(tees, x, z) | contains_xy(wet, x, z))
    for k in np.argsort(-gap[r, c], kind='stable'):
        if free[k] and open_[r[k], c[k]]:
            radius = float(np.clip(1.3 * gap[r[k], c[k]], 2.4, 4.5))
            near_top = canopy[max(0, r[k] - 3):r[k] + 4, max(0, c[k] - 3):c[k] + 4]
            trees.append({'x': float(x[k]), 'z': float(z[k]), 'heightM': round(float(np.percentile(near_top, 80)), 1), 'crownRadiusM': round(radius, 2), 'shape': 'unknown',
                          'status': 'inferred: fills measured canopy; only the height is measured'})
            disc(x[k], z[k], .92 * radius)
E0, N0 = course['frame']['originEasting'], course['frame']['originNorthing']
X, Z = np.array([t['x'] for t in trees]), np.array([t['z'] for t in trees])
verdict = np.zeros(len(trees), int)                       # 0 not seen, 1 standing, -1 gone
seen_on = {}
for name in filter(None, (a.still_standing or '').split(',')):
    path, info = work.image(name)
    with rasterio.open(path) as src:
        rgb = src.read([1, 2, 3]).astype(np.float32)
        T, gsd = src.transform, abs(src.transform.a)
    grey = .299 * rgb[0] + .587 * rgb[1] + .114 * rgb[2]

    def values(x, z):
        """Pixel positions, and which of them the image covers."""
        r, c = np.floor((N0 - z - T.f) / T.e).astype(int), np.floor((x + E0 - T.c) / T.a).astype(int)
        ok = (r >= 0) & (r < grey.shape[0]) & (c >= 0) & (c < grey.shape[1])
        ok[ok] &= grey[r[ok], c[ok]] > 1
        return r, c, ok
    r, c, ok = values(X, Z)
    ok &= verdict == 0
    if not ok.any():
        print(f'{name}: adds no crowns')
        continue
    limit = a.canopy_below
    if limit is None:
        turf = []
        for f in F['fairways'] + F['greens']:
            s = polygon_of(f).buffer(-3)
            if not s.is_empty:
                q = np.random.default_rng(1).uniform(s.bounds[:2], s.bounds[2:], (400, 2))
                q = q[contains_xy(s, q[:, 0], q[:, 1])]
                i, j, seen = values(q[:, 0], q[:, 1])
                turf.append(grey[i[seen], j[seen]])
        turf, wood = np.concatenate(turf) if turf else np.empty(0), grey[r[ok], c[ok]]
        if not turf.size:
            raise SystemExit(f'{name} shows no mown turf to compare with; give --canopy-below')
        # Most crowns still stand, so their median is canopy; the line goes a little under half way to turf.
        limit = float(np.median(wood) + .45 * (np.percentile(turf, 25) - np.median(wood)))
        print(f'{name}: canopy {np.median(wood):.0f}, turf {np.percentile(turf, 25):.0f}-{np.percentile(turf, 75):.0f}, so canopy is below {limit:.0f}')
        if np.percentile(turf, 25) - np.median(wood) < 15:
            raise SystemExit('Turf and canopy look alike in this image. Use another date, or judge --canopy-below by eye.')
    share = cv2.blur(((grey < limit) & (grey > 1)).astype(np.float32), (max(3, round(3.3 / gsd)),) * 2)
    view = np.ascontiguousarray(np.moveaxis(np.uint8(rgb), 0, 2))
    for k in np.flatnonzero(ok):
        verdict[k] = 1 if share[r[k], c[k]] >= .4 else -1
        seen_on[k] = info['date']
        cv2.circle(view, (int(c[k]), int(r[k])), max(2, int(trees[k]['crownRadiusM'] / gsd)), (60, 255, 60) if verdict[k] > 0 else (255, 40, 40), 2)
    k = max(1, max(view.shape) / 3000)
    cv2.imwrite(str(work.review / f'trees-{name}.png'), cv2.cvtColor(cv2.resize(view, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR))
if a.still_standing:
    dropped['no longer standing'] = int((verdict < 0).sum())
    for k, t in enumerate(trees):
        t['checked'] = seen_on.get(k, 'outside the aerials')
    trees = [t for k, t in enumerate(trees) if verdict[k] >= 0]
for spot in a.drop:
    x, z = map(float, spot.split(','))
    near = min(trees, key=lambda t: math.hypot(t['x'] - x, t['z'] - z))
    if math.hypot(near['x'] - x, near['z'] - z) > 3:
        raise SystemExit(f'--drop {spot}: no tree within 3 m')
    trees.remove(near)
    dropped['by hand'] = dropped.get('by hand', 0) + 1
b = course['bounds']
g = terrain.grid['bounds']
for k, t in enumerate(sorted(trees, key=lambda t: (t['z'], t['x']))):
    t['id'] = f'tree-{k + 1:05d}'
    t['inBounds'] = b['minX'] <= t['x'] <= b['maxX'] and b['minZ'] <= t['z'] <= b['maxZ']
    t['groundM'] = round(float(terrain.at(t['x'], t['z'])), 2) if g['minX'] <= t['x'] <= g['maxX'] and g['minZ'] <= t['z'] <= g['maxZ'] else None
course['trees'] = sorted(trees, key=lambda t: t['id'])
tile = read(files[0].parent / 'tile.json')
note_source(course, 'trees', what='tree positions, heights and crown widths', source=tile['survey'], url=tile.get('source'), date=tile['collected'],
            licence='USGS 3DEP, public domain' if 'usgs' in str(tile.get('source')) else None, checkedAgainst=[work.image(n)[1]['date'] for n in a.still_standing.split(',')] if a.still_standing else None)
work.save(course)
H = [t['heightM'] for t in trees]
print(f"{len(trees)} trees, {sum(t['inBounds'] for t in trees)} inside the course bounds; height median {np.median(H):.0f} m, tallest {max(H):.0f} m; dropped {dropped}")
if a.fill_canopy:
    print(f"{sum('status' in t for t in trees)} of them are inferred: canopy is there, the single tree is not known")
if not a.still_standing:
    print('NOT checked against a newer aerial: felled trees may still be here (--still-standing NAME)')
