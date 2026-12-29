"""Step 6: mapped building footprints with heights from the lidar.

  add-buildings.py --work WORK [--image NAME]
                   [--footprints FILE --footprints-source TEXT --footprints-licence TEXT]

Run it before find-trees.py, which uses the footprints to keep roofs out of the trees.
Height is the 90th percentile of building returns over the footprint minus the lowest ground
under it. Where the lidar shows nothing usable (built since the flight, or under trees) the
height is a guess from the footprint's size, and its status says "guessed".

The map often lacks ordinary houses. --footprints adds them from another open set (GeoJSON in
longitude and latitude, whole or one feature to a line) wherever the map has no building. Such sets are drawn
by machine: with lidar, an outline on which nothing stood is left out.
"""
import argparse
import json
import xml.etree.ElementTree as ET
from collections import Counter

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import Affine
from shapely.geometry import Polygon, shape as geometry
from shapely.strtree import STRtree

from course_lib import Terrain, Work, note_source, read, ring_of

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--image', help='Aerial for roof colour. Default: the newest')
ap.add_argument('--min-area-m2', type=float, default=25)
ap.add_argument('--footprints', metavar='FILE', help='More outlines, for houses the map lacks')
ap.add_argument('--footprints-source')
ap.add_argument('--footprints-licence')
a = ap.parse_args()
if a.footprints and not (a.footprints_source and a.footprints_licence):
    ap.error('--footprints needs --footprints-source and --footprints-licence')
work = Work(a.work)
course, terrain, site = work.course, Terrain(work), work.site
H, g, s = terrain.heights, terrain.grid['bounds'], terrain.step
roof, other = np.full(H.shape, -np.inf, np.float32), np.full(H.shape, -np.inf, np.float32)
files = sorted((work.dir / 'lidar').glob('p*/points.npz'))
for f in files:
    p = np.load(f)['points']
    i, j = np.round((p[:, 0] - g['minX']) / s).astype(int), np.round((p[:, 1] - g['minZ']) / s).astype(int)
    ok = (i >= 0) & (i < H.shape[1]) & (j >= 0) & (j < H.shape[0])
    for layer, cls in ((roof, 6), (other, 1)):
        m = ok & (p[:, 3] == cls)
        np.maximum.at(layer, (j[m], i[m]), p[m, 2].astype(np.float32))
root = ET.parse(work.map_file).getroot()
to = Transformer.from_crs('EPSG:4326', site['crs'], always_xy=True)
node = {n.get('id'): (float(n.get('lon')), float(n.get('lat'))) for n in root.findall('node')}
grid = Affine(s, 0, g['minX'] - s / 2, 0, s, g['minZ'] - s / 2)
image = rasterio.open(work.image(a.image)[0]) if work.images() else None
rgb = image.read([1, 2, 3]) if image else None
found = []                                                # (id, tags, outline), the map's first
for way in root.findall('way'):
    t = {x.get('k'): x.get('v') for x in way.findall('tag')}
    refs = [r.get('ref') for r in way.findall('nd')]
    if t.get('building') in (None, 'no') or len(refs) < 4 or refs[0] != refs[-1] or any(r not in node for r in refs):
        continue
    e, n = to.transform([node[r][0] for r in refs], [node[r][1] for r in refs])
    found.append((f"osm-way-{way.get('id')}", t, Polygon([(x - site['originEasting'], site['originNorthing'] - y) for x, y in zip(e, n)]).buffer(0)))
if a.footprints:
    mapped = STRtree([s for _, _, s in found])
    with open(a.footprints, encoding='utf-8') as f:
        whole = f.read(2000).lstrip()
        f.seek(0)
        features = json.load(f)['features'] if '"FeatureCollection"' in whole else (json.loads(line) for line in f if line.strip())
        for feature in features:
            g0 = geometry(feature.get('geometry') or feature)
            for part in getattr(g0, 'geoms', [g0]):
                if part.geom_type != 'Polygon':
                    continue
                lon, lat = part.exterior.coords[0][:2]
                if not (site['bbox'][0] - .02 < lon < site['bbox'][2] + .02 and site['bbox'][1] - .02 < lat < site['bbox'][3] + .02):
                    continue                              # these files hold whole states
                e, n = to.transform(*np.array(part.exterior.coords)[:, :2].T)
                shape = Polygon(np.column_stack([e - site['originEasting'], site['originNorthing'] - n])).buffer(0)
                if not len(mapped.query(shape, predicate='dwithin', distance=.5)):
                    found.append((f'footprint-{shape.centroid.x:.0f}-{shape.centroid.y:.0f}', {'building': 'yes'}, shape))
out, empty = [], 0
for i, t, shape in found:
    if shape.geom_type != 'Polygon' or shape.area < a.min_area_m2:
        continue
    b = shape.bounds
    if b[0] < g['minX'] + 2 or b[1] < g['minZ'] + 2 or b[2] > g['maxX'] - 2 or b[3] > g['maxZ'] - 2:
        continue
    c0, r0 = int((b[0] - g['minX']) / s) - 1, int((b[1] - g['minZ']) / s) - 1
    c1, r1 = int((b[2] - g['minX']) / s) + 3, int((b[3] - g['minZ']) / s) + 3
    mask = rasterize([(shape, 1)], out_shape=(r1 - r0, c1 - c0), transform=grid * Affine.translation(c0, r0), all_touched=True).astype(bool)
    ground = H[r0:r1, c0:c1]
    base, height, status = float(ground[mask].min()), None, None
    for layer, how in ((roof, 'lidar, building returns'), (other, 'lidar, unclassified returns')):
        top = layer[r0:r1, c0:c1][mask]
        seen = np.isfinite(top)
        if seen.sum() >= max(5, .3 * mask.sum()):
            h = float(np.percentile(top[seen], 90)) - base
            if 2 <= h <= 150:
                height, status = h, how
                break
    if height is None and files and i.startswith('footprint-'):
        empty += 1
        continue
    if height is None:
        levels = t.get('building:levels', '')
        height, status = (float(levels) * 3.2 + 1, 'map: storeys') if levels.replace('.', '', 1).isdigit() else (4.5 if shape.area < 120 else 7.0 if shape.area < 450 else 8.5, 'guessed from footprint size')
    record = {'id': i, 'name': t.get('name'), 'use': t['building'] if t['building'] != 'yes' else None, 'outline': ring_of(shape.exterior.coords, 2),
              'baseM': round(base, 2), 'heightM': round(height, 1), 'heightStatus': status, 'onProperty': None}
    if image:
        c = shape.representative_point()
        r, q = image.index(site['originEasting'] + c.x, site['originNorthing'] - c.y)
        if 2 <= r < image.height - 2 and 2 <= q < image.width - 2:
            record['roofRgb'] = [int(v) for v in np.median(rgb[:, r - 2:r + 3, q - 2:q + 3].reshape(3, -1), axis=1)]
    out.append((shape, record))
land = work.boundary()
course['buildings'] = []
for shape, record in out:
    record['onProperty'] = land.contains(shape.representative_point())
    course['buildings'].append({k: v for k, v in record.items() if v is not None})
course['sources'].pop('footprints', None)
if a.footprints:
    note_source(course, 'footprints', what='outlines of buildings the map lacks', source=a.footprints_source, licence=a.footprints_licence)
    print(f"{sum(b['id'].startswith('footprint-') for b in course['buildings'])} buildings added from {a.footprints_source}; {empty} left out, as nothing stood there in the lidar (built since, or never)")
if files:
    tile = read(files[0].parent / 'tile.json')
    note_source(course, 'buildingHeights', what='building heights', source=tile['survey'], url=tile.get('source'), date=tile['collected'], licence='USGS 3DEP, public domain' if 'usgs' in str(tile.get('source')) else None)
work.save(course)
print(len(course['buildings']), 'buildings,', sum(b['onProperty'] for b in course['buildings']), 'on the property:', dict(Counter(b['heightStatus'] for b in course['buildings'])))
for b in course['buildings']:
    if b['onProperty'] and b.get('name'):
        print(f"  {b['id']}  {b['name']}  {b['heightM']} m")
