"""Step 3, after the survey: the roof as flat pieces you can copy into a building description.

  read-roof.py SURVEY.json                        every plane found, with its slope, reach and heights
  read-roof.py SURVEY.json --box u0,v0,u1,v1      fit one plane to the cells in a box; repeat --box for more
  read-roof.py SURVEY.json --grid u0,v0,u1,v1     the heights themselves, for a dormer or a porch edge
  read-roof.py SURVEY.json --datum 51.2           heights above this level instead of the ground median

Needs only survey.json. Finds planes by growing them from the flattest spots, so the list is a
first reading: check it against roof.png, and use --box where two roofs were run together.
"faces +v" means the roof falls toward +v. "from" and "to" are the plane's height at the low and
the high end of its slope, at the outer edge of the cells it was fitted to. A ridge is blurred in
the lidar, so for its exact height see the list of ridges, where two planes are carried on to meet. Lidar shows roof edges, not walls:
the wall usually stands 0.3 to 0.6 m inside the edge, or a porch's depth.
"""
import argparse
import json
import math

import numpy as np

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('survey')
ap.add_argument('--box', action='append', metavar='u0,v0,u1,v1')
ap.add_argument('--grid', metavar='u0,v0,u1,v1')
ap.add_argument('--datum', type=float)
ap.add_argument('--least-m2', type=float, default=4)
a = ap.parse_args()
s = json.load(open(a.survey))
cell, datum = s['cellM'], s['groundMedianM'] if a.datum is None else a.datum
H = np.array([[np.nan if h is None else h for h in row] for row in s['heightsM']], float) - datum
U, V = np.meshgrid(s['minU'] + (np.arange(H.shape[1]) + .5) * cell, s['minV'] + (np.arange(H.shape[0]) + .5) * cell)
roof = np.isfinite(H) & (H > 1.5)


def inside(text):
    u0, v0, u1, v1 = map(float, text.split(','))
    return (U >= min(u0, u1)) & (U <= max(u0, u1)) & (V >= min(v0, v1)) & (V <= max(v0, v1)) & np.isfinite(H)


def fit(cells, within=.15):
    """Least squares plane, leaving out the cells that do not belong to it."""
    A, y = np.column_stack([U[cells], V[cells], np.ones(cells.sum())]), H[cells]
    keep = np.ones(len(y), bool)
    for _ in range(8):
        c = np.linalg.lstsq(A[keep], y[keep], rcond=None)[0]
        e = abs(A @ c - y)
        new = e < max(within, 2.5 * np.median(e))
        if new.sum() < 4 or (new == keep).all():
            break
        keep = new
    return c, float(np.sqrt(np.mean((A @ c - y)[keep] ** 2)))


def describe(name, cells, c, miss):
    slope = math.hypot(c[0], c[1])
    angle = math.degrees(math.atan(slope))
    h = c[0] * U[cells] + c[1] * V[cells] + c[2]
    edge = cell / 2 * (abs(c[0]) + abs(c[1]))
    (u0, u1), (v0, v1) = (((q.min() - cell / 2), (q.max() + cell / 2)) for q in (U[cells], V[cells]))
    du, dv = c[0] / max(slope, 1e-9), c[1] / max(slope, 1e-9)
    if angle < 4:
        faces = 'flat'
    else:
        big, small = ((du, 'u'), (dv, 'v')) if abs(du) > abs(dv) else ((dv, 'v'), (du, 'u'))
        faces = 'faces ' + ('-' if big[0] > 0 else '+') + big[1] + (f", turned {math.degrees(math.asin(abs(small[0]))):.0f} deg" if abs(small[0]) > .12 else '')
    print(f'{name:9s} {faces:10s} {angle:4.1f} deg  {cells.sum() * cell ** 2:6.1f} m2  u {u0:6.1f} to {u1:6.1f}  v {v0:6.1f} to {v1:6.1f}  from {h.min() - edge:5.2f} to {h.max() + edge:5.2f} m  fits within {miss:.2f}')


print(f'heights above {datum:.2f} m' + (' (the ground median)' if a.datum is None else ''))
if a.grid:
    m = inside(a.grid)
    rows, columns = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0))
    print('    v \\ u ' + ' '.join(f'{U[0, j]:5.1f}' for j in columns))
    for i in rows:
        print(f'{V[i, 0]:8.1f}  ' + ' '.join(f'{H[i, j]:5.2f}' if m[i, j] else '    .' for j in columns))
elif a.box:
    for k, text in enumerate(a.box):
        m = inside(text) & roof
        if m.sum() < 4:
            print(f'box {k + 1}: fewer than four roof cells')
        else:
            describe(f'box {k + 1}', m, *fit(m))
else:
    # The slope at each cell from its 5 x 5 neighbours, and how far they are from flat.
    n, m = H.shape
    grad, rough = np.full((n, m, 3), np.nan), np.full((n, m), np.inf)
    for i in range(n):
        for j in range(m):
            w = np.s_[max(i - 2, 0):i + 3, max(j - 2, 0):j + 3]
            if roof[i, j] and roof[w].sum() >= 12:
                k = roof[w]
                A = np.column_stack([U[w][k], V[w][k], np.ones(k.sum())])
                c, *_ = np.linalg.lstsq(A, H[w][k], rcond=None)
                grad[i, j], rough[i, j] = c, np.sqrt(np.mean((A @ c - H[w][k]) ** 2))
    owner, planes = np.zeros((n, m), int), []
    for at in np.argsort(rough, axis=None):
        i, j = divmod(int(at), m)
        if rough[i, j] > .25:
            break
        if owner[i, j]:
            continue
        c, cells = grad[i, j], np.zeros((n, m), bool)
        cells[max(i - 1, 0):i + 2, max(j - 1, 0):j + 2] = True
        cells &= roof & (owner <= 0)
        for _ in range(60):                               # take in neighbours that lie on the plane, and fit again
            near = cells.copy()
            for _ in range(2):                            # two steps, over the cells no return fell in
                wide = near.copy()
                wide[1:] |= near[:-1]
                wide[:-1] |= near[1:]
                wide[:, 1:] |= near[:, :-1]
                wide[:, :-1] |= near[:, 1:]
                near = wide
            new = near & roof & (owner <= 0) & (abs(c[0] * U + c[1] * V + c[2] - H) < .2)
            if (new == cells).all():
                break
            cells = new
            if cells.sum() >= 8:
                c, miss = fit(cells)
        if cells.sum() * cell ** 2 >= a.least_m2:
            planes.append((cells, *fit(cells)))
            owner[cells] = len(planes)
        else:
            owner[i, j] = -1
    planes.sort(key=lambda p: -p[0].sum())
    for k, p in enumerate(planes):
        describe(f'plane {k + 1}', *p)
    for i, (one, c, _) in enumerate(planes):              # where a slope meets what lies beyond its top
        for j, (two, d, _) in enumerate(planes):
            axis = int(abs(c[1]) > abs(c[0]))             # it falls along u (0) or v (1)
            steep, other = c[axis], d[axis]
            if i == j or abs(steep) < .07 or abs(c[1 - axis]) > .2 * abs(steep) or steep * other > .5 * steep ** 2 or (steep * other < 0 and abs(other) > .07 and i > j):
                continue
            A, B = (U, V) if axis == 0 else (V, U)
            lo, hi = max(B[one].min(), B[two].min()), min(B[one].max(), B[two].max())
            if hi - lo < 2:
                continue
            mid = (lo + hi) / 2
            where = ((d[1 - axis] - c[1 - axis]) * mid + d[2] - c[2]) / (steep - other)
            top = A[one].max() if steep > 0 else A[one].min()
            near = A[two].min() if steep > 0 else A[two].max()
            if abs(where - top) < 1.2 and abs(where - near) < 1.2:
                print(f"planes {i + 1} and {j + 1} meet at {'uv'[axis]} {where:.2f}, {c[axis] * where + c[1 - axis] * mid + c[2]:.2f} m up, {'vu'[axis]} {lo - cell / 2:.1f} to {hi + cell / 2:.1f}")
    left = roof & (owner <= 0)
    if s.get('ground'):
        print('bare ground, 5 m squares (blank under the building):')
        print('  v\\u ' + ''.join(f'{u:6.0f}' for u in s['ground']['u']))
        for v, row in zip(s['ground']['v'], s['ground']['aboveMedianM']):
            print(f'{v:5.0f} ' + ''.join('     .' if h is None else f"{h + s['groundMedianM'] - datum:6.2f}" for h in row))
    print(f'{left.sum() * cell ** 2:.0f} of {roof.sum() * cell ** 2:.0f} m2 is on no plane: edges, dormers, chimneys, trees')
