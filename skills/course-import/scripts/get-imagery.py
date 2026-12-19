"""Step 2b: aerial photographs, one GeoTIFF per date, all on the same window.

  get-imagery.py --work WORK --list
  get-imagery.py --work WORK --check
  get-imagery.py --work WORK --items ID[,ID] --name 2025may [--allow-gaps]
  get-imagery.py --work WORK --file ORTHO.tif --name 2024city --date 2024-03-01 --source URL --licence "..."

--list shows every NAIP flight over the course (United States, public domain, 0.3-1 m).
--items crops one flight; pass every tile of that flight the course touches. Pixels no tile
covers are 0: refused unless --allow-gaps, because a part-covered date is still useful for
the features it does show. --file registers any other orthophoto you may use.
--check reads what each image already in the folder says about itself, corrects its date and pixel
size in imagery.json, and draws any NAME.jpg that is missing. Use it on a folder someone else began.
Writes WORK/imagery/NAME.tif, a NAME.jpg to look at, and WORK/imagery/imagery.json.
"""
import argparse
import re
import shutil

import numpy as np
import rasterio
from PIL import Image
from rasterio.merge import merge
from rasterio.vrt import WarpedVRT
from rasterio.warp import Resampling, transform_bounds

from course_lib import Work, fetch_json, write

STAC = 'https://planetarycomputer.microsoft.com/api/stac/v1'
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--list', action='store_true')
ap.add_argument('--check', action='store_true')
ap.add_argument('--items')
ap.add_argument('--file')
ap.add_argument('--name')
ap.add_argument('--date')
ap.add_argument('--source')
ap.add_argument('--licence')
ap.add_argument('--pad-m', type=float, default=250)
ap.add_argument('--allow-gaps', action='store_true')
a = ap.parse_args()
work = Work(a.work)
site = work.site
if a.list:
    found = fetch_json(STAC + '/search', {'collections': ['naip'], 'bbox': site['bbox'], 'limit': 100})['features']
    if not found:
        raise SystemExit('No NAIP here (it covers the United States only). Find a national or city orthophoto and use --file.')
    w, s, e, n = site['bbox']
    for item in sorted(found, key=lambda i: i['properties']['datetime'], reverse=True):
        b = item['bbox']
        share = max(0, min(e, b[2]) - max(w, b[0])) * max(0, min(n, b[3]) - max(s, b[1])) / ((e - w) * (n - s))
        print(f"{item['properties']['datetime'][:10]}  {item['properties'].get('gsd')} m  covers {share:4.0%}  {item['id']}")
    raise SystemExit


def preview(path):
    with rasterio.open(path) as src:
        k = max(1, max(src.width, src.height) // 1600)
        rgb = src.read([1, 2, 3], out_shape=(3, src.height // k, src.width // k))
    Image.fromarray(np.moveaxis(rgb, 0, 2).astype(np.uint8)).save(path.with_suffix('.jpg'), quality=88)
    return float((rgb.max(0) == 0).mean())


if a.check:
    images = work.images()
    for name, record in images.items():
        path = work.dir / 'imagery' / record['file']
        with rasterio.open(path) as src:
            gsd, tags = abs(src.transform.a), src.tags()
        # A NAIP tile's name ends in the day it was flown, then sometimes the day it was published.
        days = sorted({d for v in tags.values() for d in re.findall(r'_(20\d{6})(?:_20\d{6})?(?:\.|,|$)', v)} | {v[:10].replace(':', '').replace('-', '') for k, v in tags.items() if k in ('TIFFTAG_DATETIME', 'DATE_TAKEN')})
        flown = f'{days[0][:4]}-{days[0][4:6]}-{days[0][6:]}' if days else None
        empty = preview(path)
        told = [f'{gsd:.2f} m', f'{empty:.0%} blank' if empty > .001 else 'covers the window']
        if abs(gsd - record.get('gsdM', 0)) > .02:
            told.append(f"listed as {record.get('gsdM')} m: corrected")
            record['gsdM'] = gsd
        if flown and flown != record['date']:
            told.append(f"LISTED AS {record['date']}: corrected" + (', so its name may mislead' if flown[:4] != record['date'][:4] else ''))
            record |= {'date': flown, 'listedDate': record['date']}
        elif not flown:
            told.append('the file does not say when it was taken: judge the listed date from what it shows')
        record['uncovered'] = round(empty, 4)
        print(f"{name}: {record['date']}, " + ', '.join(told))
    write(work.dir / 'imagery/imagery.json', images)
    raise SystemExit
if not a.name or not (a.items or a.file):
    ap.error('give --list, or --name with --items or --file')
out = work.dir / 'imagery' / f'{a.name}.tif'


def save(data, transform):
    with rasterio.open(out, 'w', driver='GTiff', width=data.shape[2], height=data.shape[1], count=data.shape[0], dtype=data.dtype,
                       crs=site['crs'], transform=transform, compress='deflate', predictor=2, tiled=True) as dst:
        dst.write(data)
        if a.items:
            dst.update_tags(items=a.items)


out.parent.mkdir(exist_ok=True)
if out.exists():
    raise SystemExit(f'{out} exists; use another --name')
if a.file:
    if not (a.date and a.source and a.licence):
        ap.error('--file needs --date, --source and --licence, so the data can be credited')
    with rasterio.open(a.file) as src:
        if src.crs is None:
            raise SystemExit('The image has no CRS, so it cannot be placed')
        if src.count < 3 or src.dtypes[0] != 'uint8':
            raise SystemExit('The image needs 8-bit red, green and blue bands')
        if src.crs.to_epsg() == int(site['crs'].split(':')[1]):
            shutil.copyfile(a.file, out)
        else:
            with WarpedVRT(src, crs=site['crs'], resampling=Resampling.bilinear) as v:
                save(v.read(), v.transform)
    with rasterio.open(out) as src:
        record = {'date': a.date, 'source': a.source, 'licence': a.licence, 'gsdM': abs(src.transform.a), 'bands': src.count}
else:
    ids = a.items.split(',')
    items = [fetch_json(f'{STAC}/collections/naip/items/{i}') for i in ids]
    dates = sorted({i['properties']['datetime'][:10] for i in items})
    if len({d[:7] for d in dates}) > 1:
        raise SystemExit(f'These tiles are from different flights: {dates}')
    token = fetch_json('https://planetarycomputer.microsoft.com/api/sas/v1/token/naip')['token']
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT=60, GDAL_HTTP_MAX_RETRY=3, GDAL_HTTP_RETRY_DELAY=2):
        try:
            tiles = [rasterio.open(i['assets']['image']['href'] + '?' + token) for i in items]
        except rasterio.errors.RasterioError:             # the message would contain the access token
            raise SystemExit('Could not open the NAIP tiles; try again in a minute') from None
        if len({(t.crs.to_string(), t.res) for t in tiles}) > 1:
            raise SystemExit('The tiles differ in CRS or resolution; fetch them as separate images')
        if tiles[0].crs.to_epsg() != int(site['crs'].split(':')[1]):      # everything downstream reads site coordinates
            tiles = [WarpedVRT(t, crs=site['crs'], resampling=Resampling.bilinear) for t in tiles]
        l, b, r, t = transform_bounds('EPSG:4326', site['crs'], *site['bbox'], densify_pts=21)
        data, transform = merge(tiles, bounds=(l - a.pad_m, b - a.pad_m, r + a.pad_m, t + a.pad_m), nodata=0)
    empty = float((data.max(0) == 0).mean())
    if empty > .001 and not a.allow_gaps:
        raise SystemExit(f'{empty:.0%} of the window is not covered. Add the missing tile, or pass --allow-gaps.')
    save(data, transform)
    record = {'date': dates[0], 'source': 'USDA NAIP via Microsoft Planetary Computer: ' + ', '.join(ids), 'licence': 'public domain',
              'gsdM': abs(transform.a), 'bands': data.shape[0], 'uncovered': round(empty, 4)}
preview(out)
images = work.images()
images[a.name] = {'file': out.name, **record}
write(work.dir / 'imagery/imagery.json', images)
print(f"{a.name}: {record['date']}, {record['gsdM']:.2f} m. Look at {out.with_suffix('.jpg')} before trusting it.")
