"""Step 6, with check-design.py: look at the course, from above and from where a golfer stands.

  draw-design.py --work WORK                 whole course: review/design.jpg
  draw-design.py --work WORK --holes 1-6     one sheet per hole: review/hole-07.jpg
  draw-design.py --work WORK --from x,z --to x,z   any other view: review/view.jpg

A hole sheet has the plan (play runs up the page, 50 m rings from the green, 0.25 m contours on
the green) and three views at eye height: back tee, the approach, and the green close up. They
are for judging shape and strategy; trees are plain crowns, not the trees your engine will draw.
"""
import argparse
import math
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import cv2
import numpy as np
from scipy import ndimage
from shapely.geometry import LineString

from design_lib import Design, Line
from course_lib import Terrain

ORDER = ('scrub', 'cliffs', 'rough', 'woods', 'forestFloor', 'drivingRange', 'fairways', 'flowerBeds', 'sand', 'water', 'cartPaths', 'tees', 'greens', 'bunkers', 'bridges', 'buildings')
PAINT = {'scrub': (92, 100, 62), 'cliffs': (122, 104, 88), 'ground': (126, 134, 84), 'rough': (92, 126, 62), 'woods': (84, 92, 56), 'forestFloor': (128, 98, 66), 'drivingRange': (110, 150, 74), 'fairways': (112, 162, 74), 'flowerBeds': (196, 96, 140),
         'sand': (214, 198, 156), 'water': (58, 104, 132), 'cartPaths': (188, 182, 170), 'tees': (124, 176, 84), 'greens': (142, 194, 98), 'bunkers': (236, 226, 200), 'bridges': (150, 116, 84), 'buildings': (188, 176, 160)}
NATIVE = {'dunes': (166, 154, 104), 'heath': (134, 112, 84), 'desert': (196, 164, 120), 'prairie': (164, 150, 92), 'forest': (84, 98, 56)}


def scene(work, q=.5):
    """Colour and height of every half metre of the course."""
    c, t = work.course, Terrain(work)
    b = c['bounds']
    pad = 120
    x0, z0 = max(t.x0, b['minX'] - pad), max(t.z0, b['minZ'] - pad)
    x1, z1 = min(t.x0 + (t.heights.shape[1] - 1) * t.step, b['maxX'] + pad), min(t.z0 + (t.heights.shape[0] - 1) * t.step, b['maxZ'] + pad)
    nx, nz = int((x1 - x0) / q), int((z1 - z0) / q)
    xs, zs = x0 + (np.arange(nx) + .5) * q, z0 + (np.arange(nz) + .5) * q
    m = np.float32([[q / t.step, 0, (xs[0] - t.x0) / t.step], [0, q / t.step, (zs[0] - t.z0) / t.step]])
    h = cv2.warpAffine(t.heights.astype('f4'), m, (nx, nz), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    d = work.design if work.design_file.exists() else {}
    rgb = np.empty((nz, nx, 3), 'f4')
    rgb[:] = NATIVE.get((d.get('planting') or {}).get('ground') or (d.get('land') or {}).get('style'), PAINT['ground'])
    to = lambda ring: np.round((np.array([p[:2] for p in ring], float) - [x0, z0]) / q * 16 - 8).astype(np.int32)
    for kind in ORDER:
        mask = np.zeros((nz, nx), np.uint8)
        for f in c['buildings'] if kind == 'buildings' else c['features'].get(kind, []):
            if 'line' in f:
                cv2.polylines(mask, [to(f['line'])], False, 1, max(1, round(f['widthM'] / q)), shift=4)
            else:
                cv2.fillPoly(mask, [to(r) for r in (f['outline'], *f.get('inner', []))], 1, shift=4)
        if kind == 'water':
            for f in c['features']['streams']:
                cv2.polylines(mask, [to(f['line'])], False, 1, max(1, round(f['widthM'] / q)), shift=4)
            level = np.full((nz, nx), -1e9, 'f4')
            for f in c['features']['water']:
                one = np.zeros_like(mask)
                cv2.fillPoly(one, [to(r) for r in (f['outline'], *f.get('inner', []))], 1, shift=4)
                level[one > 0] = f['surfaceM']
            h = np.maximum(h, level)
        if kind == 'buildings':
            for f in c['buildings']:
                one = np.zeros_like(mask)
                cv2.fillPoly(one, [to(f['outline'])], 1, shift=4)
                h = np.where(one > 0, f['baseM'] + f['heightM'], h)
        rgb[mask > 0] = PAINT[kind]
    gz, gx = np.gradient(cv2.GaussianBlur(h, (0, 0), .8 / q), q)
    light = np.clip(1 + 1.5 * (gx * .8 + gz * .45), .5, 1.4)
    grain = np.random.default_rng(1).normal(1, .035, h.shape).astype('f4')
    return {'c': c, 'sea': t.manifest.get('sea'), 'h': h, 'rgb': rgb * (light * grain)[..., None], 'x0': x0, 'z0': z0, 'q': q}


def with_trees(s, flat=False):
    """Trees as crowns: discs with shadows from above, solid domes in the height field for views."""
    h, rgb, q = s['h'].copy(), s['rgb'].copy(), s['q']
    r = np.random.default_rng(2)
    shadow = np.ones(h.shape, 'f4')
    T = sorted(s['c']['trees'], key=lambda t: t['heightM'])
    for t in T if flat else []:
        c, w = (int((t['x'] - s['x0'] - t['heightM'] * .30) / q), int((t['z'] - s['z0'] - t['heightM'] * .17) / q)), int(t['crownRadiusM'] / q)
        cv2.circle(shadow, c, max(1, w), .62, -1)
    rgb *= cv2.GaussianBlur(shadow, (0, 0), 1)[..., None]
    for t in T:
        cx, cz, w = (t['x'] - s['x0']) / q, (t['z'] - s['z0']) / q, max(1.2, t['crownRadiusM'] / q)
        a, b, c, d = max(0, int(cx - w)), int(cx + w) + 2, max(0, int(cz - w)), int(cz + w) + 2
        if a >= h.shape[1] or c >= h.shape[0] or b < 1 or d < 1:
            continue
        Z, X = np.mgrid[c:min(d, h.shape[0]), a:min(b, h.shape[1])]
        if not X.size:
            continue
        far = np.hypot(X - cx, Z - cz) / w
        top = 1 - .75 * far if t['shape'] == 'conical' else .45 + .55 * np.sqrt(np.clip(1 - far ** 2, 0, 1))
        tint = np.array([62, 92, 46] if t['shape'] == 'conical' else [78, 112, 52]) * r.uniform(.8, 1.2)
        here = far <= 1
        part, col = h[c:d, a:b], rgb[c:d, a:b]
        z = t['groundM'] + t['heightM'] * top
        here &= z > part
        col[here] = (tint * (.62 + .5 * np.clip(top - .25 * ((X - cx) + .5 * (Z - cz)) / w * -1, 0, 1))[..., None])[here]
        part[here] = z[here]
    return h, rgb


def sample(f, x, z):
    return cv2.remap(f, np.asarray(x, 'f4'), np.asarray(z, 'f4'), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def camera_view(s, h, rgb, eye, level, heading, focal, horizon, wide, tall, reach=2500, clear=0):
    """The scene from a pinhole camera held level, by marching out over the heights."""
    q = s['q']
    d = np.array([math.sin(heading), -math.cos(heading)])
    side = (np.arange(wide) + .5 - wide / 2) / focal
    ray = d[0] - d[1] * side, d[1] + d[0] * side
    sky = np.clip(np.arange(tall) / max(horizon, 1), 0, 1)[:, None]
    image = np.repeat((np.array([126, 164, 204]) * (1 - sky) + np.array([222, 228, 226]) * sky)[:, None], wide, 1)
    steps = np.geomspace(1.2, reach, 1400)               # distance along the view direction
    if s.get('sea') is not None:
        steps = np.concatenate([steps, np.geomspace(reach, 80000, 90)[1:]])    # the sea's horizon
    P = (eye[0] + np.outer(steps, ray[0]) - s['x0']) / q, (eye[1] + np.outer(steps, ray[1]) - s['z0']) / q
    H, C = sample(h, *P), sample(rgb.astype('f4'), *P)
    if clear:
        H = np.where(steps[:, None] < clear, sample(s['h'], *P), H)
    out = (P[0] < 0) | (P[1] < 0) | (P[0] >= h.shape[1]) | (P[1] >= h.shape[0])
    if s.get('sea') is not None:                          # past the land we have, its edge goes on: sea stays sea
        wet = out & (H <= s['sea'] + .2)
        C[wet], H = PAINT['water'], np.where(wet, s['sea'], H)
        out = np.zeros_like(out)
    row = np.where(out, tall + 9, horizon - focal * (H - level) / steps[:, None])
    skyline = np.minimum.accumulate(row, 0)              # nearest ground hides whatever is lower behind it
    for j in range(wide):
        first = np.searchsorted(-skyline[:, j], -np.arange(tall))
        seen = first < len(steps)
        haze = (1 - np.exp(-steps[first[seen]] / 1500))[:, None]
        image[seen, j] = C[first[seen], j] * (1 - haze) + np.array([205, 214, 220]) * haze
    return image.clip(0, 255).astype(np.uint8)[..., ::-1].copy()


def eye_view(s, h, rgb, eye, aim, up=1.75, wide=1000, tall=480, fov=62, reach=900, clear=0, aim_up=1):
    """What stands before someone at `eye` looking at `aim`."""
    q = s['q']
    eye, aim = np.array(eye[:2], float), np.array(aim[:2], float)
    d = aim - eye
    at = lambda p: float(sample(s['h'], [[(p[0] - s['x0']) / q]], [[(p[1] - s['z0']) / q]])[0, 0])
    level, focal = at(eye) + up, wide / 2 / math.tan(math.radians(fov / 2))
    horizon = tall * .5 + focal * (at(aim) + aim_up - level) / np.hypot(*d)
    heading = math.atan2(d[0], -d[1])
    image = camera_view(s, h, rgb, eye, level, heading, focal, horizon, wide, tall, reach, clear)
    ahead = d / np.hypot(*d)

    def spot(p, lift):
        v = np.array(p[:2], float) - eye
        depth, right = v @ ahead, v @ np.array([-ahead[1], ahead[0]])
        if depth < 1 or abs(right / depth) > wide / 2 / focal:
            return None
        return int(wide / 2 + focal * right / depth), int(horizon - focal * (at(p) + lift - level) / depth)
    return image, spot


def flag(image, spot, pin, tall=2.4):
    a, b = spot(pin, 0), spot(pin, tall)
    if a and b:
        b = (b[0], min(b[1], a[1] - 12))
        cv2.line(image, a, b, (245, 245, 245), 2, cv2.LINE_AA)
        cv2.fillPoly(image, [np.int32([b, (b[0] + 12, b[1] + 4), (b[0], b[1] + 8)])], (40, 40, 220), cv2.LINE_AA)


def label(image, text, at=(12, 26), size=.62):
    (w, h), _ = cv2.getTextSize(text, 0, size, 1)
    x, y = max(0, at[0] - 3), max(0, at[1] - h - 3)
    box = image[y:at[1] + 5, x:at[0] + w + 4]
    box[:] = (box * .45).astype(np.uint8)
    cv2.putText(image, text, at, 0, size, (255, 255, 255), 1, cv2.LINE_AA)


@lru_cache(maxsize=1)
def drawn(folder):
    s = scene(Design(folder))
    return s, with_trees(s, flat=True)[1], with_trees(s)


def hole_sheet(job):
    folder, n = job
    work = Design(folder)
    s, top, (h, rgb) = drawn(folder)
    c = s['c']
    hole = next(h for h in c['holes'] if h['number'] == n)
    spec = next((h for h in work.design['holes'] if h['number'] == n), {})
    line, q = Line(hole['route']), s['q']
    start, end = np.array(line.at(-25)), np.array(line.at(line.length + 40))
    d = (end - start) / np.hypot(*(end - start))
    span = np.hypot(*(end - start)) + 20
    tall, wide = 1460, 560
    k = min(tall / span, wide / 150)
    right = np.array([-d[1], d[0]])
    middle = np.mean([line.at(p) for p in np.linspace(0, line.length, 20)], 0)
    across = float((middle - start) @ right)
    corner = start - d * 10 + right * across
    # page (c, r) -> site
    u, v = np.meshgrid((np.arange(wide) - wide / 2) / k, (tall - np.arange(tall)) / k)
    sx, sz = corner[0] + u * right[0] + v * d[0], corner[1] + u * right[1] + v * d[1]
    plan = cv2.remap(top.astype('f4'), ((sx - s['x0']) / q).astype('f4'), ((sz - s['z0']) / q).astype('f4'), cv2.INTER_LINEAR, borderValue=(225, 225, 220)).clip(0, 255).astype(np.uint8)[..., ::-1].copy()
    to = lambda p: (int(wide / 2 + (np.array(p[:2]) - corner) @ right * k), int(tall - (np.array(p[:2]) - corner) @ d * k))
    cv2.polylines(plan, [np.int32([to(p) for p in line.shape.coords])], False, (255, 255, 255), 1, cv2.LINE_AA)
    for m in range(50, int(line.length), 50):
        p = to(line.at(line.length - m))
        cv2.circle(plan, p, 3, (255, 255, 255), -1, cv2.LINE_AA)
        label(plan, str(m), (p[0] + 6, p[1] + 4), .42)
    for i, b in enumerate(spec.get('bunkers', [])):
        f = next((f for f in c['features']['bunkers'] + c['features']['sand'] if f['id'].startswith(f'hole-{n}-') and f['id'].endswith(f'-{i + 1}')), None)
        if f:
            label(plan, f'b{i + 1}', to(np.mean(f['outline'], 0) - [2, 2]), .42)
    label(plan, f"{n}  {hole.get('name') or ''}  par {hole['par']}  {hole['lengthM']:.0f} m")
    g = next(f for f in c['features']['greens'] if f['hole'] == n)
    tees = [f for f in c['features']['tees'] if f['id'] in hole['tees']]
    tee = np.mean(tees[0]['outline'], 0)
    first = hole['route'][1]
    views = []
    im, spot = eye_view(s, h, rgb, tee, first if hole['par'] > 3 else g['pin'], clear=14)
    flag(im, spot, g['pin'])
    label(im, f"{tees[0].get('name') or 'back'} tee, {tees[0]['toGreenM']:.0f} m")
    views.append(im)
    back = min(150, .6 * line.length)
    im, spot = eye_view(s, h, rgb, line.at(line.length - back), g['pin'], fov=40, clear=10)
    flag(im, spot, g['pin'])
    label(im, f'approach, {back:.0f} m out')
    views.append(im)
    # The green from a low drone, with its contours drawn on.
    shape = LineString(g['outline'] + g['outline'][:1])
    x0, z0, x1, z1 = shape.bounds
    ring = np.round((np.array(g['outline']) - [s['x0'], s['z0']]) / q * 16 - 8).astype(np.int32)
    mask = np.zeros(h.shape, np.uint8)
    cv2.fillPoly(mask, [ring], 1, shift=4)
    level = np.floor(cv2.GaussianBlur(s['h'], (0, 0), 1.5) / .25)
    edge = ((level != np.roll(level, 1, 0)) | (level != np.roll(level, 1, 1))) & (mask > 0)
    marked = rgb.copy()
    marked[edge] = (70, 120, 60)
    im, spot = eye_view(s, h, marked, line.at(line.length - 52), g['pin'], up=15, fov=56, clear=60)
    flag(im, spot, g['pin'])
    label(im, f"green, {g['areaM2']:.0f} m2, {len(g.get('pins', []))} pins, contours every 0.25 m")
    views.append(im)
    sheet = np.hstack([cv2.resize(plan, (wide, 480 * 3)), np.vstack(views)])
    file = work.review / f'hole-{n:02d}.jpg'
    cv2.imwrite(str(file), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return file


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--work', required=True)
    ap.add_argument('--holes', help='Such as 7, or 1-9, or 2,5,11')
    ap.add_argument('--from', dest='eye')
    ap.add_argument('--to')
    ap.add_argument('--up', type=float, default=1.75, help='Eye height, for --from')
    a = ap.parse_args()
    work = Design(a.work)
    if a.holes:
        numbers = [n for part in a.holes.split(',') for n in (range(int(part.split('-')[0]), int(part.split('-')[-1]) + 1))]
        there = {h['number'] for h in work.course['holes']}
        numbers = [n for n in numbers if n in there]
        if not numbers:
            raise SystemExit(f'No such hole; this course has {sorted(there)}')
        workers = min(4, math.ceil(len(numbers) / 3))
        with ProcessPoolExecutor(workers) as pool:
            for f in pool.map(hole_sheet, [(a.work, n) for n in numbers], chunksize=math.ceil(len(numbers) / workers)):
                print(f)
        raise SystemExit
    s = scene(work, 1)
    if a.eye:
        eye, aim = [tuple(map(float, v.split(','))) for v in (a.eye, a.to)]
        im, spot = eye_view(s, *with_trees(s), np.array(eye), aim, up=a.up, wide=1500, tall=760, reach=1600, clear=14)
        for g in s['c']['features']['greens']:
            flag(im, spot, g['pin'])
        cv2.imwrite(str(work.review / 'view.jpg'), im)
        print(work.review / 'view.jpg')
        raise SystemExit
    _, rgb = with_trees(s, flat=True)
    im = rgb.clip(0, 255).astype(np.uint8)[..., ::-1].copy()
    k = min(1, 1800 / max(im.shape[:2]))
    im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    to = lambda p: (int((p[0] - s['x0']) * k), int((p[1] - s['z0']) * k))
    for h in s['c']['holes']:
        cv2.polylines(im, [np.int32([to(p) for p in Line(h['route']).shape.coords])], False, (255, 255, 255), 1, cv2.LINE_AA)
        label(im, str(h['number']), to(h['route'][0]), .7)
    cv2.imwrite(str(work.review / 'design.jpg'), im, [cv2.IMWRITE_JPEG_QUALITY, 90])
    print(work.review / 'design.jpg')
