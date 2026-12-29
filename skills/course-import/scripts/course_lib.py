"""Shared file layout and geometry for the course-import scripts.

Everything is in the site frame: metres from the origin in site.json, x east, z south.
    easting = originEasting + x        northing = originNorthing - z
Outlines are open rings of [x, z]; a feature's holes (islands) are in "inner".
"""
import hashlib
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, Polygon
from shapely.validation import make_valid

AGENT = {'User-Agent': 'golf-course-skills/1.0'}
FORMAT = 'golf-course-data/1'
AREAS = ('tees', 'greens', 'fairways', 'rough', 'bunkers', 'water', 'forestFloor', 'woods', 'flowerBeds', 'sand', 'drivingRange', 'bridges')
DRESSING = ('cliffs', 'scrub', 'rocks')    # designed courses only, and only when there are any
LINES = ('streams', 'cartPaths', 'roads')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, data, indent=1):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=indent, ensure_ascii=False)
    text = re.sub(r'\[\n\s*(-?[\d.eE+-]+(?:,\n\s*-?[\d.eE+-]+)*)\n\s*\]', lambda m: '[' + re.sub(r'\s+', ' ', m[1]) + ']', text)    # a point on one line: these files get read
    path.write_text(text + '\n', encoding='utf-8')


def fetch(url, data=None, timeout=90, tries=3):
    """Bytes from a public service, with a polite retry on rate limits and timeouts."""
    for attempt in range(tries):
        try:
            body = data if data is None or isinstance(data, bytes) else json.dumps(data).encode()
            headers = AGENT | ({'Content-Type': 'application/json'} if data is not None and not isinstance(data, bytes) else {})
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=timeout) as r:
                return r.read()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as error:
            code = getattr(error, 'code', None)
            if attempt == tries - 1 or (code and code not in (429, 500, 502, 503, 504)):
                raise SystemExit(f'{urllib.parse.urlsplit(url).netloc}: {error}')
            time.sleep(5 * (attempt + 1))


def fetch_json(url, data=None, **options):
    return json.loads(fetch(url, data, **options))


class Work:
    """The work folder. Every script reads and writes these paths, so commands stay short."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.site_file = self.dir / 'site.json'
        self.boundary_file = self.dir / 'boundary.geojson'
        self.map_file = self.dir / 'map.osm.xml'
        self.terrain_file = self.dir / 'terrain/manifest.json'
        self.course_file = self.dir / 'course.json'
        self.review = self.dir / 'review'
        self.review.mkdir(parents=True, exist_ok=True)

    @property
    def site(self):
        if not self.site_file.exists():
            raise SystemExit('No site.json: run find-course.py pin first')
        return read(self.site_file)

    @property
    def course(self):
        if not self.course_file.exists():
            raise SystemExit('No course.json: run build-course.py first')
        return read(self.course_file)

    def save(self, course):
        write(self.course_file, course)

    def images(self):
        index = self.dir / 'imagery/imagery.json'
        return read(index) if index.exists() else {}

    def image(self, name=None):
        images = self.images()
        if not images:
            raise SystemExit('No aerial yet: run get-imagery.py')
        name = name or max(images, key=lambda k: images[k]['date'])
        if name not in images:
            raise SystemExit(f'No aerial named {name}; have {", ".join(images)}')
        return self.dir / 'imagery' / images[name]['file'], images[name]

    def boundary(self):
        """The property outline in the site frame."""
        site, shape = self.site, read(self.boundary_file)['geometry']
        to = Transformer.from_crs('EPSG:4326', site['crs'], always_xy=True)
        rings = [shape['coordinates'][0]] if shape['type'] == 'Polygon' else [p[0] for p in shape['coordinates']]
        parts = []
        for ring in rings:
            e, n = to.transform([p[0] for p in ring], [p[1] for p in ring])
            parts.append(Polygon([(a - site['originEasting'], site['originNorthing'] - b) for a, b in zip(e, n)]).buffer(0))
        whole = parts[0]
        for part in parts[1:]:
            whole = whole.union(part)
        return whole


class Terrain:
    """Bare-earth heights in metres above the vertical datum."""

    def __init__(self, work):
        self.manifest = read(work.terrain_file)
        g = self.grid = self.manifest['grid']
        self.heights = np.fromfile(work.terrain_file.parent / 'heights.f32', '<f4').reshape(g['height'], g['width']) + g['heightOriginM']
        self.x0, self.z0, self.step = g['bounds']['minX'], g['bounds']['minZ'], g['spacing']

    def at(self, x, z):
        """Bilinear height; works on scalars and arrays, clamped at the edge."""
        h, w = self.heights.shape
        c = np.clip((np.asarray(x, float) - self.x0) / self.step, 0, w - 1.001)
        r = np.clip((np.asarray(z, float) - self.z0) / self.step, 0, h - 1.001)
        i, j = c.astype(int), r.astype(int)
        u, v = c - i, r - j
        H = self.heights
        return (H[j, i] * (1 - u) + H[j, i + 1] * u) * (1 - v) + (H[j + 1, i] * (1 - u) + H[j + 1, i + 1] * u) * v

    def inside(self, polygon):
        """Heights of the cells under a polygon (at least the centre's)."""
        from shapely import contains_xy
        x0, z0, x1, z1 = polygon.bounds
        step = max(self.step, math.sqrt(polygon.area) / 60) if polygon.area > 0 else self.step
        gx, gz = np.meshgrid(np.arange(x0, x1 + step, step), np.arange(z0, z1 + step, step))
        keep = contains_xy(polygon, gx, gz)
        if not keep.any():
            return np.array([float(self.at(polygon.centroid.x, polygon.centroid.y))])
        return self.at(gx[keep], gz[keep])


def ring_of(points, digits=3):
    """Open ring of rounded [x, z], with repeats dropped."""
    out = []
    for x, z in points:
        p = [round(float(x), digits), round(float(z), digits)]
        if not out or p != out[-1]:
            out.append(p)
    return out[:-1] if len(out) > 1 and out[0] == out[-1] else out


def polygon_of(feature):
    return Polygon(feature['outline'], [r for r in feature.get('inner', []) if len(r) >= 3]).buffer(0)


def largest(shape):
    shape = make_valid(shape)
    if shape.geom_type == 'Polygon':
        return shape
    parts = [g for g in getattr(shape, 'geoms', []) if g.geom_type == 'Polygon']
    return max(parts, key=lambda g: g.area) if parts else Polygon()


def set_outline(feature, shape, digits=3):
    feature['outline'] = ring_of(shape.exterior.coords, digits)
    if shape.interiors:
        feature['inner'] = [ring_of(r.coords, digits) for r in shape.interiors]
    else:
        feature.pop('inner', None)
    feature['areaM2'] = round(shape.area, 1)


def route_line(hole):
    return LineString([p[:2] for p in hole['route']])


def geometry_of(feature):
    """What says where a feature lies: equal before and after means nobody has redrawn it."""
    return [feature.get(k) for k in ('outline', 'inner', 'line')]


def tree_mark(trees):
    return hashlib.sha256(json.dumps([[t['x'], t['z'], t['heightM']] for t in trees]).encode()).hexdigest()


def note_source(course, key, **record):
    """One entry per thing the course data came from; export writes them all out."""
    course.setdefault('sources', {})[key] = {k: v for k, v in record.items() if v is not None}
