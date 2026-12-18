"""Step 6: mapped building footprints with heights from the lidar.

  add-buildings.py --work WORK [--image NAME]

Run it before find-trees.py, which uses the footprints to keep roofs out of the trees.
Height is the 90th percentile of building returns over the footprint minus the lowest ground
under it. Where the lidar shows nothing usable (built since the flight, or under trees) the
height is a guess from the footprint's size, and its status says "guessed".
"""
import argparse
import xml.etree.ElementTree as ET
from collections import Counter

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import Affine
from shapely.geometry import Polygon

from course_lib import Terrain, Work, note_source, read, ring_of

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--image', help='Aerial for roof colour. Default: the newest')
ap.add_argument('--min-area-m2', type=float, default=25)
a = ap.parse_args()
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
out = []
for way in root.findall('way'):
    t = {x.get('k'): x.get('v') for x in way.findall('tag')}
    refs = [r.get('ref') for r in way.findall('nd')]
    if t.get('building') in (None, 'no') or len(refs) < 4 or refs[0] != refs[-1] or any(r not in node for r in refs):
        continue
    e, n = to.transform([node[r][0] for r in refs], [node[r][1] for r in refs])
    shape = Polygon([(x - site['originEasting'], site['originNorthing'] - y) for x, y in zip(e, n)]).buffer(0)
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
    if height is None:
        levels = t.get('building:levels', '')
        height, status = (float(levels) * 3.2 + 1, 'map: storeys') if levels.replace('.', '', 1).isdigit() else (4.5 if shape.area < 120 else 7.0 if shape.area < 450 else 8.5, 'guessed from footprint size')
    record = {'id': f"osm-way-{way.get('id')}", 'name': t.get('name'), 'use': t['building'] if t['building'] != 'yes' else None, 'outline': ring_of(shape.exterior.coords, 2),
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
if files:
    tile = read(files[0].parent / 'tile.json')
    note_source(course, 'buildingHeights', what='building heights', source=tile['survey'], url=tile.get('source'), date=tile['collected'], licence='USGS 3DEP, public domain' if 'usgs' in str(tile.get('source')) else None)
work.save(course)
print(len(course['buildings']), 'buildings,', sum(b['onProperty'] for b in course['buildings']), 'on the property:', dict(Counter(b['heightStatus'] for b in course['buildings'])))
for b in course['buildings']:
    if b['onProperty'] and b.get('name'):
        print(f"  {b['id']}  {b['name']}  {b['heightM']} m")
