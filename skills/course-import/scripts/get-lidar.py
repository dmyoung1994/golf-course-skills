"""Step 2d: the lidar point cloud over the terrain window, in tiles, resumable.

  get-lidar.py --work WORK --list
  get-lidar.py --work WORK --survey NAME --collected 2018-11-27/2019-04-24 [--ring-m 0]

--list names the USGS surveys whose real footprint covers the course (United States, public
domain). --survey downloads one. Run it again after a network failure: finished tiles are kept.
For a cloud from elsewhere, pass --ept-url https://.../ept.json, or --files "*.laz".
Writes WORK/lidar/pNN/points.npz: x, z, source elevation, class (2 ground, 6 building).
"""
import argparse
import concurrent.futures
import glob
import io
import json
import math

import laspy
import numpy as np
from pyproj import Transformer
from shapely.geometry import shape

from course_lib import Work, fetch, fetch_json, read, write

BUCKET = 'https://s3-us-west-2.amazonaws.com/usgs-lidar-public/'
INDEX = 'https://raw.githubusercontent.com/hobuinc/usgs-lidar/master/boundaries/resources.geojson'
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--list', action='store_true')
ap.add_argument('--survey')
ap.add_argument('--ept-url')
ap.add_argument('--files', help='Local LAS/LAZ files (quoted glob) in a projected CRS')
ap.add_argument('--collected', help='Flight dates from the survey metadata')
ap.add_argument('--ring-m', type=float, default=0, help='Extra ring beyond the terrain window, for distant trees')
ap.add_argument('--tile-m', type=float, default=350)
ap.add_argument('--max-points', type=int, default=8_000_000, help='Per tile')
a = ap.parse_args()
work = Work(a.work)
site = work.site
if a.list:
    w, s, e, n = site['bbox']
    box = shape({'type': 'Polygon', 'coordinates': [[[w, s], [e, s], [e, n], [w, n], [w, s]]]})
    hits = []
    for f in fetch_json(INDEX, timeout=180)['features']:
        outline = shape(f['geometry'])
        if outline.intersects(box):
            hits.append((outline.buffer(0).intersection(box).area / box.area, f['properties']))
    if not hits:
        raise SystemExit('No USGS cloud here. Look for a national lidar portal and use --files or --ept-url.')
    for share, p in sorted(hits, key=lambda h: -h[0]):
        print(f"covers {share:4.0%}  {p['name']}  {p.get('count', 0) / 1e9:.1f} billion points")
    print('Find the flight dates on the survey page before using one: the name carries the project year only.')
    raise SystemExit
if not a.collected or not (a.survey or a.ept_url or a.files):
    ap.error('give --list, or --collected with --survey, --ept-url or --files')
url = a.ept_url or (BUCKET + a.survey + '/ept.json' if a.survey else None)
g = read(work.terrain_file)['grid']
b, E0, N0 = g['bounds'], site['originEasting'], site['originNorthing']
x0, x1, z0, z1 = b['minX'] - a.ring_m, b['maxX'] + a.ring_m, b['minZ'] - a.ring_m, b['maxZ'] + a.ring_m
nx, nz = math.ceil((x1 - x0) / a.tile_m), math.ceil((z1 - z0) / a.tile_m)
areas = [(x0 + i * (x1 - x0) / nx, z0 + j * (z1 - z0) / nz, x0 + (i + 1) * (x1 - x0) / nx, z0 + (j + 1) * (z1 - z0) / nz) for i in range(nx) for j in range(nz)]
label = a.survey or url or a.files


def keep(x, y, z, c, reverse, area):
    e, n = reverse.transform(np.asarray(x), np.asarray(y))
    x, s = e - E0, N0 - n
    inside = (x >= area[0]) & (x < area[2]) & (s >= area[1]) & (s < area[3])
    return np.column_stack([x[inside], s[inside], np.asarray(z)[inside], np.asarray(c)[inside]])


def save(k, area, points):
    folder = work.dir / f'lidar/p{k + 1:02d}'
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(folder / 'points.npz', points=points)
    write(folder / 'tile.json', {'survey': label, 'collected': a.collected, 'area': area, 'points': len(points), 'source': url or a.files})


todo = [(k, area) for k, area in enumerate(areas) if not (work.dir / f'lidar/p{k + 1:02d}/tile.json').exists()]
print(f'{len(areas)} tiles, {len(todo)} to fetch', flush=True)
if a.files and todo:
    clouds = [laspy.read(f) for f in sorted(glob.glob(a.files))]
    if not clouds:
        raise SystemExit(f'No files match {a.files}')
    for k, area in todo:
        parts = []
        for cloud in clouds:
            crs = cloud.header.parse_crs()
            if crs is None:
                raise SystemExit('A cloud has no CRS in its header')
            parts.append(keep(cloud.x, cloud.y, cloud.z, cloud.classification, Transformer.from_crs(crs, site['crs'], always_xy=True), area))
        save(k, area, np.concatenate(parts))
elif todo:
    base, cache = url[:-len('ept.json')], work.dir / 'lidar/cache'

    def get(name):
        path = cache / name
        if not path.exists():
            data = fetch(base + name)
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix('.part')
            part.write_bytes(data)
            part.replace(path)
        return path.read_bytes()

    meta = json.loads(get('ept.json'))
    srs, B = meta['srs'], meta['bounds']
    cloud_crs = srs.get('wkt') or f"{srs['authority']}:{srs['horizontal']}"
    there, back = Transformer.from_crs(site['crs'], cloud_crs, always_xy=True), Transformer.from_crs(cloud_crs, site['crs'], always_xy=True)

    def run(k, area, pool):
        corners = [there.transform(E0 + x, N0 - z) for x in (area[0], area[2]) for z in (area[1], area[3])]
        q = [min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)]

        def touches(key):
            d, x, y, _ = map(int, key.split('-'))
            size = (B[3] - B[0]) / 2 ** d
            return B[0] + x * size <= q[2] and B[0] + (x + 1) * size >= q[0] and B[1] + y * size <= q[3] and B[1] + (y + 1) * size >= q[1]
        pending, seen, nodes = ['0-0-0-0'], set(), {}
        while pending:
            level = [key for key in dict.fromkeys(pending) if key not in seen]
            seen.update(level)
            pending = []
            for page in pool.map(lambda key: json.loads(get(f'ept-hierarchy/{key}.json')), level):
                for key, count in page.items():
                    if touches(key):
                        pending.append(key) if count == -1 else nodes.update({key: count}) if count > 0 else None

        def tile(key):
            las = laspy.read(io.BytesIO(get(f'ept-data/{key}.laz')))
            return keep(las.x, las.y, las.z, las.classification, back, area)
        parts = list(pool.map(tile, sorted(nodes)))
        points = np.concatenate(parts) if parts else np.empty((0, 4))
        if len(points) > a.max_points:
            raise SystemExit(f'Tile {k + 1} holds {len(points)} points: use a smaller --tile-m')
        save(k, area, points)
        return len(points)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for k, area in todo:
            print(f'p{k + 1:02d}: {run(k, area, pool):,} points', flush=True)
total = {}
for f in sorted((work.dir / 'lidar').glob('p*/points.npz')):
    for c, count in zip(*np.unique(np.load(f)['points'][:, 3].astype(int), return_counts=True)):
        total[int(c)] = total.get(int(c), 0) + int(count)
if not total.get(2):
    raise SystemExit('No ground returns inside the course: this survey does not really cover it, or is not classified')
print('points by class:', dict(sorted(total.items())))
