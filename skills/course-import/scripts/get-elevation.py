"""Step 2c: bare-earth elevation, cropped to the course without smoothing or filling.

  get-elevation.py --work WORK --list
  get-elevation.py --work WORK --source TILE.tif[,TILE.tif] --vertical EPSG:5703 --label "USGS 3DEP GA 2018" \\
      --collected 2018-11-27/2019-04-24 [--licence "..."] [--pad-m 280]

--list finds USGS 1 m tiles (United States). Elsewhere, pass any bare-earth GeoTIFF (a DTM, not
a surface model: a DSM has the trees in it). Sources already on the site CRS keep their exact
samples; anything else is resampled bilinearly, and the manifest says so.
--collected is the survey's flight date, from its metadata, not the date it was published.
Writes WORK/terrain/manifest.json and heights.f32 (metres above heightOriginM).
"""
import argparse
import math
from urllib.parse import urlencode

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.merge import merge
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds

from course_lib import Work, fetch_json, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--list', action='store_true')
ap.add_argument('--source')
ap.add_argument('--vertical', help='Vertical CRS of the source, e.g. EPSG:5703 (NAVD88)')
ap.add_argument('--label')
ap.add_argument('--collected')
ap.add_argument('--licence', default='USGS 3DEP, public domain')
ap.add_argument('--pad-m', type=float, default=280, help='Ground kept beyond the property outline')
ap.add_argument('--spacing-m', type=float, help='Output spacing. Default: the source spacing')
a = ap.parse_args()
work = Work(a.work)
site = work.site
if a.list:
    query = urlencode({'datasets': 'Digital Elevation Model (DEM) 1 meter', 'bbox': ','.join(map(str, site['bbox'])), 'outputFormat': 'JSON', 'max': 50})
    found = fetch_json('https://tnmaccess.nationalmap.gov/api/v1/products?' + query).get('items', [])
    if not found:
        raise SystemExit('No USGS 1 m elevation here. Look for a national or state lidar terrain model and pass it with --source.')
    for item in sorted(found, key=lambda i: i.get('publicationDate', ''), reverse=True):
        b = item['boundingBox']
        w, s, e, n = site['bbox']
        whole = b['minX'] <= w and b['maxX'] >= e and b['minY'] <= s and b['maxY'] >= n
        print(f"published {item.get('publicationDate')}  {'whole course' if whole else 'part of it '}  {item['title']}\n    {item['downloadURL']}\n    {item.get('metaUrl', '')}")
    raise SystemExit
if not (a.source and a.vertical and a.label and a.collected):
    ap.error('--source needs --vertical, --label and --collected')
if work.terrain_file.exists():
    raise SystemExit(f'{work.terrain_file} exists. Move the terrain folder aside to replace it.')
sources = a.source.split(',')
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT=60, GDAL_HTTP_MAX_RETRY=3, GDAL_HTTP_RETRY_DELAY=2):
    opened = [rasterio.open(s) for s in sources]
    crs = rasterio.crs.CRS.from_string(site['crs'])
    exact = all(s.crs is not None and s.crs.to_epsg() == crs.to_epsg() for s in opened) and not a.spacing_m
    if any(s.crs is None for s in opened):
        raise SystemExit('A source has no CRS')
    if exact:
        spacing, tiles = opened[0].res[0], opened
    else:
        geographic = opened[0].crs.is_geographic
        spacing = a.spacing_m or round(opened[0].res[1] * 111320, 2) if geographic else a.spacing_m or opened[0].res[0] * opened[0].crs.linear_units_factor[1]
        tiles = [WarpedVRT(s, crs=crs, resampling=Resampling.bilinear, nodata=s.nodata if s.nodata is not None else -999999) for s in opened]
    l, b, r, t = transform_bounds('EPSG:4326', crs, *site['bbox'], densify_pts=21)
    tr = opened[0].transform
    ox, oy = (tr.c, tr.f) if exact else (0, 0)            # stay on the source's own cell edges
    snap = lambda v, o, up: o + (math.ceil if up else math.floor)((v - o) / spacing) * spacing
    window = (snap(l - a.pad_m, ox, 0), snap(b - a.pad_m, oy, 0), snap(r + a.pad_m, ox, 1), snap(t + a.pad_m, oy, 1))
    data, transform = merge(tiles, bounds=window, res=spacing, nodata=-999999, dtype='float64')
heights = data[0]
missing = ~np.isfinite(heights) | (heights < -900)
if missing.any():
    raise SystemExit(f'{missing.mean():.1%} of the window has no elevation. Add the neighbouring tile, or reduce --pad-m. Nothing is filled in.')
height, width = heights.shape
origin = math.floor(heights.min())
min_x = transform.c + spacing / 2 - site['originEasting']
min_z = site['originNorthing'] - (transform.f - spacing / 2)
work.terrain_file.parent.mkdir(parents=True, exist_ok=True)
(heights - origin).astype('<f4').tofile(work.terrain_file.parent / 'heights.f32')
write(work.terrain_file, {
    'format': 'heightfield/1',
    'source': {'location': sources, 'label': a.label, 'collected': a.collected, 'license': a.licence, 'horizontalCrs': site['crs'],
               'verticalCrs': a.vertical, 'resampled': not exact},
    'grid': {'width': width, 'height': height, 'spacing': spacing, 'rowOrder': 'north to south, cell centres',
             'bounds': {'minX': min_x, 'maxX': min_x + (width - 1) * spacing, 'minZ': min_z, 'maxZ': min_z + (height - 1) * spacing},
             'originEastingM': site['originEasting'], 'originNorthingM': site['originNorthing'], 'heightOriginM': origin,
             'pixelEdgeBounds': [transform.c, transform.f - height * spacing, transform.c + width * spacing, transform.f],
             'minM': float(heights.min()), 'maxM': float(heights.max())}})
print(f'{width} x {height} at {spacing:g} m, {heights.min():.1f} to {heights.max():.1f} m, {"exact source samples" if exact else "resampled"}')
