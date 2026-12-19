"""Step 3: make the ground the pictures show, before any golf is cut into it.

  make-land.py --work WORK

Reads "land" in design.json: a "style" and "reliefM" for the country as a whole, then what the
pictures show of it. "coast" takes sea and land outlines, "shapes" hills and valleys, "spots"
heights, and "rocks" stacks and outcrops. Each may be given in site metres or, with "hole", in
metres along and beside its line of play. Running water wears the hills, so low ground drains.

Writes land/ and review/land.png: relief, 2 m contours, and in blue the lines water would
follow. Put ponds and streams on those, and greens on the quiet ground between them.
"""
import argparse
import heapq
import math

import cv2
import numpy as np
from scipy import ndimage
from shapely import distance, points as as_points
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from design_lib import Design, Line, extent, noise, on_site, polygon, read, rock_shape, rounded, smoothstep, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
a = ap.parse_args()
work = Design(a.work)
design = work.design
L = design['land']
lines = {h['number']: Line(h['route']) for h in design.get('holes', []) if 'route' in h}
STYLES = {  # feature size in metres, share of finer relief, how hard water has worked on it
    'flat': (420, .25, 4), 'rolling': (430, .25, 14), 'valley': (380, .25, 16), 'mountain': (620, .35, 26),
    'heath': (260, .35, 6), 'dunes': (150, .30, 0), 'mesa': (360, .20, 10)}
RELIEF = {'flat': 5, 'rolling': 18, 'valley': 35, 'mountain': 90, 'heath': 12, 'dunes': 12, 'mesa': 35}


def flow(h, sea):
    """Where each cell drains to, in an order that visits the receiver first (priority flood)."""
    rows, cols = h.shape
    H = h.ravel().tolist()
    done = np.zeros(rows * cols, bool)
    edge = np.zeros((rows, cols), bool)
    edge[[0, -1]] = edge[:, [0, -1]] = True
    start = np.flatnonzero((edge | sea).ravel()).tolist()
    heap = [(H[i], i) for i in start]
    heapq.heapify(heap)
    done[start] = True
    done = done.tolist()
    to, order, filled = list(range(rows * cols)), [], H[:]
    around = [(-cols, 1), (cols, 1), (-1, 1), (1, 1), (-cols - 1, 1.414), (-cols + 1, 1.414), (cols - 1, 1.414), (cols + 1, 1.414)]
    fixed = set(start)
    while heap:
        level, i = heapq.heappop(heap)
        order.append(i)
        c = i % cols
        for d, _ in around:
            j = i + d
            if 0 <= j < rows * cols and abs(j % cols - c) <= 1 and not done[j]:
                done[j] = True
                filled[j] = max(H[j], level + 1e-4)
                to[j] = i
                heapq.heappush(heap, (filled[j], j))
    for i in order:                                       # prefer the steepest way down to the way it was flooded
        if i in fixed:
            continue
        best, c = 0, i % cols
        for d, far in around:
            j = i + d
            if 0 <= j < rows * cols and abs(j % cols - c) <= 1 and (filled[i] - filled[j]) / far > best:
                best, to[i] = (filled[i] - filled[j]) / far, j
    return to, order, filled


def drained(to, order):
    area = [1.0] * len(to)
    for i in reversed(order):
        if to[i] != i:
            area[to[i]] += area[i]
    return area


def wear(h, rounds, cell, sea):
    """Stream-power erosion (implicit) with soil creep: what turns noise into country."""
    for _ in range(rounds):
        to, order, filled = flow(h, sea)
        area = drained(to, order)
        new = filled
        for i in order:
            j = to[i]
            if j != i:
                f = .010 * math.sqrt(area[i] * cell * cell) / cell * 1.2
                new[i] = (new[i] + f * new[j]) / (1 + f) if new[i] > new[j] else new[i]
        h = ndimage.gaussian_filter(np.array(new).reshape(h.shape), .55)
    return h


seed = int(design.get('seed', 1))
rng = np.random.default_rng(seed)
style = L.get('style', 'rolling')
if style not in STYLES:
    raise SystemExit(f'land.style is one of {", ".join(STYLES)}')
mid_x, mid_z, wide, deep = extent(design)
relief, cell = L.get('reliefM', RELIEF[style]), L.get('cellM', 1)
pad = L.get('padM', 250)
size, fine, rounds = STYLES[style]
size = L.get('featureM', size)
q = 12
rows, cols = int((deep + 2 * pad) / q) + 1, int((wide + 2 * pad) / q) + 1
X, Z = np.meshgrid(mid_x - wide / 2 - pad + np.arange(cols) * q, mid_z - deep / 2 - pad + np.arange(rows) * q)
n = lambda metres: noise(rng, X.shape, metres / q)
base = n(size) + fine * n(size / 3)
if style == 'dunes':                                  # long ridges lying along the wind, broken into knuckles
    t = math.radians(L.get('windFromDeg', 250))
    across = X * math.cos(t) + Z * math.sin(t)
    along = -X * math.sin(t) + Z * math.cos(t)
    bend = 55 * n(320)
    wave = 1 - 2 * np.abs(np.sin(np.pi * (across * .35 + along + bend) / size)) ** .9
    base = wave * (.55 + .45 * smoothstep(n(200) * .5 + .5)) + .55 * n(size * .6) + .35 * n(size * 2.5)
elif style == 'valley':
    t = math.radians(L.get('valleyDeg', 90))
    off = -X * math.cos(t) - Z * math.sin(t) + 90 * n(700)
    base = .5 * base + 2.6 * smoothstep(np.abs(off) / (.45 * min(wide, deep)))
elif style == 'mesa':
    base = 1.6 * np.tanh(2.6 * base) + .35 * n(size / 2)
low, high = np.percentile(base, [3, 97])
h = (base - low) / (high - low) * relief
for s in L.get('shapes', []):
    line = np.atleast_2d(on_site(s, lines, 'points') if 'points' in s else lines[s['hole']].at(*s['at']) if 'hole' in s else s['at']).astype(float)
    far = distance(LineString(line) if len(line) > 1 else as_points(*line[0]), as_points(X, Z))
    half = s['widthM'] / 2
    w = smoothstep((half * 1.15 - far) / (half * .55)) if s['kind'] == 'plateau' else np.exp(-(far / (half * .62)) ** 2)
    sign = -1 if s['kind'] in ('hollow', 'valley') else 1
    if s['kind'] not in ('hill', 'ridge', 'hollow', 'valley', 'plateau'):
        raise SystemExit(f"land.shapes kind \"{s['kind']}\" is not one of hill, ridge, hollow, valley, plateau")
    h = h + sign * s['heightM'] * w
if L.get('fall'):                                     # the whole site leans this way
    t = math.radians(L['fall']['towardDeg'])
    h = h - (X * math.sin(t) - Z * math.cos(t)) / math.hypot(wide, deep) * L['fall']['dropM']
grid = lambda f, order=3: ndimage.zoom(f, (fr / rows, fc / cols), order=order, grid_mode=True, mode='nearest')
fr, fc = int(round((rows * q) / cell)), int(round((cols * q) / cell))
x0, z0 = float(X[0, 0] - q / 2 + cell / 2), float(Z[0, 0] - q / 2 + cell / 2)

def shore(shape):
    """Metres inside (+) or outside (-) an outline, for every cell of the finished land."""
    m = np.zeros((fr, fc), np.uint8)
    for g in getattr(shape, 'geoms', [shape]):
        for ring, v in ((g.exterior, 1), *((i, 0) for i in g.interiors)):
            cv2.fillPoly(m, [np.round((np.array(ring.coords) - [x0, z0]) / cell * 16).astype(np.int32)], v, shift=4)
    return (cv2.distanceTransform(m, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - m, cv2.DIST_L2, 5)) * cell
coast, sea_level, traced = L.get('coast'), None, None
inland = np.full(X.shape, 1e6)
if coast and (coast.get('sea') or coast.get('land')):
    sea_level = 0.0
    whole = box(X.min() - 900, Z.min() - 900, X.max() + 900, Z.max() + 900)
    ring = lambda s: polygon(rounded(on_site(s, lines) if isinstance(s, dict) else s, True, 2))
    dry = whole.difference(unary_union([ring(s) for s in coast['sea']])) if coast.get('sea') else None
    parts = [ring(s) for s in coast.get('land', [])]
    dry = unary_union(([dry] if dry is not None else []) + parts)
    traced = shore(dry)
    inland = cv2.resize(traced.astype('f4'), (cols, rows), interpolation=cv2.INTER_AREA).astype(float)
elif coast:
    sea_level = 0.0
    t = math.radians({'north': 0, 'east': 90, 'south': 180, 'west': 270}.get(coast['side'], coast['side']))
    toward = (X - mid_x) * math.sin(t) - (Z - mid_z) * math.cos(t)        # distance toward the sea
    reach = abs(wide / 2 * math.sin(t)) + abs(deep / 2 * math.cos(t))
    inland = reach - coast.get('insetM', 60) - toward + coast.get('baysM', 45) * (n(420) + .35 * n(150))
if coast:
    h = h - h[inland > 0].min() + 1.5
h = wear(h, L.get('wear', rounds), q, inland <= 0)
sea_level = None if sea_level is None else float(L.get('baseM', 0))
# Up to the final cell size; the finest relief is added there.
h = grid(h)
small = {'dunes': .55, 'heath': .25, 'mountain': .4, 'mesa': .3}.get(style, .15)
h += small * noise(rng, (fr // 4 + 1, fc // 4 + 1), 28 / (4 * cell)).repeat(4, 0).repeat(4, 1)[:fr, :fc] if cell > 2 else \
    small * ndimage.zoom(noise(rng, (fr // 4 + 2, fc // 4 + 2), 7 / cell), 4, order=1)[:fr, :fc]
if coast:
    cliff = np.full((fr, fc), float(coast.get('cliffM', 14)))
    for s in coast.get('land', []) if traced is not None else []:
        if isinstance(s, dict) and 'cliffM' in s:         # an island or headland with cliffs of its own height
            cliff = np.where(shore(ring(s)) > -6, float(s['cliffM']), cliff)
    d = (grid(inland, 1) if traced is None else traced) + 2.5 * ndimage.zoom(noise(rng, (fr // 4 + 2, fc // 4 + 2), 8 / cell), 4, order=1)[:fr, :fc]
    bed = np.maximum(d * coast.get('shelf', .06), -coast.get('seaDepthM', 12))
    if coast.get('shore', 'beach') == 'cliff':
        top = cliff
        h = np.where(d > 0, (top + h * .9) * (.12 + .88 * smoothstep(d / (top * .8))), bed)
    else:
        h = np.where(d > 0, d * .03 + (h + 1) * smoothstep(d / 90), bed)
    h = np.where(np.abs(d) < 12, ndimage.gaussian_filter(h, 1.2 / cell), h)
h += L.get('baseM', 0 if coast else 30)
gx_, gz_ = np.meshgrid(x0 + np.arange(fc) * cell, z0 + np.arange(fr) * cell)
spots = L.get('spots', [])
if spots:                                             # bend the ground to heights read off the picture
    at = np.array([lines[s['hole']].at(s['along'], s.get('side', 0)) if 'hole' in s else s['at'] for s in spots], float)
    put = lambda f: ndimage.map_coordinates(f, [(at[:, 1] - z0) / cell, (at[:, 0] - x0) / cell], order=1, mode='nearest')
    want = np.array([s['heightM'] for s in spots], float)
    reach = np.array([s.get('reachM', 90) for s in spots], float)
    dry = (d > 0).astype(float) if coast else np.ones_like(h)
    round_about = lambda f, m: (put(ndimage.gaussian_filter(f * dry, m / cell)) / np.maximum(put(ndimage.gaussian_filter(dry, m / cell)), .05))    # land only: beside a cliff the sea would drag it down
    miss = want - round_about(h, 10)
    k = np.exp(-(np.hypot(*(at[:, None] - at[None]).transpose(2, 0, 1)) / reach) ** 2)
    pull = np.linalg.solve(k + 1e-3 * np.eye(len(at)), miss)
    low = slice(None, None, max(1, int(4 / cell)))
    bend = sum(p * np.exp(-((gx_[low, low] - x) ** 2 + (gz_[low, low] - z) ** 2) / r ** 2) for p, (x, z), r in zip(pull, at, reach))
    bend = cv2.resize(bend, (fc, fr), interpolation=cv2.INTER_CUBIC)
    ramp = (smoothstep(d / (cliff * .8 if coast.get('shore') == 'cliff' else 60)) if coast else 1)
    h = np.where(bend < 0, np.maximum(h + bend, np.minimum(h, 1.5)) if coast else h + bend, h + bend * ramp)    # lowered ground takes its cliff edge down with it
    for s, asked, got in zip(spots, want, round_about(h, 3)):
        if abs(asked - got) > 2:
            print(f"spot at {s.get('at') or [s['along'], s.get('side', 0)]}" + (f" on hole {s['hole']}" if 'hole' in s else '') + f": asked for {asked:.1f} m, the ground there is {got:.1f}" + (': close to a cliff edge, which keeps its own height' if coast and got < asked else ''))
for r_ in L.get('rocks', []):                         # stacks and outcrops, as rough ground; an engine may put rock models on them
    s = rock_shape(r_, lines)
    far = shore(s)
    span = max(1.5, float(far.max()))
    own = np.random.default_rng([seed, int(abs(s.centroid.x) * 10), int(abs(s.centroid.y) * 10)])    # its roughness stays the same when others come and go
    rough = ndimage.zoom(noise(own, (fr // 3 + 2, fc // 3 + 2), 5 / cell), 3, order=1)[:fr, :fc]
    foot = np.median(h[(far > -3) & (far < 1)]) if ((far > -3) & (far < 1)).any() else h.min()
    if sea_level is not None and not r_.get('onLand'):    # it rises from the water, even where it leans on the shore
        foot = sea_level
    top = foot - .5 + r_['heightM'] * np.clip((far + .18 * span * rough) / span * 1.5, 0, 1) ** .7 * (1 + .10 * rough)
    h = np.where(far > -2, np.maximum(h, top), h)
lowest = math.floor(h.min())
work.land_file.parent.mkdir(parents=True, exist_ok=True)
(h - lowest).astype('<f4').tofile(work.land_file.parent / 'heights.f32')
write(work.land_file, {'format': 'heightfield/1', 'sea': sea_level,
                       'source': {'location': None, 'label': f'invented: {style}, seed {seed}', 'collected': None, 'license': 'made for this design',
                                  'horizontalCrs': None, 'verticalCrs': None, 'resampled': False},
                       'grid': {'width': fc, 'height': fr, 'spacing': cell, 'rowOrder': 'north to south, cell centres',
                                'bounds': {'minX': x0, 'maxX': x0 + (fc - 1) * cell, 'minZ': z0, 'maxZ': z0 + (fr - 1) * cell},
                                'originEastingM': 0, 'originNorthingM': 0, 'heightOriginM': lowest,
                                'pixelEdgeBounds': [x0 - cell / 2, -(z0 - cell / 2) - fr * cell, x0 - cell / 2 + fc * cell, -(z0 - cell / 2)],
                                'minM': float(h.min()), 'maxM': float(h.max())}})

# What the ground offers: where water would run, and the picture.
k = max(1, int(round(10 / cell)))
low = ndimage.uniform_filter(h, k)[k // 2::k, k // 2::k]
sea = low <= sea_level if sea_level is not None else np.zeros(low.shape, bool)
to, order, filled = flow(low, sea)
area = np.array(drained(to, order)).reshape(low.shape) * (k * cell) ** 2 / 1e4
place = lambda i: (x0 + (i % low.shape[1] * k + k // 2) * cell, z0 + (i // low.shape[1] * k + k // 2) * cell)
half = (wide / 2, deep / 2)
inside = lambda p: abs(p[0] - mid_x) <= half[0] and abs(p[1] - mid_z) <= half[1]
flat, used, lines = area.ravel(), set(), []
for i in np.argsort(-flat):
    if flat[i] < 5 or len(lines) >= 8:
        break
    if int(i) in used or sea.ravel()[i]:
        continue
    up, path = {}, [int(i)]
    while True:                                           # climb from the outlet along the bigger branch
        j = path[-1]
        c = [j + d for d in (-low.shape[1], low.shape[1], -1, 1, -low.shape[1] - 1, -low.shape[1] + 1, low.shape[1] - 1, low.shape[1] + 1)]
        c = [n for n in c if 0 <= n < len(to) and to[n] == j and n != j and flat[n] >= 2.5 and n not in used]
        if not c:
            break
        path.append(max(c, key=lambda n: flat[n]))
    used.update(path)
    for p in path:                                        # keep neighbours from repeating the same valley
        used.update((p - 1, p + 1, p - low.shape[1], p + low.shape[1]))
    pts = [place(p) for p in path[::-1] if inside(place(p))]
    if len(pts) >= 12:
        lines.append((float(flat[i]), LineString(pts).simplify(12)))
write(work.land_file.parent / 'drains.json', [{'hectares': round(w, 1), 'line': [[round(x), round(z)] for x, z in s.coords]} for w, s in lines])

gz, gx = np.gradient(ndimage.gaussian_filter(h, 1.5 / cell), cell)
shade = np.clip(.72 + 1.6 * (gx + gz), .25, 1.25)
span = np.clip((h - np.percentile(h, 1)) / max(np.ptp(np.percentile(h, [1, 99])), 1), 0, 1)[..., None]
rgb = (np.array([118, 148, 98]) * (1 - span) + np.array([214, 200, 158]) * span) * shade[..., None]
if sea_level is not None:
    rgb[h <= sea_level] = (72, 118, 150)
image = rgb.clip(0, 255).astype(np.uint8)[..., ::-1].copy()
step = 2 if np.ptp(h) < 60 else 5
band = np.floor(ndimage.gaussian_filter(h, 2 / cell) / step)
image[(band != np.roll(band, 1, 0)) | (band != np.roll(band, 1, 1))] = (70, 90, 90)
px = lambda p: (np.asarray(p, float) - [x0, z0]) / cell
for w, s in lines:
    cv2.polylines(image, [np.int32(px(s.coords))], False, (205, 120, 30), int(max(2, min(6, math.sqrt(w) / 2)) / min(1, cell)), cv2.LINE_AA)
scale = min(1, 1500 / max(image.shape[:2]))
image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
for v in range(int(math.ceil(x0 / 200)) * 200, int(x0 + h.shape[1] * cell), 200):
    c = int((v - x0) / cell * scale)
    cv2.line(image, (c, 0), (c, 8), (0, 0, 0), 2)
    cv2.putText(image, f'x {v}', (c + 3, 14), 0, .45, (0, 0, 0), 1, cv2.LINE_AA)
for v in range(int(math.ceil(z0 / 200)) * 200, int(z0 + h.shape[0] * cell), 200):
    r = int((v - z0) / cell * scale)
    cv2.line(image, (0, r), (8, r), (0, 0, 0), 2)
    cv2.putText(image, f'z {v}', (3, r - 4), 0, .45, (0, 0, 0), 1, cv2.LINE_AA)
if wide:
    c = np.int32(px([[mid_x - wide / 2, mid_z - deep / 2], [mid_x + wide / 2, mid_z + deep / 2]]) * scale)
    cv2.rectangle(image, c[0].tolist(), c[1].tolist(), (255, 255, 255), 2)
cv2.imwrite(str(work.review / 'land.png'), image)
steep = np.degrees(np.arctan(np.hypot(gx, gz)))
print(f'{h.shape[1]} x {h.shape[0]} at {cell:g} m, {h.min():.1f} to {h.max():.1f} m; half the ground is under {np.tan(np.radians(np.median(steep))):.0%}, a tenth over {np.tan(np.radians(np.percentile(steep, 90))):.0%}')
for w, s in lines:
    print(f'  water would run ({w:.0f} ha): ' + ' '.join(f'[{x:.0f},{z:.0f}]' for x, z in s.simplify(30).coords))
print(work.review / 'land.png')
