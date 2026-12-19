"""Step 2: turn top-down pictures of holes into measured outlines.

  trace-plan.py --work WORK --look IMAGE [--crop x0,y0,x1,y1]     enlarge with a pixel grid, to read coordinates from
  trace-plan.py --work WORK                                       trace every plan in pictures.json into design.json

You say where things are in the picture; this finds their edges. For each plan in pictures.json
give the tee, the green centre and the hole's length, which set the scale, and one point inside
each feature. The outline is the region round that point whose colour stays alike, taken at the
most stable setting, and never includes ground that looks more like another marked point: so mark
the plain turf round a green or fairway too, as {"kind": "other", "at": [x, y]}. Each comes out in metres along and beside the line of play, so a hole can
be moved about the site later without tracing it again.

A picture of several holes takes a "holes" list instead; they keep their places in it, at one
scale. A picture of one hole needs "place" {"tee": [x, z], "headingDeg": compass bearing of play}.
Drawn plans are usually too fat for their length: a green that comes out 50 m across. Set
"widthScale" (0.6, say) to pull everything in toward the line of play and shrink greens, tees and
bunkers in place. A plan that does not show the tee can have a "tee" outside the picture.

Coordinates are always pixels of the original image. Look at review/plan-N.jpg afterwards: every
traced edge is drawn on the picture. Fix a bad one with "tolerance" or with your own "outline".
"""
import argparse
import math

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon

from design_lib import FORMAT, Design, Line, largest, polygon, read, write

COLOUR = {'greens': (90, 255, 120), 'fairways': (60, 200, 60), 'bunkers': (0, 215, 255), 'tees': (255, 160, 60), 'water': (255, 200, 0), 'land': (200, 80, 255), 'sea': (255, 90, 90), 'sand': (0, 150, 255),
          'woods': (40, 120, 40), 'trees': (40, 160, 40), 'rocks': (200, 200, 200)}


def picture(path, work):
    for p in (work.dir / path, work.dir / 'pictures' / path):
        if p.exists():
            return cv2.imread(str(p))
    raise SystemExit(f'No picture {path} in {work.dir} or its pictures folder')


def look(work, name, crop):
    im = picture(name, work)
    x0, y0, x1, y1 = crop or (0, 0, im.shape[1], im.shape[0])
    k = 1500 / max(x1 - x0, y1 - y0)
    out = cv2.resize(im[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    step = next(s for s in (5, 10, 20, 50, 100, 200, 500) if (max(x1 - x0, y1 - y0)) / s <= 24)
    for v in range(math.ceil(x0 / step) * step, x1, step):
        c = int((v - x0) * k)
        out[:, c] = (out[:, c] * .6 + np.array([255, 255, 255]) * .4).astype(np.uint8)
        cv2.putText(out, str(v), (c + 2, 12), 0, .42, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(out, str(v), (c + 2, 12), 0, .42, (0, 255, 255), 1, cv2.LINE_AA)
    for v in range(math.ceil(y0 / step) * step, y1, step):
        r = int((v - y0) * k)
        out[r] = (out[r] * .6 + np.array([255, 255, 255]) * .4).astype(np.uint8)
        cv2.putText(out, str(v), (2, r - 3), 0, .42, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(out, str(v), (2, r - 3), 0, .42, (0, 255, 255), 1, cv2.LINE_AA)
    file = work.review / f'look-{x0}-{y0}-{name.split("/")[-1].rsplit(".", 1)[0]}.jpg'
    cv2.imwrite(str(file), out)
    print(f'{file}  (whole picture {im.shape[1]} x {im.shape[0]})')


WEIGHT = np.array([.75, 1.3, 1.3], 'f4')


def colour_at(lab, seed):
    h, w = lab.shape[:2]
    c, r = int(round(seed[0])), int(round(seed[1]))
    if not (0 <= c < w and 0 <= r < h):
        raise SystemExit(f'point {seed} is outside the plan')
    return np.median(lab[max(0, r - 4):r + 5, max(0, c - 4):c + 5].reshape(-1, 3), axis=0), c, r


def region(lab, seed, tolerance, limit, rivals):
    """The alike-coloured patch round a point: closer to its colour than to any rival's, and grown
    until it would burst into its neighbours."""
    here, c, r = colour_at(lab, seed)
    whole, reach = lab.shape[:2], int(3 * math.sqrt(limit)) + 20        # look only as far as the feature could go
    top, left = max(0, r - reach), max(0, c - reach)
    lab = lab[top:r + reach, left:c + reach]
    r, c = r - top, c - left

    def placed(m):
        out = np.zeros(whole, np.uint8)
        out[top:top + m.shape[0], left:left + m.shape[1]] = m
        return out
    off = lambda colour: np.sqrt((((lab - colour.astype('f4')) * WEIGHT) ** 2).sum(-1))
    far = off(here)
    for q in rivals:
        if np.sqrt((((q - here) * WEIGHT) ** 2).sum()) > 4.5:
            far = np.where(off(q) < far, 999, far)

    def patch(t):
        m = (far < t).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        _, marks = cv2.connectedComponents(m, connectivity=4)
        k = marks[r, c]
        if k == 0:
            near = marks[max(0, r - 6):r + 7, max(0, c - 6):c + 7]
            k = np.bincount(near[near > 0]).argmax() if (near > 0).any() else 0
        return (marks == k).astype(np.uint8) if k else None
    if tolerance:
        m = patch(tolerance)
        return None if m is None else placed(m), tolerance
    steps = np.arange(4, 46, 1.5)
    masks = [patch(t) for t in steps]
    sizes = np.array([0 if m is None else int(m.sum()) for m in masks], float)
    best, score = None, -1
    for k in range(1, len(steps) - 1):                    # stable: the size barely changes when the tolerance does
        if sizes[k] < 25 or sizes[k] > limit:
            continue
        if sizes[k] < .5 * max(sizes[j] for j in range(len(sizes)) if sizes[j] <= limit):
            continue
        change = (sizes[k + 1] - sizes[k - 1]) / sizes[k]
        s = 1 / (change + .06) * min(1, steps[k] / 15)
        if s > score:
            best, score = k, s
    if best is None:
        return None, None
    return placed(masks[best]), int(steps[best])


def trace(work):
    book = read(work.dir / 'pictures.json')
    design = read(work.design_file) if work.design_file.exists() else {'format': FORMAT, 'name': book.get('name', 'Untitled'), 'seed': 1}
    holes = {h['number']: h for h in design.get('holes', [])}
    coast = {'land': [], 'sea': []}
    for i, plan in enumerate(book.get('plans', [])):
        im = picture(plan['image'], work)
        x0, y0, x1, y1 = plan.get('crop', (0, 0, im.shape[1], im.shape[0]))
        Z = max(1, min(6, 1400 / max(x1 - x0, y1 - y0)))  # small insets are traced enlarged
        big = cv2.resize(im[y0:y1, x0:x1], None, fx=Z, fy=Z, interpolation=cv2.INTER_CUBIC)
        soft = cv2.bilateralFilter(cv2.GaussianBlur(big, (0, 0), max(.8, Z * .45)), 9, 30, 7)
        lab = cv2.cvtColor(soft.astype('f4') / 255, cv2.COLOR_BGR2LAB)
        show = big.copy()
        near = lambda p: ((p[0] - x0) * Z, (p[1] - y0) * Z)
        many = plan.get('holes', [plan])
        paces = [n['lengthM'] / np.hypot(*np.diff(np.array([n['tee'], *n.get('bends', []), n['green']], float), axis=0).T).sum() for n in many if 'lengthM' in n]
        if len(many) > 1 and any('bendsAt' in n for n in many):
            raise SystemExit('"bendsAt" is for a picture of one hole; with several, give "bends" in pixels')
        shared = plan.get('metresPerPixel') or (float(np.median(paces)) if len(many) > 1 else None)
        for n in many:
            number = n['hole']
            if 'bendsAt' in n:                             # bends known on the site, such as from a tee view: find their pixels
                if 'toGreenDeg' not in n.get('place', {}):
                    raise SystemExit(f'hole {number}: "bendsAt" needs "place": {{"tee": [x, z], "toGreenDeg": bearing from tee to green}}')
                b = math.radians(n['place']['toGreenDeg'])
                tee, go = np.array(n['place']['tee'], float), np.array([math.sin(b), -math.cos(b)])
                way = np.array([tee, *n['bendsAt']], float)
                walked = np.hypot(*np.diff(way, axis=0).T).sum()
                lo, hi = 0, n['lengthM']                  # how far off the green must be for the whole line to have its length
                for _ in range(40):
                    mid = (lo + hi) / 2
                    lo, hi = (mid, hi) if walked + np.hypot(*(tee + go * mid - way[-1])) < n['lengthM'] and mid > (way[-1] - tee) @ go or mid <= (way[-1] - tee) @ go else (lo, mid)
                p0, p1 = np.array(n['tee'], float), np.array(n['green'], float)
                u = (p1 - p0) / np.hypot(*(p1 - p0))
                per = np.hypot(*(p1 - p0)) / lo
                v = (way[1:] - tee) * per
                n = n | {'bends': [(p0 + (q @ go) * u + (q @ np.array([-go[1], go[0]])) * np.array([-u[1], u[0]])).tolist() for q in v]}
            nodes = [n['tee'], *n.get('bends', []), n['green']]
            px = np.array(nodes, float)
            run = np.hypot(*np.diff(px, axis=0).T).sum()
            scale = shared or n['lengthM'] / run           # metres per original pixel
            if shared and abs(run * shared / n.get('lengthM', run * shared) - 1) > .1:
                print(f"hole {n['hole']}: {run * shared:.0f} m at the picture's scale, but {n['lengthM']} m was asked for")
            d = (px[1] - px[0]) / np.hypot(*(px[1] - px[0]))
            if 'place' in n:
                at = n['place']
            elif shared:                                  # one picture of several holes: they keep their places in it, north up
                o = plan.get('origin', many[0]['tee'])
                at = {'tee': ((px[0] - o) * scale).tolist(), 'headingDeg': math.degrees(math.atan2(d[0], -d[1])) + plan.get('upIsDeg', 0)}
                u = math.radians(plan.get('upIsDeg', 0))
                at['tee'] = [at['tee'][0] * math.cos(u) - at['tee'][1] * math.sin(u), at['tee'][0] * math.sin(u) + at['tee'][1] * math.cos(u)]
            else:
                raise SystemExit(f'hole {number}: say where it goes on the site: "place": {{"tee": [x, z], "headingDeg": 0}}')
            if 'toGreenDeg' in at:
                turn = lambda v: math.atan2(v[0], -v[1])
                at = {'tee': at['tee'], 'headingDeg': at['toGreenDeg'] + math.degrees(turn(px[1] - px[0]) - turn(px[-1] - px[0]))}
            t = math.radians(at['headingDeg'])
            ahead, right = np.array([math.sin(t), -math.cos(t)]), np.array([math.cos(t), math.sin(t)])

            def site(points):
                v = (np.asarray(points, float) - px[0]) * scale
                return np.array(at['tee'], float) + (v @ d)[:, None] * ahead + (v @ np.array([-d[1], d[0]]))[:, None] * right
            route = site(px)
            line = Line(route)
            slim = n.get('widthScale', 1)
            hole = {k: v for k, v in holes.get(number, {}).items() if k not in ('_traced',)}
            hole |= {'number': number, 'par': n['par'], 'route': [[round(float(x), 1), round(float(z), 1)] for x, z in route]}
            if n.get('name'):
                hole['name'] = n['name']
            for k in ('bunkers', 'tees', 'trees', 'stands'):
                hole[k] = [q for q in hole.get(k, []) if not q.get('traced')]
            strips = []
            inside = lambda f: near(f['at']) if 'at' in f else polygon([near(p) for p in f['outline']]).representative_point().coords[0]
            seeds = [(f['kind'], colour_at(lab, inside(f))[0]) for f in n['features'] if f['kind'] not in ('sea', 'land') and 0 <= inside(f)[0] < lab.shape[1] and 0 <= inside(f)[1] < lab.shape[0]]
            most = {'greens': 3000, 'tees': 900, 'bunkers': 5000, 'trees': 900, 'fairways': 60000}
            print(f"hole {number}: {scale:.2f} m per pixel")
            for j, f in enumerate(n['features']):
                kind = f['kind']
                if kind == 'other':
                    continue
                if 'outline' in f:
                    shape, how = polygon([near(p) for p in f['outline']]), 'given'
                else:
                    mask, how = region(lab, near(f['at']), f.get('tolerance'), min(.6 * lab.shape[0] * lab.shape[1], most.get(kind, 1e9) / slim * (Z / scale) ** 2),
                                       [q for k, q in seeds if k != kind])
                    if mask is None:
                        print(f'  {kind} at {f["at"]}: no clear edge there. Move the point, or give "tolerance" or "outline"')
                        continue
                    smooth = max(3, int(2 * round(Z * f.get('smooth', 1.2 if kind != 'fairways' else 2.5)) + 1))
                    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (smooth * 2 + 1,) * 2))
                    mask = (cv2.GaussianBlur(mask.astype('f4'), (0, 0), smooth / 2) > .5).astype(np.uint8)
                    ring = max(cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea, default=None)
                    if ring is None or len(ring) < 8:
                        print(f'  {kind} at {f["at"]}: too small to trace; give "outline"')
                        continue
                    shape = largest(Polygon(ring[:, 0, :].astype(float)).buffer(Z * .5 if kind in ('bunkers', 'greens') else 0)).simplify(Z * .35)
                cv2.polylines(show, [np.int32(shape.exterior.coords)], True, COLOUR.get(kind, (255, 255, 255)), 2, cv2.LINE_AA)
                c = shape.representative_point()
                cv2.putText(show, str(j + 1), (int(c.x) - 6, int(c.y) + 5), 0, .6, (0, 0, 0), 4, cv2.LINE_AA)
                cv2.putText(show, str(j + 1), (int(c.x) - 6, int(c.y) + 5), 0, .6, (255, 255, 255), 1, cv2.LINE_AA)
                pts = site(np.array(shape.exterior.coords)[:-1] / Z + [x0, y0])
                where = np.array([line.locate(*p) for p in pts]) * [1, slim]
                if kind in ('greens', 'tees', 'bunkers', 'trees'):
                    hub = Polygon(where).centroid
                    where = (where - [hub.x, hub.y]) * [slim, 1] * f.get('scale', 1) + [hub.x, hub.y]
                real = Polygon([line.at(*p) for p in where]).buffer(0)
                out = lambda origin=0: [[round(u - origin, 1), round(v, 1)] for u, v in where]
                middle = line.locate(real.centroid.x, real.centroid.y)
                keep = {k: v for k, v in f.items() if k not in ('kind', 'at', 'outline', 'tolerance', 'smooth')} | {'traced': plan['image']}
                print(f'  {j + 1:2d} {kind:9s} {real.area:6.0f} m2, {middle[0]:4.0f} m along, {middle[1]:+4.0f} m to the side  ({how if how == "given" else f"tolerance {how}"})')
                if kind == 'greens' and real.area > 1200:
                    print('     WARNING that is larger than any sensible green: it has spilled over its surround. Mark turf beside it as "other", lower its tolerance, or check lengthM')
                if kind == 'greens':
                    hole['green'] = {k: v for k, v in hole.get('green', {}).items() if k != 'size'} | {'outline': out(line.length)} | keep
                elif kind == 'fairways':
                    strips.append({'outline': out()} | keep)
                elif kind == 'bunkers':
                    hole['bunkers'].append({'outline': out(), 'along': round(middle[0], 1), 'side': round(middle[1], 1)} | keep)
                elif kind == 'sand':
                    hole['bunkers'].append({'kind': 'waste', 'outline': out(), 'along': round(middle[0], 1), 'side': round(middle[1], 1)} | keep)
                elif kind == 'tees':
                    hole['tees'].append({'outline': out(), 'along': round(middle[0], 1), 'side': round(middle[1], 1)} | keep)
                elif kind == 'woods':
                    hole['stands'].append({'outline': out()} | keep)
                elif kind == 'trees':
                    hole['trees'].append({'along': round(middle[0], 1), 'side': round(middle[1], 1), 'crownRadiusM': round(math.sqrt(real.area / math.pi), 1)} | keep)
                elif kind == 'water':
                    w = [q for q in design.get('water', []) if q.get('id') != f.get('id', f'hole-{number}-water-{j + 1}')]
                    design['water'] = w + [{'id': f.get('id', f'hole-{number}-water-{j + 1}'), 'hole': number, 'outline': out()} | keep]
                elif kind in coast:
                    coast[kind].append({'hole': number, 'outline': out()} | keep)
                elif kind == 'rocks':
                    r = design.setdefault('land', {}).setdefault('rocks', [])
                    r[:] = [q for q in r if q.get('id') != f'hole-{number}-rock-{j + 1}'] + [{'id': f'hole-{number}-rock-{j + 1}', 'hole': number, 'outline': out(), 'heightM': f.get('heightM', 5)} | keep]
                else:
                    raise SystemExit(f'feature kind "{kind}" is not one of {", ".join(COLOUR)}')
            if strips:
                hole['fairway'] = strips
            elif par_three(hole) and 'fairway' not in hole:
                hole['fairway'] = []
            for k in ('tees', 'trees', 'stands', 'bunkers'):
                if not hole[k]:
                    hole.pop(k)
            holes[number] = hole
            cv2.polylines(show, [np.int32([near(p) for p in nodes])], False, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.circle(show, tuple(int(v) for v in near(n['tee'])), 6, (0, 0, 255), -1, cv2.LINE_AA)
        file = work.review / f'plan-{i + 1}.jpg'
        cv2.imwrite(str(file), show, [cv2.IMWRITE_JPEG_QUALITY, 90])
        print(file)
    design['holes'] = [holes[k] for k in sorted(holes)]
    for kind, found in coast.items():
        if found:
            shore = design.setdefault('land', {}).setdefault('coast', {})
            shore[kind] = [q for q in shore.get(kind, []) if not (isinstance(q, dict) and q.get('traced'))] + found
    write(work.design_file, design)
    print(work.design_file)


par_three = lambda hole: hole.get('par') == 3
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--look', metavar='IMAGE')
ap.add_argument('--crop')
a = ap.parse_args()
work = Design(a.work)
if a.look:
    look(work, a.look, [int(v) for v in a.crop.split(',')] if a.crop else None)
else:
    trace(work)
