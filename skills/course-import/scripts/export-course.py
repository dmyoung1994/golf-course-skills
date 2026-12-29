"""Step 12: write the finished package any engine can load.

  export-course.py --work WORK --out DIR [--notes NOTES.md] [--surface-m 0.5] [--raw 2049]

  course.json          everything in one file: holes, features, trees, buildings, sources
  layers/*.geojson     the same features in longitude/latitude, for GIS and web maps (an invented
                       course with no place on Earth: metres, x east and y north)
  elevation.tif        bare-earth heights, float metres, georeferenced
  heightmap.png        the same heights as 16 bits over the course, with its scale in course.json
  surfaces.png         one byte per cell saying which surface is on top; legend in course.json
  preview.jpg          the surfaces over the shaded ground, to see at a glance what you have
  models/*.glb         buildings modelled one by one (clubhouse-builder skill)
  surroundings/        distant land, if fetched
  SOURCES.md           every source, its date, licence and credit
Field by field: references/course-format.md.
"""
import argparse
import json
import shutil
from pathlib import Path

import cv2
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import Polygon

from course_lib import AREAS, DRESSING, LINES, Terrain, Work, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--out', required=True)
ap.add_argument('--notes')
ap.add_argument('--raw', type=int, metavar='SAMPLES', help="Also write terrain.raw, a square height grid for game terrains such as Unity's (513, 1025, 2049 or 4097), and print its import settings")
ap.add_argument('--surface-m', type=float, default=.5)
a = ap.parse_args()
work = Work(a.work)
c, terrain = work.course, Terrain(work)
out = Path(a.out)
(out / 'layers').mkdir(parents=True, exist_ok=True)
F, frame, b = c['features'], c['frame'], c['bounds']
E0, N0 = frame['originEasting'], frame['originNorthing']
back = Transformer.from_crs(frame['crs'], 'EPSG:4326', always_xy=True) if frame['crs'] else None    # a designed course may be nowhere on Earth
AREAS = [*AREAS, *(k for k in DRESSING if F.get(k))]


def lonlat(points):
    q = np.array([p[:2] for p in points], float)
    if back is None:                                      # plain metres: x east, y north
        return [[round(float(x), 3), round(float(-z), 3)] for x, z in q]
    lon, lat = back.transform(E0 + q[:, 0], N0 - q[:, 1])
    return [[round(float(x), 8), round(float(y), 8)] for x, y in zip(lon, lat)]


def ring(points, ccw=True):
    r = points if Polygon(points).exterior.is_ccw != ccw else points[::-1]      # z runs south, so the sense flips on the map
    r = lonlat(r)
    return r + [r[0]]


def layer(name, features):
    if features:
        (out / f'layers/{name}.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'name': name, 'features': features}))
        counts[name] = len(features)


counts = {}
plain = lambda f, *skip: {k: v for k, v in f.items() if k not in ('outline', 'inner', 'line', 'mapped', 'trace', *skip)}
feat = lambda kind, xy, props: {'type': 'Feature', 'geometry': {'type': kind, 'coordinates': xy}, 'properties': props}
layer('holes', [feat('LineString', lonlat(h['route']), plain(h, 'route')) for h in c['holes']])
for k in AREAS:
    layer(k, [feat('Polygon', [ring(f['outline'])] + [ring(r, False) for r in f.get('inner', [])], plain(f)) for f in F[k]])
for k in LINES:
    layer(k, [feat('LineString', lonlat(f['line']), plain(f)) for f in F[k]])
layer('pins', [feat('Point', lonlat([f['pin']])[0], {'hole': f.get('hole'), 'green': f['id']}) for f in F['greens']])
layer('trees', [feat('Point', lonlat([(t['x'], t['z'])])[0], plain(t, 'x', 'z')) for t in c['trees']])
layer('buildings', [feat('Polygon', [ring(f['outline'])], plain(f)) for f in c['buildings']])

H, g, s = terrain.heights, terrain.grid, terrain.step
left, bottom, right, top = g['pixelEdgeBounds']
with rasterio.open(out / 'elevation.tif', 'w', driver='GTiff', width=H.shape[1], height=H.shape[0], count=1, dtype='float32', crs=frame['crs'],
                   transform=from_origin(left, top, s, s), compress='deflate', predictor=3, tiled=True) as dst:
    dst.write(H.astype('float32'), 1)
    dst.update_tags(VERTICAL_CRS=frame['verticalCrs'], UNITS='metres', SOURCE=terrain.manifest['source']['label'])

# Rasters on the course bounds, row 0 in the north, values at cell centres.
wide, deep = b['maxX'] - b['minX'], b['maxZ'] - b['minZ']
nx, nz = int(round(wide / s)), int(round(deep / s))
gx, gz = np.meshgrid(b['minX'] + (np.arange(nx) + .5) * s, b['minZ'] + (np.arange(nz) + .5) * s)
heights = terrain.at(gx, gz)
low, high = float(heights.min()), float(heights.max())
cv2.imwrite(str(out / 'heightmap.png'), np.round((heights - low) / max(high - low, 1e-6) * 65535).astype(np.uint16))
if a.raw:                                                 # a square grid whose outer samples lie on the bounds, as game terrains want
    n = a.raw
    gx, gz = np.meshgrid(np.linspace(b['minX'], b['maxX'], n), np.linspace(b['maxZ'], b['minZ'], n))
    square = np.asarray(terrain.at(gx, gz), float)
    floor, ceiling = float(square.min()), float(square.max())
    np.round((square - floor) / max(ceiling - floor, 1e-6) * 65535).astype('<u2').tofile(out / 'terrain.raw')
    raw = {'file': 'terrain.raw', 'samples': n, 'format': '16-bit unsigned, little-endian, first row in the south (maxZ), first column in the west',
           'sizeM': [wide, round(ceiling - floor, 3), deep], 'lowestM': round(floor, 3),
           'unity': f"Import Raw: {n}, Bit 16, Windows byte order, no vertical flip; size {wide} x {ceiling - floor:.3f} x {deep}; position ({b['minX']}, {floor:.3f}, {-b['maxZ']}); a point x, z in this data is (x, height, -z) there"}
LEGEND = {0: 'other ground', 1: 'woods', 2: 'forestFloor', 3: 'rough', 4: 'drivingRange', 5: 'fairways', 6: 'flowerBeds', 7: 'sand', 8: 'water', 9: 'roads', 10: 'cartPaths', 11: 'tees', 12: 'greens', 13: 'bunkers', 14: 'bridges', 15: 'buildings'}
LEGEND = {0: LEGEND[0], **{v: k for v, k in ((17, 'cliffs'), (18, 'scrub'), (16, 'rocks')) if F.get(k)}, **LEGEND}
q = a.surface_m
size = (int(round(deep / q)), int(round(wide / q)))
surface = np.zeros(size, np.uint8)
to_px = lambda ring: np.round((np.array([p[:2] for p in ring], float) - [b['minX'], b['minZ']]) / q * 16 - 8).astype(np.int32)
for value, kind in LEGEND.items():                        # later entries lie on top
    for f in c['buildings'] if kind == 'buildings' else F.get(kind, []):
        if kind in LINES:
            cv2.polylines(surface, [to_px(f['line'])], False, value, max(1, round(f['widthM'] / q)), shift=4)
        else:
            cv2.fillPoly(surface, [to_px(r) for r in (f['outline'], *f.get('inner', []))], value, shift=4)
for f in F['streams']:
    cv2.polylines(surface, [to_px(f['line'])], False, 8, max(1, round(f['widthM'] / q)), shift=4)
cv2.imwrite(str(out / 'surfaces.png'), surface)
PAINT = ((140, 165, 120), (70, 100, 62), (150, 112, 82), (120, 150, 90), (150, 185, 120), (135, 180, 95), (210, 120, 170), (225, 210, 170), (70, 125, 160), (120, 120, 122),
         (205, 200, 190), (165, 205, 120), (185, 225, 140), (240, 232, 212), (150, 120, 90), (175, 85, 70), (128, 118, 108), (112, 98, 86), (98, 110, 70))
relief = cv2.GaussianBlur(cv2.resize(heights, size[::-1], interpolation=cv2.INTER_CUBIC), (0, 0), 1 / q)
down, across = np.gradient(relief, q)
view = np.array(PAINT, np.uint8)[surface][..., ::-1] * np.clip(.95 + 1.15 * (across + down), .55, 1.35)[..., None]
k = min(1, 1600 / max(size))
cv2.imwrite(str(out / 'preview.jpg'), cv2.resize(view.clip(0, 255).astype(np.uint8), None, fx=k, fy=k, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 88])

for folder in ('models', 'surroundings'):
    if (work.dir / folder).exists():
        (out / folder).mkdir(exist_ok=True)
        for f in sorted((work.dir / folder).iterdir()):
            if f.suffix in ('.glb', '.tif', '.jpg'):
                shutil.copyfile(f, out / folder / f.name)
models = []
for f in sorted((work.dir / 'models').glob('*.glb')) if (work.dir / 'models').exists() else []:
    data = f.read_bytes()
    extra = json.loads(data[20:20 + int.from_bytes(data[12:16], 'little')])['asset'].get('extras', {})
    models.append({'file': f'models/{f.name}', 'placement': extra.get('placement'), 'replaces': extra.get('replaces', [])})
clean = json.loads(json.dumps(c))
for k in AREAS:
    for f in clean['features'][k]:
        f.pop('mapped', None)
        f.pop('trace', None)
clean['models'] = models
for m in models:                                          # draw the model, not the plain block, where there is one
    ids = {str(r).replace('osm-way/', 'osm-way-') for r in m['replaces']} | {f"osm-way-{(m['placement'] or {}).get('osmWay')}"}
    for f in clean['buildings']:
        if f['id'] in ids:
            f['model'] = m['file']
clean['elevation'] = {'file': 'elevation.tif', 'spacingM': s, 'width': H.shape[1], 'height': H.shape[0], 'exactSourceSamples': not terrain.manifest['source']['resampled'],
                      'heightmap': {'file': 'heightmap.png', 'bits': 16, 'width': nx, 'height': nz, 'widthM': wide, 'depthM': deep, 'minM': round(low, 3), 'maxM': round(high, 3),
                                    'decode': 'metres = minM + value / 65535 * (maxM - minM); row 0 is north (minZ), column 0 is west (minX)'}}
if a.raw:
    clean['elevation']['raw'] = raw
    print('terrain.raw for Unity:', raw['unity'])
clean['surfaces'] = {'file': 'surfaces.png', 'cellM': q, 'width': size[1], 'height': size[0], 'legend': {str(k): v for k, v in LEGEND.items()}}
settled = []
if (work.dir / 'check.json').exists():
    found = json.loads((work.dir / 'check.json').read_text())
    clean['openQuestions'] = [f'ERROR: {e}' for e in found['errors']] + found['openQuestions']
    settled = found.get('settled', [])
    if found['errors']:
        print(f"WARNING: check-course.py reported {len(found['errors'])} errors; they are listed in the package")
else:
    print('WARNING: check-course.py has not been run')
(out / 'course.json').write_text(json.dumps(clean, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
lines = [f"# {c['name']}: where this data comes from", '', '| What | Source | Date | Licence |', '|---|---|---|---|']
text = lambda v: ', '.join(map(str, v)) if isinstance(v, list) else str(v or 'not stated')
for x in c['sources'].values():
    lines.append(f"| {x['what']} | {text(x['source'])} | {text(x.get('date'))} | {text(x.get('licence'))} |")
seen = c['sources'].get('trees', {}).get('checkedAgainst')
if seen:
    lines += ['', f'Trees were checked against aerials of {text(seen)}; those gone by then were dropped.']
facts = [(k, f"{json.dumps(v['value'], ensure_ascii=False)} ({v['confidence']})", v['evidence']) for k, v in c.get('environment', {}).items()]
for item in [*(f for k in (*AREAS, *LINES) for f in F[k]), *c['buildings'], *c['holes']]:
    facts += [(f"{'hole ' + str(item['number']) if 'number' in item else item['id']} {k}", f'{item[k]} ({n["confidence"]})', n['evidence']) for k, n in item.get('details', {}).items()]
if facts:
    lines += ['', '## From photographs and club sources', '', '| What | Value | Evidence |', '|---|---|---|'] + [f'| {x} | {y} | {z} |' for x, y, z in facts]
if c.get('changes'):
    lines += ['', '## Changed since the surveys', '', '| What | Date | Evidence | Confidence |', '|---|---|---|---|']
    lines += [f"| {q['do']} {q.get('id') or q.get('kind') or 'hole ' + str(q.get('hole'))} | {q['date']} | {q['evidence']} | {q['confidence']}{', good to ' + str(q['goodToM']) + ' m' if 'goodToM' in q else ''} |" for q in c['changes']]
guessed = sum(str(t.get('status', '')).startswith('inferred') for t in c['trees'])
if guessed:
    lines += ['', f'{guessed} of {len(c["trees"])} trees fill canopy the lidar measured but could not tell apart. Their height is measured, the single tree is not.']
if any('ODbL' in text(x.get('licence')) or 'OpenStreetMap' in text(x['source']) for x in c['sources'].values()):
    lines += ['', 'Map-derived outlines are (c) OpenStreetMap contributors, under the Open Database Licence (ODbL) 1.0:', 'credit them, and share databases made from this one under the same licence.']
if clean.get('openQuestions'):
    lines += ['', '## Not established', ''] + [f'- {x}' for x in clean['openQuestions']]
if settled:
    lines += ['', '## Looked into', ''] + [f'- {x}' for x in settled]
if a.notes:
    lines += ['', Path(a.notes).read_text(encoding='utf-8').strip()]
(out / 'SOURCES.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
print(out, counts, f'heightmap {nx}x{nz}', f'surfaces {size[1]}x{size[0]}', f'{len(models)} models')
