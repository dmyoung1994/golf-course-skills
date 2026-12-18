"""Step 2a: download the OpenStreetMap extract around the course to WORK/map.osm.xml.

  get-map.py --work WORK [--pad-m 400]

OpenStreetMap data is under the ODbL: anything built from it must credit
"OpenStreetMap contributors" and share derived databases alike.
"""
import argparse
import datetime
import math
import xml.etree.ElementTree as ET
from collections import Counter

from course_lib import Work, fetch, write

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--pad-m', type=float, default=400)
a = ap.parse_args()
work = Work(a.work)
if work.map_file.exists():
    raise SystemExit(f'{work.map_file} exists. Move it aside to fetch a newer extract.')
w, s, e, n = work.site['bbox']
dy = a.pad_m / 111320
dx = dy / math.cos(math.radians((s + n) / 2))
data = fetch(f'https://overpass-api.de/api/map?bbox={w - dx:.6f},{s - dy:.6f},{e + dx:.6f},{n + dy:.6f}', timeout=180)
root = ET.fromstring(data)
golf = Counter(t.get('v') for el in root for t in el.findall('tag') if t.get('k') == 'golf')
if not golf:
    raise SystemExit('The extract holds no golf features. OpenStreetMap may only have the property outline here.')
work.map_file.write_bytes(data)
write(work.dir / 'map.json', {'retrieved': datetime.date.today().isoformat()})
print(', '.join(f'{k} {v}' for k, v in golf.most_common()))
