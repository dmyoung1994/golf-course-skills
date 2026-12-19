"""Shared parts of the course-design scripts.

The site frame is the one course-import uses: metres, x east, z south, heights up. Things on
a hole are placed in the hole's own terms instead:
    along   metres from the back tee, following the line of play (green centre = hole length)
    side    metres to the right of that line; negative is left
"""
import math
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage
from shapely.geometry import LineString, Polygon

SHARED = Path(__file__).resolve().parents[2] / 'course-import/scripts'
if not (SHARED / 'course_lib.py').exists():
    raise SystemExit(f'The course-import skill must sit beside this one: {SHARED} is missing')
sys.path.insert(0, str(SHARED))
from course_lib import Terrain, Work, largest, read, write  # noqa: E402

FORMAT = 'golf-design/1'


class Design(Work):
    """A course-import work folder that also holds design.json and the untouched land."""

    def __init__(self, folder):
        super().__init__(folder)
        self.design_file = self.dir / 'design.json'
        self.land_file = self.dir / 'land/manifest.json'

    @property
    def design(self):
        if not self.design_file.exists():
            raise SystemExit(f'Write {self.design_file} first (references/design-format.md)')
        d = read(self.design_file)
        if d.get('format') != FORMAT:
            raise SystemExit(f'design.json needs "format": "{FORMAT}"')
        return d

    @property
    def land(self):
        if not self.land_file.exists():
            raise SystemExit('No land yet: run make-land.py')

        class At:
            terrain_file = self.land_file
        return Terrain(At)


def smoothstep(v):
    v = np.clip(v, 0, 1)
    return v * v * (3 - 2 * v)


def noise(rng, shape, cells):
    """Smooth random field, zero mean and unit spread, with features about `cells` apart."""
    pad = int(cells) + 2
    f = ndimage.gaussian_filter(rng.standard_normal((shape[0] + 2 * pad, shape[1] + 2 * pad)), cells / 2.6, mode='wrap')[pad:-pad, pad:-pad]
    return (f - f.mean()) / max(f.std(), 1e-9)


def rounded(points, closed=True, passes=3):
    """Chaikin corner cutting: any control polygon becomes a smooth outline."""
    p = np.asarray(points, float)
    for _ in range(passes):
        q = np.roll(p, -1, 0) if closed else p[1:]
        a = p if closed else p[:-1]
        new = np.empty((2 * len(a), 2))
        new[::2], new[1::2] = .75 * a + .25 * q, .25 * a + .75 * q
        p = new if closed else np.vstack([p[:1], new, p[-1:]])
    return p


class Line:
    """A hole's line of play, with its bends rounded the way a fairway turns."""

    def __init__(self, route, bend_m=45):
        p = np.asarray([q[:2] for q in route], float)
        if len(p) < 2:
            raise SystemExit('A route needs at least a tee and a green')
        path = [p[0]]
        for a, b, c in zip(p, p[1:], p[2:]):
            r = min(bend_m, .45 * np.hypot(*(b - a)), .45 * np.hypot(*(c - b)))
            u, v = b + (a - b) / np.hypot(*(a - b)) * r, b + (c - b) / np.hypot(*(c - b)) * r
            path += [(1 - t) ** 2 * u + 2 * t * (1 - t) * b + t * t * v for t in np.linspace(0, 1, 9)]
        path.append(p[-1])
        self.shape = LineString(path)
        self.length = self.shape.length

    def heading(self, along):
        s = min(max(along, 0), self.length)
        a, b = self.shape.interpolate(max(0, s - 2)), self.shape.interpolate(min(self.length, s + 2))
        d = np.array([b.x - a.x, b.y - a.y])
        return d / np.hypot(*d)

    def at(self, along, side=0):
        p, d = self.shape.interpolate(min(max(along, 0), self.length)), self.heading(along)
        over = along - min(max(along, 0), self.length)
        return np.array([p.x, p.y]) + d * over + np.array([-d[1], d[0]]) * side

    def locate(self, x, z):
        """(along, side) of a point of the site."""
        from shapely.geometry import Point
        along = self.shape.project(Point(x, z))
        p, d = self.shape.interpolate(along), self.heading(along)
        v = np.array([x - p.x, z - p.y])
        return along + (float(v @ d) if along <= 0 or along >= self.length else 0), float(v @ np.array([-d[1], d[0]]))

    def place(self, points, along, side, angle=0):
        """Turn [forward, right] offsets about a spot on the hole into site points. Clockwise angle."""
        c, d = self.at(along, side), self.heading(along)
        t = math.radians(angle)
        d = np.array([d[0] * math.cos(t) - d[1] * math.sin(t), d[0] * math.sin(t) + d[1] * math.cos(t)])
        q = np.asarray(points, float)
        return c + q[:, :1] * d + q[:, 1:] * np.array([-d[1], d[0]])


def on_site(spec, lines, key='outline'):
    """Points given in site metres, or as [along, side] when the thing names a hole."""
    return [lines[spec['hole']].at(*p) for p in spec[key]] if 'hole' in spec else spec[key]


def rock_shape(spec, lines):
    """A rock's outline: given, or an oval "sizeM" across the view and "deepM" along it."""
    if 'outline' in spec:
        return polygon(rounded(on_site(spec, lines), True, 1))
    a = np.linspace(0, 2 * math.pi, 32, endpoint=False)
    oval = np.column_stack([np.cos(a) * spec.get('deepM', spec['sizeM']) / 2, np.sin(a) * spec['sizeM'] / 2])
    if 'hole' in spec:
        return polygon(lines[spec['hole']].place(oval, *spec['at'], 0))
    return polygon(oval[:, ::-1] + np.array(spec['at'], float))


def extent(design):
    """Centre and size of the property: as given, or a margin round the holes."""
    L = design['land']
    if 'widthM' in L:
        return (*L.get('centre', (0, 0)), L['widthM'], L['depthM'])
    p = np.array([q[:2] for h in design.get('holes', []) for q in h.get('route', [])], float)
    if not len(p):
        raise SystemExit('land needs widthM and depthM, or holes with routes to fit round')
    lo, hi = p.min(0) - L.get('marginM', 160), p.max(0) + L.get('marginM', 160)
    return (*((lo + hi) / 2), *(hi - lo))


def polygon(points):
    s = Polygon(points)
    return s if s.is_valid else largest(s.buffer(0))
