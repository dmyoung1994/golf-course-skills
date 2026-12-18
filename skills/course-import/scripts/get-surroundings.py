"""Step 10 (optional): the distant land round the course, coarse, for the horizon.

  get-surroundings.py --work WORK [--half-extent-m 6000] [--spacing-m 12.5]

United States only (USGS elevation and aerial services, public domain). Writes
WORK/surroundings/elevation.tif (metres) and aerial.jpg on the same window.
"""
import argparse
from urllib.parse import urlencode

import numpy as np
import rasterio
from PIL import Image

from course_lib import Work, fetch, note_source, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--half-extent-m', type=float, default=6000)
ap.add_argument('--spacing-m', type=float, default=12.5)
a = ap.parse_args()
work = Work(a.work)
site, course = work.site, work.course
cells = round(2 * a.half_extent_m / a.spacing_m)
if cells > 2000:
    raise SystemExit('More than 2000 cells a side: raise --spacing-m')
w, s = round(site['originEasting'] - a.half_extent_m), round(site['originNorthing'] - a.half_extent_m)
window = [w, s, w + cells * a.spacing_m, s + cells * a.spacing_m]
epsg = site['crs'].split(':')[1]
out = work.dir / 'surroundings'
out.mkdir(exist_ok=True)
for service, name, extra in (('https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation', 'elevation.tif', {'format': 'tiff', 'pixelType': 'F32'}),
                             ('https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery', 'aerial.png', {'format': 'png'})):
    query = {'bbox': ','.join(map(str, window)), 'bboxSR': epsg, 'imageSR': epsg, 'size': f'{cells},{cells}', 'f': 'image', **extra}
    (out / name).write_bytes(fetch(f'{service}/ImageServer/exportImage?' + urlencode(query), timeout=180))
with rasterio.open(out / 'elevation.tif') as src:
    z, t = src.read(1), src.transform
if not np.isfinite(z).all() or z.min() < -500:
    raise SystemExit('The elevation service returned gaps here; nothing is filled in')
Image.open(out / 'aerial.png').convert('RGB').save(out / 'aerial.jpg', quality=90)
(out / 'aerial.png').unlink()
course['surroundings'] = {'elevation': 'surroundings/elevation.tif', 'aerial': 'surroundings/aerial.jpg', 'size': list(z.shape[::-1]), 'spacingM': t.a,
                          'minX': round(t.c - site['originEasting'], 2), 'minZ': round(site['originNorthing'] - t.f, 2), 'minM': round(float(z.min()), 1), 'maxM': round(float(z.max()), 1)}
note_source(course, 'surroundings', what='distant land and its colour', source='USGS 3DEP and USGS NAIP image services', date='not stated by the service', licence='public domain')
work.save(course)
print(f"{cells} x {cells} at {t.a:g} m, {z.min():.0f} to {z.max():.0f} m")
