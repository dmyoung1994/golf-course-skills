"""Step 1: turn a course name into one confirmed boundary and a site frame.

  find-course.py search --work WORK --name "Augusta National Golf Club" [--location "Augusta, Georgia"]
  find-course.py pin    --work WORK --candidate ID

search lists every mapped golf property that matches (OpenStreetMap) in WORK/search.json.
pin writes WORK/boundary.geojson and WORK/site.json: the metric CRS and the origin every
later script uses. Check the address before pinning: clubs share names.
"""
import argparse
import time
from urllib.parse import urlencode

from pyproj import Transformer
from shapely.geometry import shape

from course_lib import Work, fetch, fetch_json, read, write

NOMINATIM = 'https://nominatim.openstreetmap.org/'
OVERPASS = 'https://overpass-api.de/api/interpreter'


def candidate(feature):
    g, p = feature.get('geometry') or {}, feature.get('properties', {})
    if g.get('type') not in ('Polygon', 'MultiPolygon'):
        return None
    return {'id': f"{p.get('osm_type')}-{p.get('osm_id')}", 'name': p.get('name') or (p.get('display_name') or '').split(',')[0],
            'address': p.get('display_name', ''), 'type': p.get('type'), 'bbox': list(shape(g).bounds), 'geometry': g}


def search(work, name, location):
    def ask(text):
        query = urlencode({'q': text, 'format': 'geojson', 'polygon_geojson': 1, 'limit': 20})
        return [c for c in map(candidate, fetch_json(NOMINATIM + 'search?' + query)['features']) if c]
    found = ask(', '.join(filter(None, (name, location))))
    if not any(c['type'] == 'golf_course' for c in found):
        time.sleep(1.1)                                   # the public service allows one request a second
        found += ask(f"{name} golf course {location or ''}".strip())
    if found and not any(c['type'] == 'golf_course' for c in found):
        w, s, e, n = found[0]['bbox']                     # a clubhouse or restaurant matched: look around it
        query = f'[out:json][timeout:25];way["leisure"="golf_course"](around:3500,{(s + n) / 2},{(w + e) / 2});out geom;'
        for way in fetch_json(OVERPASS + '?' + urlencode({'data': query}))['elements']:
            ring = [[p['lon'], p['lat']] for p in way.get('geometry', [])]
            if len(ring) >= 4 and ring[0] == ring[-1]:
                label = way.get('tags', {}).get('name', 'Unnamed golf course')
                found.append(candidate({'geometry': {'type': 'Polygon', 'coordinates': [ring]}, 'properties': {
                    'osm_type': 'way', 'osm_id': way['id'], 'name': label, 'display_name': label + ' (near the match)', 'type': 'golf_course'}}))
    unique = list({c['id']: c for c in found}.values())
    unique.sort(key=lambda c: c['type'] != 'golf_course')
    write(work.dir / 'search.json', {'name': name, 'location': location, 'candidates': unique})
    for c in unique:
        print(f"{c['id']:22s} {c['type'] or '':14s} {c['address']}")
    if not any(c['type'] == 'golf_course' for c in unique):
        raise SystemExit('No mapped golf property matched. Courses are mapped under the club, resort or park that holds them: search for that '
                         '("Bethpage State Park Golf Course", not "Bethpage Black") and choose the course in build-course.py. Or try the town or a neighbouring street.')


def pin(work, identifier, crs):
    asked = read(work.dir / 'search.json')
    c = next((c for c in asked['candidates'] if c['id'] == identifier), None)
    if c is None:
        raise SystemExit(f'{identifier} is not in search.json')
    if c['type'] != 'golf_course':
        raise SystemExit(f"{identifier} is mapped as {c['type']}, not a golf course")
    centre = shape(c['geometry']).centroid
    if not crs:
        zone = int((centre.x + 180) // 6) + 1
        us = 24 <= centre.y <= 50 and 10 <= zone <= 19 and -125 < centre.x < -66
        crs = f'EPSG:{26900 + zone}' if us else f'EPSG:{(32600 if centre.y >= 0 else 32700) + zone}'
    e, n = Transformer.from_crs('EPSG:4326', crs, always_xy=True).transform(centre.x, centre.y)
    write(work.boundary_file, {'type': 'Feature', 'properties': {'source': 'OpenStreetMap', 'id': c['id']}, 'geometry': c['geometry']})
    write(work.site_file, {'name': c['name'] or asked['name'], 'address': c['address'], 'osmId': c['id'], 'crs': crs,
                           'originEasting': e, 'originNorthing': n, 'originLonLat': [centre.x, centre.y], 'bbox': c['bbox']})
    print(f"{c['name']}: {crs}, origin {centre.y:.6f}, {centre.x:.6f}")


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('action', choices=('search', 'pin'))
ap.add_argument('--work', required=True)
ap.add_argument('--name')
ap.add_argument('--location')
ap.add_argument('--candidate')
ap.add_argument('--crs', help='Projected CRS in metres. Default: the UTM zone (NAD83 in the lower 48 states, else WGS 84)')
a = ap.parse_args()
w = Work(a.work)
if a.action == 'search':
    if not a.name:
        ap.error('search needs --name')
    search(w, a.name, a.location)
else:
    if not a.candidate:
        ap.error('pin needs --candidate')
    pin(w, a.candidate, a.crs)
