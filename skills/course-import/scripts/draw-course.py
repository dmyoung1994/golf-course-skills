"""Draw course.json over an aerial, to check it by eye.

  draw-course.py --work WORK [--image NAME[,NAME]] [--hole 12 | --holes] [--trees] [--out FILE.png]

Images are layered in the order given (default: newest first), so a part-covered date is filled
in from the others. Whole course by default. --hole crops to one hole at full image resolution;
--holes draws every hole and puts six on a sheet, review/holes-N.png.
Greens red, tees blue, fairways green, bunkers yellow, water cyan, cart paths white,
beds brown, buildings orange, trees magenta, routes white with hole numbers.
"""
import argparse
import subprocess
import sys

import cv2
import numpy as np
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

from course_lib import LINES, Work

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--image')
ap.add_argument('--hole', type=int)
ap.add_argument('--holes', action='store_true')
ap.add_argument('--trees', action='store_true')
ap.add_argument('--out')
a = ap.parse_args()
work = Work(a.work)
course = work.course
if a.holes:
    tiles = []
    for h in course['holes']:
        out = work.review / f"hole-{h['number']:02d}.png"
        subprocess.run([sys.executable, __file__, '--work', a.work, '--hole', str(h['number']), '--out', str(out), *(['--image', a.image] if a.image else []), *(['--trees'] if a.trees else [])], check=True, stdout=subprocess.DEVNULL)
        view = cv2.imread(str(out))
        if view.shape[0] > view.shape[1]:                 # lie tall ones down, so they fill the sheet
            view = cv2.rotate(view, cv2.ROTATE_90_CLOCKWISE)
        k = min(1000 / view.shape[1], 560 / view.shape[0])
        view = cv2.resize(view, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        tile = np.zeros((600, 1010, 3), np.uint8)
        tile[35:35 + view.shape[0], 5:5 + view.shape[1]] = view
        cv2.putText(tile, f"hole {h['number']}  par {h['par']}  {h['lengthM']:.0f} m", (8, 25), cv2.FONT_HERSHEY_SIMPLEX, .7, (255, 255, 255), 2, cv2.LINE_AA)
        tiles.append(tile)
    while len(tiles) % 2:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)]
    for i in range(0, len(rows), 3):
        cv2.imwrite(str(work.review / f'holes-{i // 3 + 1}.png'), np.vstack(rows[i:i + 3]))
    raise SystemExit(f'{len(course["holes"])} holes on {work.review}/holes-*.png, and each alone as hole-NN.png')
names = a.image.split(',') if a.image else sorted(work.images(), key=lambda k: work.images()[k]['date'], reverse=True)
path, _ = work.image(names[0] if names else None)
F, b = course['features'], course['bounds']
E0, N0 = course['frame']['originEasting'], course['frame']['originNorthing']
x0, x1, z0, z1 = b['minX'], b['maxX'], b['minZ'], b['maxZ']
if a.hole:
    h = next((h for h in course['holes'] if h['number'] == a.hole), None)
    if h is None:
        raise SystemExit(f'No hole {a.hole}')
    pts = [p[:2] for p in h['route']] + [q for k in ('tees', 'greens', 'bunkers') for f in F[k] if f.get('hole') == a.hole for q in f['outline']]
    xs, zs = zip(*pts)
    x0, x1, z0, z1 = min(xs) - 30, max(xs) + 30, min(zs) - 30, max(zs) + 30
with rasterio.open(path) as src:
    r0, c0 = src.index(E0 + x0, N0 - z0)
    r1, c1 = src.index(E0 + x1, N0 - z1)
    win = Window(c0, r0, c1 - c0, r1 - r0)
    scale = min(1, 3200 / max(win.width, win.height)) if not a.hole else max(1, min(3, 1600 / max(win.width, win.height)))
    size = (int(win.height * scale), int(win.width * scale))
    view = np.ascontiguousarray(np.moveaxis(src.read([1, 2, 3], window=win, out_shape=(3, *size), boundless=scale >= 1), 0, 2)[..., ::-1])
    T = src.window_transform(win) * rasterio.Affine.scale(win.width / size[1], win.height / size[0])
for name in names[1:]:
    blank = view.max(-1) == 0
    if not blank.any():
        break
    with rasterio.open(work.image(name)[0]) as src, WarpedVRT(src, transform=T, width=view.shape[1], height=view.shape[0]) as v:
        view[blank] = np.moveaxis(v.read([1, 2, 3]), 0, 2)[..., ::-1][blank]


def px(points):
    q = np.array([p[:2] for p in points], float)
    c, r = ~T * (E0 + q[:, 0], N0 - q[:, 1])
    return np.round(np.column_stack([c, r])).astype(np.int32)


COLOUR = {'fairways': (60, 255, 60), 'rough': (30, 140, 90), 'water': (255, 255, 0), 'forestFloor': (40, 90, 170), 'woods': (40, 110, 40), 'drivingRange': (150, 255, 150),
          'sand': (120, 200, 230), 'flowerBeds': (200, 100, 255), 'tees': (255, 110, 40), 'greens': (50, 40, 255), 'bunkers': (0, 225, 255), 'bridges': (0, 120, 255),
          'cartPaths': (255, 255, 255), 'streams': (255, 200, 0), 'roads': (150, 150, 150)}
thick = 2 if a.hole else 1
if a.trees:
    for t in course['trees']:
        q = px([(t['x'], t['z'])])[0]
        cv2.circle(view, tuple(int(v) for v in q), max(2, int(t['crownRadiusM'] / T.a)), (255, 70, 255), 1, cv2.LINE_AA)
for kind, colour in COLOUR.items():
    for f in F[kind]:
        for ring in [f['line']] if kind in LINES else [f['outline'], *f.get('inner', [])]:
            cv2.polylines(view, [px(ring)], kind not in LINES, colour, thick, cv2.LINE_AA)
for f in course['buildings']:
    cv2.polylines(view, [px(f['outline'])], True, (0, 165, 255), thick, cv2.LINE_AA)
for h in course['holes']:
    q = px(h['route'])
    cv2.polylines(view, [q], False, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(view, str(h['number']), tuple(int(v) for v in q[0] + 6), cv2.FONT_HERSHEY_SIMPLEX, .8, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(view, str(h['number']), tuple(int(v) for v in q[0] + 6), cv2.FONT_HERSHEY_SIMPLEX, .8, (255, 255, 255), 2, cv2.LINE_AA)
out = a.out or str(work.review / (f'hole-{a.hole:02d}.png' if a.hole else 'course.png'))
cv2.imwrite(out, view)
print(out, 'over', ', then '.join(names), f'{T.a:.2f} m per pixel')
