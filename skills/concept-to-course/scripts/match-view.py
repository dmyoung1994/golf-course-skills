"""Step 5: stand where the picture was taken, and compare.

  match-view.py --work WORK                  every view in pictures.json
  match-view.py --work WORK --view 2         one of them
  match-view.py --work WORK --view 1 --pixel 640,420   where that pixel lies on the hole
  match-view.py --work WORK --view 2 --keep  also write the trees and outlines measured in it to design.json

Each view lists a few things you can point to in both the picture and the course: the green, a
bunker, a tee marker. From those this works out the camera (place, height, direction, lens), then
  - draws our course from that camera beside the picture, and our outlines on top of the picture;
  - says for each point how many metres off it is, sideways and in height: the list of what to fix;
  - puts trees and outlines you marked in the picture onto the ground, in metres on the hole;
  - reads the skyline, the sun and each surface's colour out of the picture.
Writes review/match-N.jpg and match.json. Coordinates are pixels of the original image.
"""
import argparse
import importlib
import math

import cv2
import numpy as np
from scipy.optimize import least_squares

from shapely import contains_xy
from shapely.geometry import LineString, Point

from design_lib import Design, Line, read, write
from course_lib import Terrain, polygon_of

draw = importlib.import_module('draw-design')
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--view', type=int)
ap.add_argument('--keep', action='store_true')
ap.add_argument('--no-trees', action='store_true', help='Leave the trees out of the drawing, to see what stands behind them')
ap.add_argument('--pixel', action='append', default=[], metavar='X,Y[,LEVEL]', help='Say where on the hole this pixel lies: on the ground, at sea level, and at LEVEL if given')
a = ap.parse_args()
work = Design(a.work)
c, t = work.course, Terrain(work)
F = c['features']
lines = {h['number']: Line(h['route']) for h in c['holes']}
water = [f for f in F['water']]
EDGE = {'greens': (120, 255, 140), 'fairways': (60, 220, 60), 'tees': (255, 170, 60), 'bunkers': (0, 220, 255), 'sand': (0, 150, 255), 'water': (255, 130, 60)}


def ground(x, z):
    """Height a camera sees: the land, or the water lying on it."""
    h = float(t.at(x, z))
    return max([h] + [f['surfaceM'] for f in water if h < f['surfaceM'] and polygon_of(f).contains(Point(x, z))])


def where(what, hole):
    """Site position of something named in a view."""
    if isinstance(what, (list, tuple)):
        return (*what, ground(*what))
    if isinstance(what, dict):
        p = lines[what.get('hole', hole)].at(what['along'], what.get('side', 0))
        return (*p, ground(*p) + what.get('upM', 0))
    kind, _, which = what.partition(':')
    g = next(f for f in F['greens'] if f['hole'] == hole)
    if kind == 'pin':
        return tuple(g['pin'])
    if kind == 'green':
        p = np.array(g['outline'])
        front = lines[hole].heading(1e9)
        along = (p - p.mean(0)) @ front
        side = (p - p.mean(0)) @ np.array([-front[1], front[0]])
        q = {'': p.mean(0), 'front': p[along.argmin()], 'back': p[along.argmax()], 'left': p[side.argmin()], 'right': p[side.argmax()]}[which]
    elif kind in ('bunker', 'tee', 'water'):
        name = f'hole-{hole}-{kind}-{which}'
        f = next((f for k in ('bunkers', 'sand', 'tees', 'water') for f in F[k] if f['id'] in (name, which)), None)
        if f is None:
            raise SystemExit(f'{what}: no feature {name}')
        q = np.mean(f['outline'], 0)
    else:
        raise SystemExit(f'point "{what}" is not green, green:front|back|left|right, pin, bunker:N, tee:NAME, water:ID, [x, z] or along/side')
    return (*q, ground(*q))


def project(cam, p):
    v = np.array([p[0] - cam['x'], p[1] - cam['z']])
    d = np.array([math.sin(cam['heading']), -math.cos(cam['heading'])])
    depth, right = v @ d, v @ np.array([-d[1], d[0]])
    depth = max(depth, .5)
    return cam['cx'] + cam['f'] * right / depth, cam['horizon'] - cam['f'] * (p[2] - cam['y']) / depth, depth


def solve(view, size, hole):
    """Camera that best explains the marked points, leaning on what golf pictures usually are."""
    h, w = size
    guess = view.get('camera', {})
    start = where(guess.get('at', f"tee:{next(f['name'] for f in F['tees'] if f['hole'] == hole)}"), hole)
    pts = [(q['at'], where(q['is'], hole), q.get('weight', 1)) for q in view['points']]
    aim = np.mean([p[1][:2] for p in pts], 0) - start[:2]
    fov, up = guess.get('fovDeg', 58), guess.get('upM', 4)
    fixed = view.get('horizon')
    give = guess.get('looseM', 10)
    first = np.array([0, 0, up, math.atan2(aim[0], -aim[1]), fov, fixed if fixed is not None else h * .3])

    def cam(v):
        return {'x': start[0] + v[0], 'z': start[1] + v[1], 'y': start[2] + v[2], 'heading': v[3], 'f': w / 2 / math.tan(math.radians(np.clip(v[4], 8, 120) / 2)), 'cx': w / 2,
                'horizon': fixed if fixed is not None else v[5]}

    def miss(v):
        k = cam(v)
        out = []
        for (u0, v0), p, weight in pts:
            u, r, _ = project(k, p)
            out += [(u - u0) / w * 100 * weight, (r - v0) / w * 100 * weight]
        return np.array(out + [(v[0]) / give * 1.5, (v[1]) / give * 1.5, (v[2] - up) / max(2, .5 * up) * 1.2, (v[4] - fov) / 20, (v[5] - first[5]) / h * 4, max(0, 1.2 - v[2]) * 20])
    best = min((least_squares(miss, first + [0, 0, 0, turn, 0, 0], loss='soft_l1', x_scale=[5, 5, 2, .1, 10, h * .1]) for turn in (-.2, 0, .2)), key=lambda s: s.cost)
    return cam(best.x), best.x, pts


def to_ground(cam, at, reach=2500):
    """The spot of ground seen at a pixel."""
    u, v = at
    side = (u - cam['cx']) / cam['f']
    rise = -(v - cam['horizon']) / cam['f']
    d = np.array([math.sin(cam['heading']), -math.cos(cam['heading'])])
    s = np.geomspace(2, reach, 4000)
    x, z = cam['x'] + s * (d[0] - d[1] * side), cam['z'] + s * (d[1] + d[0] * side)
    under = np.array(t.at(x, z))
    if t.manifest.get('sea') is not None:
        under = np.maximum(under, t.manifest['sea'])
    for ring, level in lakes:
        under = np.where((under < level) & contains_xy(ring, x, z), level, under)
    hit = np.flatnonzero(cam['y'] + s * rise <= under)
    return (float(x[hit[0]]), float(z[hit[0]]), float(s[hit[0]])) if len(hit) else None


def to_level(cam, at, level, reach=2500):
    """The spot at a pixel on a flat surface. Every point of a shoreline lies at the water's height."""
    drop = max(at[1] - cam['horizon'], cam['f'] * (cam['y'] - level) / reach)
    s = cam['f'] * (cam['y'] - level) / drop
    side = s * (at[0] - cam['cx']) / cam['f']
    d = math.sin(cam['heading']), -math.cos(cam['heading'])
    return cam['x'] + s * d[0] - side * d[1], cam['z'] + s * d[1] + side * d[0], s


def frame_tree(cam, q, hole, wide, mix):
    """A tree beside the camera that frames the view. Its distance cannot be read off the ground it
    stands on, so every free spot near that line of sight is tried: the tree has to reach the same
    height in the picture without growing far from the size such a tree is."""
    eye = np.array([cam['x'], cam['z']])
    up = min(max(cam['y'] - ground(*eye), 2), 6)
    if 'from' in q:                                       # frame the view from another tee than the camera's
        p = where(q['from'], hole)
        eye = np.array(p[:2]) - lines[hole].heading(lines[hole].locate(*p[:2])[0]) * 8
    level = ground(*eye) + up
    f = min(cam['f'], wide / 2 / math.tan(math.radians(27.5)))        # pictures that squeeze the hole still draw what is near through an ordinary lens
    kind = next((m for m in mix if m.get('species') == q.get('species')), mix[0] if mix else {})
    tall = q.get('heightM', max(kind.get('heightM', [10, 14])))
    share = (q['foot'][1] - q['top'][1]) / f              # height over distance: what the eye sees
    ratio = kind.get('crownOfHeight', .3)
    off = math.atan((q['foot'][0] - cam['cx']) / f)
    best = None
    for turn in np.radians(np.arange(0, 25, 3)):
        b = cam['heading'] + off + math.copysign(turn, off)
        for size in np.arange(.7, 1.6, .05):
            far = tall * size / share
            x, z = eye + far * np.array([math.sin(b), -math.cos(b)])
            low = ground(x, z)
            hh = level - low + far * (cam['horizon'] - q['top'][1]) / f
            fits = .6 * tall < hh < 1.6 * tall
            hh = hh if fits else tall * size              # the land here stands too high or low for it: keep its size
            foot = (level - low) / far - (q['foot'][1] - cam['horizon']) / f        # how far below its place in the picture it stands
            here, crown = Point(x, z), hh * ratio
            free = all(polygon_of(g).distance(here) > crown + room for k, room in (('tees', 14), ('greens', 14), ('fairways', 4), ('bunkers', 2)) for g in F[k]) \
                and all(polygon_of(g).distance(here) > 2 for g in water)
            cost = abs(math.log(hh / tall)) + 2 * turn + 1.5 * abs(foot) + (not fits)
            if free and (best is None or cost < best[0]):
                best = cost, x, z, hh, crown, far
    if best is None:
        print(f"  framing tree at {q['foot']}: no room for it beside the tee. Bring the land out there (coast, spots), or leave it out")
        return None
    _, x, z, hh, crown, far = best
    u, w = lines[hole].locate(x, z)
    print(f"  framing tree: {u:.0f} m along, {w:+.0f} m, {hh:.0f} m tall, {far:.0f} m from the eye")
    return {'along': round(u, 1), 'side': round(w, 1), 'heightM': round(hh, 1), 'crownRadiusM': round(crown, 1), 'species': q.get('species'), 'why': 'frames the view from the tee'}


def wind_from_caps(im, boxes):
    """Wind over open water from the share of it that is breaking white (Monahan and O'Muircheartaigh 1980)."""
    white = total = 0
    for x0, y0, x1, y1 in boxes:
        hsv = cv2.cvtColor(im[y0:y1, x0:x1], cv2.COLOR_BGR2HSV).astype(float)
        v, s_ = hsv[..., 2], hsv[..., 1]
        white += int(((v > 1.6 * np.median(v)) & (v > 120) & (s_ < 110)).sum())
        total += v.size
    share = white / max(total, 1)
    return share, min(20., (share / 3.84e-6) ** (1 / 3.41)) if share > 0 else 2.


book = read(work.dir / 'pictures.json')
lakes = [(polygon_of(f), f['surfaceM']) for f in water if f.get('name') != 'sea']
sea = t.manifest.get('sea')
design = work.design
s = draw.scene(work)
h_, rgb_ = (s['h'], s['rgb']) if a.no_trees else draw.with_trees(s)
out = {}
for i, view in enumerate(book.get('views', [])):
    if a.view and a.view != i + 1:
        continue
    hole = view['hole']
    name = view['image']
    im = next((cv2.imread(str(p)) for p in (work.dir / name, work.dir / 'pictures' / name) if p.exists()), None)
    if im is None:
        raise SystemExit(f'No picture {name}')
    if 'crop' in view:
        raise SystemExit('Crop the picture into its own file first')
    H, W = im.shape[:2]
    cam, v, pts = solve(view, (H, W), hole)
    fov = 2 * math.degrees(math.atan(W / 2 / cam['f']))
    line = lines[hole]
    at = line.locate(cam['x'], cam['z'])
    print(f"view {i + 1} ({name}), hole {hole}: camera {at[0]:+.0f} m along, {at[1]:+.0f} to the side, {cam['y'] - ground(cam['x'], cam['z']):.1f} m above the ground, lens {fov:.0f} degrees")
    for told in a.pixel:
        u, v_, *level = map(float, told.split(','))
        for what, p in (('on the ground', to_ground(cam, (u, v_))), *((f'at {q:g} m', to_level(cam, (u, v_), q)) for q in ([sea] if sea is not None else []) + level)):
            print(f"  pixel {u:.0f},{v_:.0f} {what}: " + ('sky' if p is None else '{:.1f} along, {:+.1f} to the side, {:.0f} m away'.format(*line.locate(p[0], p[1])[:2], p[2])))
    stand = cam['y'] - ground(cam['x'], cam['z'])
    if fov < 45:
        print(f'  the picture draws the hole about {math.tan(math.radians(29)) * 2 * cam["f"] / W:.1f} times shorter than its yardage. Keep the yardage; the foreground will not line up')
    expect = view.get('camera', {}).get('upM', 4)
    if abs(stand - expect) > 2:
        print(f"  the view is from {stand:.0f} m up, not {expect:g}: {'raise' if stand > expect else 'lower'} the ground at the camera by {abs(stand - expect):.0f} m, or {'lower' if stand > expect else 'raise'} what it looks at")
    record = {'image': name, 'hole': hole, 'camera': {'x': round(cam['x'], 2), 'z': round(cam['z'], 2), 'heightM': round(cam['y'], 2), 'headingDeg': round(math.degrees(cam['heading']) % 360, 2), 'fovDeg': round(fov, 2), 'horizonFromTop': round(cam['horizon'] / H, 4)}, 'points': []}
    for q, (px, p, _) in zip(view['points'], pts):
        u, r, depth = project(cam, p)
        side, high = (px[0] - u) * depth / cam['f'], (r - px[1]) * depth / cam['f']
        label = q['is'] if isinstance(q['is'], str) else str(q['is'])
        record['points'].append({'is': q['is'], 'pixelsOff': round(math.hypot(px[0] - u, px[1] - r)), 'sideM': round(side, 1), 'upM': round(high, 1), 'distanceM': round(depth)})
        told = [f"{'right' if side > 0 else 'left'} {abs(side):.0f} m"] * int(abs(side) > 1.5 + .01 * depth) + [f"{'up' if high > 0 else 'down'} {abs(high):.1f} m"] * int(abs(high) > .4 + .006 * depth)
        print(f"  {label:16s} {depth:4.0f} m away, {record['points'][-1]['pixelsOff']:4d} px off" + (': to match the picture move it ' + ' and '.join(told) if told else ''))
    errs = [p['pixelsOff'] / W for p in record['points']]
    print(f'  typical miss {np.median(errs):.1%} of the picture width')
    # What the picture shows that the course can use.
    seen = {}
    if view.get('skyline'):
        record['skyline'] = [[round(math.degrees(cam['heading'] + math.atan((x - cam['cx']) / cam['f'])) % 360, 1), round(math.degrees(math.atan((cam['horizon'] - y) / cam['f'])), 2)] for x, y in view['skyline']]
    if view.get('sun'):
        x, y = view['sun']
        record['sun'] = {'bearingDeg': round(math.degrees(cam['heading'] + math.atan((x - cam['cx']) / cam['f'])) % 360, 1), 'elevationDeg': round(math.degrees(math.atan((cam['horizon'] - y) / cam['f'])), 1)}
        print(f"  sun at {record['sun']['bearingDeg']:.0f} degrees, {record['sun']['elevationDeg']:.0f} above the horizon")
    if view.get('colours'):
        lin = np.where(im / 255 <= .04045, im / 255 / 12.92, ((im / 255 + .055) / 1.055) ** 2.4)
        for what, boxes in view['colours'].items():
            patch = np.concatenate([lin[y0:y1, x0:x1].reshape(-1, 3) for x0, y0, x1, y1 in boxes])
            m = np.median(patch, 0)[::-1]
            seen[what] = (m, float(m @ [.2126, .7152, .0722]))
        base = seen.get('fairway', next(iter(seen.values())))[1]
        srgb = lambda m: [int(round(255 * (12.92 * q if q <= .0031308 else 1.055 * q ** (1 / 2.4) - .055))) for q in m]
        record['colours'] = {k: {'srgb': srgb(m), 'brightnessToFairway': round(q / base, 2)} for k, (m, q) in seen.items()}
        if any(q['brightnessToFairway'] > 3.5 or q['brightnessToFairway'] < .1 for q in record['colours'].values()):
            print('  WARNING the fairway box is far darker or lighter than the rest: it has probably landed on shade or rock. Move it, or use the green')
        print('  brightness against the fairway: ' + ', '.join(f"{k} {q['brightnessToFairway']:g}" for k, q in record['colours'].items()))
    if view.get('seaBoxes'):
        share, wind = wind_from_caps(im, view['seaBoxes'])
        record['sea'] = {'windMps': round(wind, 1), 'whitecaps': round(share, 3)}
        print(f"  sea: {share:.1%} of it breaks white, a wind of about {wind:.0f} m/s")
    target = next(h for h in design['holes'] if h['number'] == hole)
    grown, shapes = [], []
    for q in view.get('trees', []):                       # foot and top of a tree, and its crown's left and right edge
        if q.get('frames'):
            tree = frame_tree(cam, q, hole, W, design.get('planting', {}).get('mix', []))
            if tree:
                grown.append({k: v for k, v in tree.items() if v is not None} | {'traced': name})
            continue
        foot = to_ground(cam, q['foot'])
        if foot is None:
            print(f"  tree at {q['foot']}: that pixel is sky")
            continue
        depth = foot[2]
        tree = {'along': round(line.locate(*foot[:2])[0], 1), 'side': round(line.locate(*foot[:2])[1], 1), 'heightM': round((q['foot'][1] - q['top'][1]) * depth / cam['f'], 1), 'species': q.get('species'), 'traced': name}
        if 'crown' in q:
            tree['crownRadiusM'] = round((q['crown'][1] - q['crown'][0]) * depth / cam['f'] / 2, 1)
        if not 2 <= tree['heightM'] <= 45 or tree.get('crownRadiusM', 5) > 16 or depth < 30:
            print(f"  tree at {q['foot']}: comes out {tree['heightM']:.0f} m tall {depth:.0f} m away, so it is left out. " + ('Too near the camera to measure on the ground: mark it "frames": true' if depth < 60 else 'Its foot is seen past the crest: mark it a little lower, or place it by hand'))
            continue
        grown.append({k: v for k, v in tree.items() if v is not None})
        print(f"  tree: {tree['along']:.0f} m along, {tree['side']:+.0f} m, {tree['heightM']:.0f} m tall" + (f", crown {2 * tree['crownRadiusM']:.0f} m wide" if 'crown' in q else ''))
    stacks = []
    for q in view.get('rocks', []):                       # foot and top of a rock or sea stack, and its left and right edge
        foot = to_ground(cam, q['foot']) if q.get('onLand') or sea is None else to_level(cam, q['foot'], sea)
        if foot is None or not 30 <= foot[2] <= 900:
            print(f"  rock at {q['foot']}: " + ('that pixel is sky' if foot is None else f'{foot[2]:.0f} m away, ' + ('too near the camera to measure in this picture' if foot[2] < 30 else 'too far to be worth building')))
            continue
        if not q.get('onLand') and sea is not None and float(t.at(*foot[:2])) > sea + 3:
            near = [r for r in design.get('land', {}).get('rocks', []) if r.get('traced') == name and r.get('hole') == hole and 'at' in r and math.dist(line.at(*r['at']), foot[:2]) < r['sizeM'] + 4]
        else:
            near = True                                    # in the sea, or said to be on land
        if not near:
            print(f"  rock at {q['foot']}: falls on our land. Correct the coast there first, or say \"onLand\": true")
            continue
        size = (q['across'][1] - q['across'][0]) * foot[2] / cam['f']
        high = (q['foot'][1] - q['top'][1]) * foot[2] / cam['f']
        deep, low = min(size, max(8, 1.6 * high)), (sea if not q.get('onLand') and sea is not None else float(t.at(*foot[:2])))
        # Its top is over its middle, further off than its foot: carry the line of sight on to there.
        high = max(1, cam['y'] - (cam['y'] - low - high) * (foot[2] + deep / 2) / foot[2] - low)
        u, w = line.locate(*foot[:2])
        stacks.append({'hole': hole, 'at': [round(u + deep / 2, 1), round(w, 1)], 'sizeM': round(size, 1), 'deepM': round(deep, 1), 'heightM': round(high, 1), 'traced': name} | ({'onLand': True} if q.get('onLand') else {}))
        print(f"  rock: {u:.0f} m along, {w:+.0f} m, {size:.0f} m across, {stacks[-1]['heightM']:.0f} m high")
    for q in view.get('features', []):
        level = None
        if q['kind'] in ('sea', 'land'):
            level = sea or 0
        elif q['kind'] == 'water':
            had = next((w for w in design.get('water', []) if w.get('id') == q.get('id') and 'levelM' in w), {})
            level = q.get('levelM', had.get('levelM'))
            if level is None:
                seen_at = [to_ground(cam, p) for p in q['outline']]
                level = round(float(np.median([t.at(p[0], p[1]) for p in seen_at if p])), 2) if any(seen_at) else 0
        if level is not None and level > cam['y'] - 1:
            print(f"  {q['kind']}: its level, {level:g} m, is not below the camera")
            continue
        spots = [to_ground(cam, p) if level is None else to_level(cam, p, level) for p in q['outline']]
        if any(p is None for p in spots):
            print(f"  {q['kind']}: part of that outline is sky")
            continue
        ring = np.array([line.locate(p[0], p[1]) for p in spots])
        m = (ring.min(0) + ring.max(0)) / 2
        if q['kind'] == 'bunkers':                        # seen nearly edge-on, depth is a guess: never much deeper than wide
            away = np.array([m[0] - at[0], m[1] - at[1]]) / max(1, math.hypot(m[0] - at[0], m[1] - at[1]))
            over = np.array([-away[1], away[0]])
            a_, o_ = (ring - m) @ away, (ring - m) @ over
            deep = np.clip(np.ptp(a_), .45 * np.ptp(o_), 1.1 * np.ptp(o_)) / max(np.ptp(a_), .1)
            ring = m + (a_ * deep)[:, None] * away + o_[:, None] * over
        shapes.append({'kind': q['kind']} | ({'levelM': level} if q['kind'] == 'water' else {}) | {'outline': [[round(float(u), 1), round(float(w), 1)] for u, w in ring], 'along': round(float(m[0]), 1), 'side': round(float(m[1]), 1), 'traced': name} | {k: w for k, w in q.items() if k not in ('kind', 'outline')})
        print(f"  {q['kind']}: {m[0]:.0f} m along, {m[1]:+.0f} m, {np.ptp(ring[:, 0]):.0f} m long and {np.ptp(ring[:, 1]):.0f} wide")
    record |= {'trees': grown, 'rocks': stacks, 'features': shapes}
    if a.keep:
        target['trees'] = [q for q in target.get('trees', []) if q.get('traced') != name] + grown
        target['bunkers'] = [q for q in target.get('bunkers', []) if q.get('traced') != name]
        for k in [dict(q) for q in shapes]:
            kind = k.pop('kind')
            if kind == 'bunkers':
                target['bunkers'].append(k)
            elif kind == 'water':
                design['water'] = [q for q in design.get('water', []) if q.get('id') != k.get('id')] + [k | {'hole': hole, 'id': k.get('id', f'hole-{hole}-water')}]
            elif kind == 'fairways':
                target['fairway'] = [k]
            elif kind in ('sea', 'land'):
                shore = design.setdefault('land', {}).setdefault('coast', {})
                shore[kind] = [q for q in shore.get(kind, []) if not (isinstance(q, dict) and q.get('traced') == name)] + [{'hole': hole, 'outline': k['outline'], 'traced': name}]
            else:
                print(f'  {kind} from a view is not written to the design; copy it from match.json')
        if stacks or design.get('land', {}).get('rocks'):
            design['land']['rocks'] = [q for q in design['land'].get('rocks', []) if q.get('traced') != name] + stacks
        env = design.setdefault('environment', {})
        if 'sun' in record:
            env['sun'] = record['sun']
        if 'sea' in record and record['sea']['windMps'] <= (env.get('sea') or {}).get('windMps', 99):     # the calmest view: surf and glare only add white
            env['sea'] = record['sea']
        env['cameras'] = env.get('cameras', {}) | {name: {'x': round(float(cam['x']), 1), 'z': round(float(cam['z']), 1), 'heightM': round(float(cam['y']), 1), 'bearingDeg': round(math.degrees(cam['heading']) % 360, 1),
                                                          'downDeg': round(math.degrees(math.atan((H / 2 - cam['horizon']) / cam['f'])), 1), 'verticalFovDeg': round(math.degrees(2 * math.atan(H / 2 / cam['f'])), 1), 'aspect': round(W / H, 3)}}
        if 'colours' in record:
            env['colours'] = env.get('colours', {}) | record['colours']
        if 'skyline' in record:                           # each view fills in its own part of the horizon
            b0, b1 = record['skyline'][0][0], record['skyline'][-1][0]
            env['skyline'] = sorted([q for q in env.get('skyline', []) if (q[0] - b0 + 3) % 360 > (b1 - b0) % 360 + 6] + record['skyline'])
    # Does the line of play still run down the fairway?
    strip = next((np.array([line.at(*p) for p in k['outline']]) for k in shapes if k['kind'] == 'fairways'), None)
    if strip is not None:
        from design_lib import polygon
        strip = polygon(strip)
        tee, end = np.array(line.at(0, 0)), np.array(line.at(line.length, 0))
        go = (end - tee) / np.hypot(*(end - tee))
        over = np.array([-go[1], go[0]])
        par = next(h['par'] for h in c['holes'] if h['number'] == hole)
        middles = []
        for share in (.62,) if par == 4 else (.46, .76):
            p = tee + go * share * np.hypot(*(end - tee))
            cut = strip.intersection(LineString([p - over * 200, p + over * 200]))
            if not cut.is_empty:
                middles.append([round(v) for v in max(getattr(cut, 'geoms', [cut]), key=lambda g: g.length).centroid.coords[0]])
        off = max((abs(line.locate(*m)[1]) for m in middles), default=0)
        if off > 12:
            print(f'  the fairway runs {off:.0f} m off the line of play. In pictures.json give this hole "bendsAt": {middles}, and "place" {{"tee": {[round(float(v), 1) for v in tee]}, "toGreenDeg": {math.degrees(math.atan2(go[0], -go[1])) % 360:.1f}}}; then trace, build and --keep again')
    # Picture and course, side by side from one camera.
    wide = 1000
    k = wide / W
    tall = int(H * k)
    ours = draw.camera_view(s, h_, rgb_, np.array([cam['x'], cam['z']]), cam['y'], cam['heading'], cam['f'] * k, cam['horizon'] * k, wide, tall)
    left = cv2.resize(im, (wide, tall), interpolation=cv2.INTER_AREA)
    for kind, colour in EDGE.items():
        for f in F[kind]:
            if f.get('hole') not in (hole, None) and kind != 'water':
                continue
            p = np.array(f['outline'] + f['outline'][:1])
            if len(p) > 600:
                p = p[::len(p) // 600]
            level = f.get('surfaceM')
            v3 = [project(cam, (x, z, level if level is not None else float(t.at(x, z)))) for x, z in p]
            gap = np.linspace(.02, .985, 70)
            clear = []
            for (x, z), q in zip(p, v3):
                y = level if level is not None else float(t.at(x, z))
                clear.append(q[2] > 2 and bool((t.at(cam['x'] + (x - cam['x']) * gap, cam['z'] + (z - cam['z']) * gap) < cam['y'] + (y - cam['y']) * gap + .35).all()))
            for (q0, ok0), (q1, ok1) in zip(zip(v3, clear), zip(v3[1:], clear[1:])):
                if ok0 and ok1:
                    e = [(int(np.clip(q[0] * k, -5000, 5000)), int(np.clip(q[1] * k, -5000, 5000))) for q in (q0, q1)]
                    cv2.line(left, *e, colour, 1 if kind == 'water' else 2, cv2.LINE_AA)
    for q, (px, p, _) in zip(view['points'], pts):
        u, r, _ = project(cam, p)
        cv2.line(left, (int(px[0] * k), int(px[1] * k)), (int(np.clip(u * k, -5000, 5000)), int(np.clip(r * k, -5000, 5000))), (60, 60, 255), 2, cv2.LINE_AA)
        cv2.circle(left, (int(px[0] * k), int(px[1] * k)), 5, (60, 60, 255), -1, cv2.LINE_AA)
    draw.label(left, 'the picture, with our outlines on it; red lines are misses')
    draw.label(ours, 'our course from the same camera')
    file = work.review / f'match-{i + 1}.jpg'
    cv2.imwrite(str(file), np.hstack([left, ours]), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f'  {file}')
    out[str(i + 1)] = record
if a.keep:
    write(work.design_file, design)
old = read(work.dir / 'match.json') if (work.dir / 'match.json').exists() else {}
write(work.dir / 'match.json', old | out)
