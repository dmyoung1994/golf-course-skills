"""Step 4: replace mapped bunker outlines with the sand the aerial shows, where it agrees.

  trace-bunkers.py --work WORK --images 2025may,2023oct [--sand 2025may=170] [--keep-mapped ID,ID]
                   [--use ID=2023oct] [--add found-120-45]

Images are tried in the order given, per bunker; list the best view of open sand first, not the
newest. A trace is accepted only when it has the mapped shape: overlap at least 0.83 and area 88-120% of
the map's (smaller usually means shade or a tree over the sand), after allowing the map to sit up to --max-offset-m off. Otherwise (shade, trees, covered
sand) the mapped outline stays, at full detail. Where a shadow cuts one bunker into pieces, sand that is
dark but not green joins them again, inside the mapped outline and for a third of the area at most;
the status then says "joined across shade". An image that shows it all in the open is preferred. A trace can pass with a small bite where a tree
overhangs: find those on the review sheet and pass their IDs to --keep-mapped,
or to --use with another of the images if that one shows the edge cleanly.
Re-running starts from the mapped outlines again, so repeat the IDs you decided on.

It also looks near the holes, in the newest of these images that covers
each hole, for sand the map does not have, and shows
each patch in pink with an ID. Pass the real bunkers to --add; the rest are paths, soil or roofs.
Writes WORK/review/bunkers.png: map blue, accepted trace yellow, rejected trace red. Look at it.
"""
import argparse
import math
from collections import Counter, defaultdict

import cv2
import numpy as np
import rasterio
from PIL import Image, ImageDraw
from rasterio.windows import Window
from shapely.affinity import translate
from shapely.geometry import LineString, Polygon

from course_lib import Terrain, Work, largest, note_source, polygon_of, route_line, set_outline

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--images', required=True)
ap.add_argument('--sand', default='', help='Brightness threshold per image, NAME=VALUE. Default: found from the mapped bunkers')
ap.add_argument('--keep-mapped', default='', help='Bunker IDs whose trace you rejected on review')
ap.add_argument('--use', default='', help='Take these bunkers from this image only, ID=NAME,ID=NAME')
ap.add_argument('--add', default='', help='IDs of found sand to add as bunkers')
ap.add_argument('--min-overlap', type=float, default=.83)
ap.add_argument('--max-offset-m', type=float, default=2, help='How far the map may sit from the sand')
ap.add_argument('--margin-m', type=float, default=10)
a = ap.parse_args()
work = Work(a.work)
course = work.course
E0, N0 = course['frame']['originEasting'], course['frame']['originNorthing']
bunkers = course['features']['bunkers'] = [b for b in course['features']['bunkers'] if not b['id'].startswith(('found-', 'new-'))]    # apply-changes.py puts its own back
keep = set(filter(None, a.keep_mapped.split(',')))
only = dict(p.split('=') for p in a.use.split(',') if p)
strange = [i for i in (*keep, *only) if i not in {b['id'] for b in bunkers}] + [n for n in only.values() if n not in a.images.split(',')]
if strange:
    raise SystemExit(f'No such bunker, or not one of --images: {strange}')
given = {k: float(v) for k, v in (p.split('=') for p in a.sand.split(',') if p)}
for b in bunkers:
    b.setdefault('mapped', {k: b[k] for k in ('outline', 'inner') if k in b})


def mapped_shape(b):
    return Polygon(b['mapped']['outline'], b['mapped'].get('inner', [])).buffer(0)


def crop(src, shape, margin):
    x0, z0, x1, z1 = shape.bounds
    r0, c0 = src.index(E0 + x0 - margin, N0 - z0 + margin)
    r1, c1 = src.index(E0 + x1 + margin, N0 - z1 - margin)
    if r0 < 0 or c0 < 0 or r1 >= src.height or c1 >= src.width:
        return None
    data = np.moveaxis(src.read(window=Window(c0, r0, c1 - c0 + 1, r1 - r0 + 1)), 0, -1)
    return None if (data.max(-1) == 0).mean() > .002 else (data, r0, c0)


def covering(shape, margin, names):
    """The first of these images that shows this place, opened, and its crop."""
    for n in names:
        src = rasterio.open(work.image(n)[0])
        got = crop(src, shape, margin)
        if got is not None:
            return n, src, got
        src.close()
    return None, None, None


def pixels(src, ring, r0, c0):
    cols, rows = ~src.transform * (E0 + np.array([p[0] for p in ring]), N0 - np.array([p[1] for p in ring]))
    return np.round(np.column_stack([cols - c0 - .5, rows - r0 - .5]) * 8).astype(np.int32)      # 1/8 pixel


def filled(src, shape, r0, c0, size):
    m = np.zeros(size, np.uint8)
    cv2.fillPoly(m, [pixels(src, shape.exterior.coords, r0, c0)] + [pixels(src, r.coords, r0, c0) for r in shape.interiors], 1, shift=3)
    return m.astype(bool)


def bright(data):
    return .299 * data[..., 0] + .587 * data[..., 1] + .114 * data[..., 2]


def green_ness(data):
    d = data.astype(np.float32)
    if data.shape[2] >= 4:
        return (d[..., 3] - d[..., 0]) / (d[..., 3] + d[..., 0] + 1), .12       # NDVI
    return (2 * d[..., 1] - d[..., 0] - d[..., 2]) / (d[..., :3].sum(-1) + 1), .04   # RGB only: excess green


def threshold(src):
    """Half way between the sand inside the mapped bunkers and the turf round them."""
    sand, turf = [], []
    for b in bunkers:
        shape = mapped_shape(b)
        got = crop(src, shape, 4)
        if got is None:
            continue
        data, r0, c0 = got
        value, core = bright(data), shape.buffer(-1)
        if core.is_empty:
            continue
        inside = filled(src, largest(core), r0, c0, value.shape)
        ring = ~filled(src, shape.buffer(1.5), r0, c0, value.shape)
        if inside.any():
            sand.append(np.median(value[inside]))
            turf.append(np.median(value[ring]))
    if not sand:
        return None, None
    return round(float(np.median(sand) + np.median(turf)) / 2, 1), round(float(np.median(sand) - np.median(turf)), 1)


def trace_of(shape, value, green, limit, inside, allowed, src, r0, c0, level, shaded):
    """The sand's outline in site metres, and how much of it was joined across shade; None if there is none.
    Shaded sand is dark but not green. It is only believed inside the mapped outline."""
    gsd = abs(src.transform.a)
    mask = ((value >= level) & (green <= limit) & allowed).astype(np.uint8)
    share = 0
    if shaded:
        dark = (value < level) & (green <= limit) & inside & allowed
        dark = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        if not dark.any():
            return None
        mask = cv2.morphologyEx(mask | dark, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) & allowed.astype(np.uint8)       # the half-dark rim between the two
    count, labels, parts, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count < 2:
        return None
    k = 1 + int(np.argmax([np.count_nonzero(inside & (labels == j)) for j in range(1, count)]))
    if shaded:
        share = float((dark.astype(bool) & (labels == k)).sum() / (labels == k).sum())
    found, tree = cv2.findContours((labels == k).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)

    def world(contour):
        cols, rows = contour[:, 0, 0] + c0 + .5, contour[:, 0, 1] + r0 + .5
        e, n = src.transform * (cols, rows)
        return np.column_stack([e - E0, N0 - n])
    outer = max((c for c, h in zip(found, tree[0]) if h[3] < 0), key=cv2.contourArea)
    if len(outer) < 4:
        return None
    islands = [world(c) for c, h in zip(found, tree[0]) if h[3] >= 0 and cv2.contourArea(c) * gsd * gsd >= 3]
    # Contours run through pixel centres: grow by half a pixel, then take off the pixel steps.
    trace = largest(Polygon(world(outer), islands).buffer(0)).buffer(gsd / 2, join_style=1)
    r = max(.25, gsd / 2)
    trace = largest(trace.buffer(r).buffer(-2 * r).buffer(r))
    trace = largest(trace.simplify(gsd / 2, preserve_topology=True))
    return None if trace.is_empty else (trace, share)


results, stats, sandy = {}, {}, defaultdict(list)
for name in a.images.split(','):
    path, info = work.image(name)
    with rasterio.open(path) as src:
        gsd = abs(src.transform.a)
        level, contrast = threshold(src)
        level = given.get(name, level)
        stats[name] = {'date': info['date'], 'gsdM': round(gsd, 2), 'sandAbove': level, 'sandMinusTurf': contrast}
        if level is None or contrast is not None and contrast < 25 and name not in given:
            print(f'{name}: sand is only {contrast} brighter than turf here (covered, wet or not in view); skipped')
            stats[name]['skipped'] = True
            continue
        for b in bunkers:
            shape = mapped_shape(b)
            got = crop(src, shape, a.margin_m)
            if got is None:
                continue
            data, r0, c0 = got
            value = bright(data)
            green, limit = green_ness(data)
            reach = max(1, round(3 / gsd))
            inside = filled(src, shape, r0, c0, value.shape)
            if not inside.any():
                continue
            sandy[b['id']].append((info['date'], name, float((value[inside] >= level).mean())))
            if b['id'] in results and results[b['id']]['accepted'] and 'shadeShare' not in results[b['id']] or b['id'] in keep or only.get(b['id'], name) != name:
                continue
            allowed = cv2.dilate(inside.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1,) * 2)).astype(bool)
            for other in bunkers:                          # sand that belongs to a neighbour
                if other is not b and mapped_shape(other).distance(shape) < 6:
                    allowed &= ~filled(src, mapped_shape(other), r0, c0, value.shape)
            for shaded in (False, True):                  # open sand in any image comes before sand joined across shade
                got = trace_of(shape, value, green, limit, inside, allowed, src, r0, c0, level, shaded)
                if got is None:
                    continue
                trace, share = got
                solid, ref = Polygon(trace.exterior), Polygon(shape.exterior)
                agree = lambda s: s.intersection(ref).area / s.union(ref).area
                ratio = solid.area / ref.area
                dx, dz = ref.centroid.x - solid.centroid.x, ref.centroid.y - solid.centroid.y
                offset = math.hypot(dx, dz)
                overlap = max(agree(solid), agree(translate(solid, dx, dz)) if offset <= a.max_offset_m else 0)
                ok = overlap >= a.min_overlap and .88 <= ratio <= 1.2 and share <= .35
                had = results.get(b['id'])
                if had is None or not had['accepted'] and (ok or overlap > had['overlap'] and not shaded) or ok and not shaded:
                    results[b['id']] = {'image': name, 'trace': trace, 'overlap': round(overlap, 3), 'areaRatio': round(ratio, 3), 'mapOffsetM': round(offset, 2), 'accepted': ok, 'islands': len(trace.interiors)}
                    if shaded:
                        results[b['id']]['shadeShare'] = round(share, 2)
                if ok:
                    break

# Sand near the holes that no mapped bunker accounts for.
F = course['features']
usable = [n for n in stats if 'skipped' not in stats[n]]
found_sand = []
if usable:
    newest_first, unseen = sorted(usable, key=lambda n: stats[n]['date'], reverse=True), []
    lines = [route_line(h) for h in course['holes']]
    for h, line in zip(course['holes'], lines):
        near = line.buffer(45, cap_style=2).union(polygon_of(next(g for g in F['greens'] if g['id'] == h['green'])).buffer(30)) if h['green'] else line.buffer(45)
        wide = near.buffer(40)                             # a patch may run past the strip; only its nearest part must be in it
        name, src, got = covering(wide, 2, newest_first)
        if got is None:
            unseen.append(h['number'])
            continue
        with src:
            gsd = abs(src.transform.a)
            data, r0, c0 = got
            green, limit = green_ness(data)
            size = green.shape
            skip = np.zeros(size, np.uint8)
            for kind, grow in (('bunkers', 4), ('greens', .5), ('water', 2), ('bridges', 3)):
                for f in F[kind]:
                    if polygon_of(f).distance(wide) < 5:
                        skip |= filled(src, largest(polygon_of(f).buffer(grow)), r0, c0, size).astype(np.uint8)
            for f in course['buildings']:
                if polygon_of(f).distance(wide) < 5:
                    skip |= filled(src, largest(polygon_of(f).buffer(3)), r0, c0, size).astype(np.uint8)
            for kind in ('cartPaths', 'roads'):
                for f in F[kind]:
                    way = LineString(f['line']).buffer(f['widthM'] / 2 + 2)
                    if way.distance(wide) < 5:
                        skip |= filled(src, way, r0, c0, size).astype(np.uint8)
            mask = ((bright(data) >= stats[name]['sandAbove']) & (green <= limit) & filled(src, wide, r0, c0, size) & (skip == 0)).astype(np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))          # paths and wires are thin
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            for c in contours:
                if len(c) < 4 or not 20 <= cv2.contourArea(c) * gsd ** 2 <= 4000:
                    continue
                e, n = src.transform * (c[:, 0, 0] + c0 + .5, c[:, 0, 1] + r0 + .5)
                s = largest(Polygon(np.column_stack([e - E0, N0 - n])).buffer(gsd / 2))
                s = largest(s.buffer(-1).buffer(1)).simplify(gsd / 2)
                if s.area >= 20 and s.intersects(near) and not any(s.intersects(f[1]) for f in found_sand):
                    nearest = min(range(len(lines)), key=lambda k: lines[k].distance(s))
                    found_sand.append((f'found-{s.centroid.x:.0f}-{s.centroid.y:.0f}', s, course['holes'][nearest]['number'], name))
if usable and unseen:
    print(f'no image covers the whole of holes {unseen}: not searched for unmapped sand')
wanted = set(filter(None, a.add.split(',')))
missing = wanted - {f[0] for f in found_sand}
if missing:
    raise SystemExit(f'Not found this time: {sorted(missing)}. Found: {[f[0] for f in found_sand]}')
terrain = Terrain(work)
added = []
for i, s, hole, name in found_sand:
    if i in wanted:
        b = {'id': i, 'hole': hole, 'depthM': None, 'depthStatus': 'unknown: read it from ground photographs', 'trace': None}
        set_outline(b, s)
        b['elevationM'] = round(float(np.median(terrain.inside(s))), 2)
        b['status'] = f"traced from {name} ({stats[name]['date']}, {stats[name]['gsdM']} m); not in the map"
        added.append(b)

tiles, unshown = [], []
for b in bunkers:
    r, shape = results.get(b['id']), mapped_shape(b)
    if r and r['accepted']:
        set_outline(b, r['trace'])
        b['status'] = f"traced from {r['image']} ({stats[r['image']]['date']}, {stats[r['image']]['gsdM']} m)" + ('; joined across shade' if r.get('shadeShare') else '')
    else:
        set_outline(b, shape)
        b['status'] = 'mapped' + (' (trace rejected on review)' if b['id'] in keep else '')
    newest = max(sandy[b['id']], default=None)
    if newest and newest[2] < .1:
        b['noSandIn'] = newest[1]                         # filled in, or only in shade
    else:
        b.pop('noSandIn', None)
    b['trace'] = {k: v for k, v in r.items() if k != 'trace'} if r else None
    name, src, got = covering(shape, 8, [r['image']] if r else a.images.split(','))
    if got is None:
        unshown.append(b['id'])
        continue
    with src:
        data, r0, c0 = got
        k = 300 / max(data.shape[:2])
        im = Image.fromarray(data[..., :3]).resize((round(data.shape[1] * k), round(data.shape[0] * k)), Image.NEAREST)
        d = ImageDraw.Draw(im)
        draw = lambda s, colour: [d.line([tuple((p / 8 + .5) * k) for p in pixels(src, ring.coords, r0, c0)], fill=colour, width=2) for ring in (s.exterior, *s.interiors)]
        draw(shape, (70, 150, 255))
        if r:
            draw(r['trace'], (255, 235, 0) if r['accepted'] else (255, 50, 40))
        tile = Image.new('RGB', (300, 326), (20, 20, 20))
        tile.paste(im, (0, 26))
        ImageDraw.Draw(tile).text((4, 2), f"hole {b.get('hole') or '-'}  {b['id']}\n" + (f"{r['image']} overlap {r['overlap']} area {r['areaRatio']:.0%}" if r else 'no sand found'), fill=(255, 255, 255))
        tiles.append((b.get('hole') or 99, tile))
for i, s, hole, name in found_sand:
    with rasterio.open(work.image(name)[0]) as src:
        got = crop(src, s, 12)
        if got is None:
            continue
        data, r0, c0 = got
        k = 300 / max(data.shape[:2])
        im = Image.fromarray(data[..., :3]).resize((round(data.shape[1] * k), round(data.shape[0] * k)), Image.NEAREST)
        ImageDraw.Draw(im).line([tuple((p / 8 + .5) * k) for p in pixels(src, s.exterior.coords, r0, c0)], fill=(255, 90, 220), width=2)
        tile = Image.new('RGB', (300, 326), (20, 20, 20))
        tile.paste(im, (0, 26))
        ImageDraw.Draw(tile).text((4, 2), f"hole {hole}  {i}\n{'ADDED' if i in wanted else 'not in the map'}, {name}, {s.area:.0f} m2", fill=(255, 150, 230))
        tiles.append((hole, tile))
bunkers += added
tiles.sort(key=lambda t: t[0])
across, per = 6, 24
for page in range(0, len(tiles), per):
    part = tiles[page:page + per]
    sheet = Image.new('RGB', (across * 300, math.ceil(len(part) / across) * 326))
    for j, (_, tile) in enumerate(part):
        sheet.paste(tile, (j % across * 300, j // across * 326))
    sheet.save(work.review / f'bunkers-{page // per + 1}.png')
used = sorted({r['image'] for r in results.values() if r['accepted']})
if used:
    note_source(course, 'sand', what='traced bunker outlines', source=[work.images()[i]['source'] for i in used], date=[work.images()[i]['date'] for i in used], licence=work.images()[used[0]]['licence'])
work.save(course)
print(stats)
print(f"{len(bunkers)} bunkers:", dict(Counter(b['status'].split(' (')[0] for b in bunkers)), f'- review {work.review}/bunkers-*.png')
if unshown:
    print(f'NOT on the review sheets, no image covers them: {", ".join(unshown)}')
undecided = [f[0] for f in found_sand if f[0] not in wanted]
if undecided:
    print(f'{len(undecided)} patches of sand or bright ground near the holes are not in the map; look at the pink ones: {", ".join(undecided)}')
