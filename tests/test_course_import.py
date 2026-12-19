"""Build an invented course from invented sources and check what comes out.

  python -m unittest discover tests

No network. The invented ground, photograph, lidar and map are made to known numbers, so the
results can be compared with the truth.
"""
import json
import math
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import laspy
import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.transform import from_origin
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'skills/course-import/scripts'
E0, N0, EPSG = 500000.0, 4000000.0, 26917
HALF = 300


def run(script, *args, ok=True):
    done = subprocess.run([sys.executable, SCRIPTS / f'{script}.py', *map(str, args)], capture_output=True, text=True)
    if ok and done.returncode:
        raise AssertionError(f'{script}: {done.stdout}\n{done.stderr}')
    return done


def ground(x, z):
    return 100 + x * .02 + 3 * np.sin(z / 60)


def blob(cx, cz, rx, rz, n=40, wobble=0):
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    k = 1 + wobble * np.sin(3 * t)
    return [(cx + rx * k[i] * math.cos(a), cz + rz * k[i] * math.sin(a)) for i, a in enumerate(t)]


NEW_BUNKER = blob(-25, 60, 6, 5)                          # in the photograph, not in the map
BUNKER = blob(40, -140, 9, 6, wobble=.15)
ISLAND = blob(40, -140, 2, 1.5, 12)
TREES = [(-60 + 14 * (i % 3), -100 + 16 * (i // 3), 12 + i, 3.2 + .1 * i) for i in range(15)]
FELLED = {2, 7}
HOUSE = [(100, 100), (120, 100), (120, 112), (100, 112)]


class Course(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.work = w = Path(cls.temp.name) / 'work'
        (w / 'imagery').mkdir(parents=True)
        back = Transformer.from_crs(EPSG, 4326, always_xy=True)
        lonlat = lambda x, z: back.transform(E0 + x, N0 - z)
        ring = [lonlat(*p) for p in ((-250, -250), (250, -250), (250, 250), (-250, 250), (-250, -250))]
        lon, lat = zip(*ring)
        (w / 'boundary.geojson').write_text(json.dumps({'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [ring]}}))
        (w / 'site.json').write_text(json.dumps({'name': 'Invented Links', 'address': 'Nowhere', 'osmId': 'way-1', 'crs': f'EPSG:{EPSG}', 'originEasting': E0,
                                                 'originNorthing': N0, 'originLonLat': lonlat(0, 0), 'bbox': [min(lon), min(lat), max(lon), max(lat)]}))
        # Map. Hole 2 is drawn green to tee; a second "hole 1" belongs to another course.
        nodes, ways = [], []

        def way(points, closed, **tags):
            first = len(nodes) + 1
            nodes.extend(lonlat(*p) for p in points)
            refs = list(range(first, len(nodes) + 1)) + ([first] if closed else [])
            ways.append((len(ways) + 101, refs, tags))
            return ways[-1][0]
        way([(0, 200), (10, 40), (20, -150)], False, golf='hole', ref='1', par='4', name='Out')
        way([(-120, 150), (-100, -140)], False, golf='hole', ref='2', par='4', name='Home')
        way([(150, 0), (150, -90)], False, golf='hole', ref='Short - 1', par='3', **{'golf:course:name': 'Short'})
        way(blob(20, -150, 10, 12), True, golf='green')
        way(blob(-120, 150, 11, 9), True, golf='green')
        way(blob(150, -90, 7, 7), True, golf='green')
        way([(-4, 196), (4, 196), (4, 206), (-4, 206)], True, golf='tee')
        way([(0, 180), (6, 180), (6, 188), (0, 188)], True, golf='tee')
        way([(-104, -150), (-96, -150), (-96, -138), (-104, -138)], True, golf='tee')
        way([(146, -4), (154, -4), (154, 4), (146, 4)], True, golf='tee')
        way(blob(10, 20, 18, 110, 60, .04), True, golf='fairway')
        cls.bunker = way([(x + 1, z) for x, z in BUNKER], True, golf='bunker')     # the map sits 1 m off
        way(blob(60, 30, 14, 10), True, natural='water')
        way([(30, 200), (34, 0), (45, -100)], False, golf='cartpath')
        cls.house = way(HOUSE, True, building='yes', name='Clubhouse')
        pin = len(nodes) + 1
        nodes.append(lonlat(22, -147))
        tag = lambda t: ''.join(f'<tag k="{k}" v="{v}"/>' for k, v in t.items())
        (w / 'map.osm.xml').write_text('<osm>' + ''.join(f'<node id="{i + 1}" lon="{a:.9f}" lat="{b:.9f}">{tag({"golf": "pin"}) if i + 1 == pin else ""}</node>' for i, (a, b) in enumerate(nodes))
                                       + ''.join(f'<way id="{i}">' + ''.join(f'<nd ref="{r}"/>' for r in refs) + tag(t) + '</way>' for i, refs, t in ways) + '</osm>')
        # Elevation source
        x, z = np.meshgrid(np.arange(-HALF, HALF) + .5, np.arange(-HALF, HALF) + .5)
        cls.dem = Path(cls.temp.name) / 'dem.tif'
        with rasterio.open(cls.dem, 'w', driver='GTiff', width=2 * HALF, height=2 * HALF, count=1, dtype='float32', crs=f'EPSG:{EPSG}',
                           transform=from_origin(E0 - HALF, N0 + HALF, 1, 1), nodata=-9999) as d:
            d.write(ground(x, z).astype('float32'), 1)
        # Photograph at 0.25 m: turf, sand with a grass island, dark crowns except the felled ones
        size = HALF * 8
        rng = np.random.default_rng(3)
        photo = np.empty((size, size, 3), np.int16)
        photo[:] = (110, 150, 90)
        px = lambda points: np.int32([((a + HALF) * 4 - .5, (b + HALF) * 4 - .5) for a, b in points])
        cv2.fillPoly(photo, [px(BUNKER)], (232, 226, 210))
        cv2.fillPoly(photo, [px(ISLAND)], (110, 150, 90))
        cv2.fillPoly(photo, [px(NEW_BUNKER)], (232, 226, 210))
        for i, (a, b, _, r) in enumerate(TREES):
            if i not in FELLED:
                cv2.circle(photo, tuple(int(v) for v in px([(a, b)])[0]), int(r * 4 + 4), (45, 70, 40), -1)
        photo = np.clip(photo + rng.integers(-5, 6, photo.shape), 1, 255).astype(np.uint8)
        cls.photo = Path(cls.temp.name) / 'photo.tif'
        with rasterio.open(cls.photo, 'w', driver='GTiff', width=size, height=size, count=3, dtype='uint8', crs=f'EPSG:{EPSG}', transform=from_origin(E0 - HALF, N0 + HALF, .25, .25)) as d:
            d.write(np.moveaxis(photo, 2, 0))
        # Lidar
        gx, gz = rng.uniform(-HALF, HALF, (2, 900000))
        kind, top = np.full(gx.shape, 2), ground(gx, gz)
        for a, b, h, r in TREES:
            d = np.hypot(gx - a, gz - b)
            hit = (d < r) & (rng.random(gx.size) < .75)
            kind[hit], top[hit] = 1, (ground(a, b) + h * (1 - .45 * d[hit] / r))
        hit = (gx > 100) & (gx < 120) & (gz > 100) & (gz < 112)
        kind[hit], top[hit] = 6, ground(110, 106) + 7
        tips = np.array([(a, b, ground(a, b) + h) for a, b, h, _ in TREES])       # one return on each very top
        gx, gz, top, kind = np.append(gx, tips[:, 0]), np.append(gz, tips[:, 1]), np.append(top, tips[:, 2]), np.append(kind, np.ones(len(tips), int))
        header = laspy.LasHeader(point_format=6, version='1.4')
        header.add_crs(CRS.from_epsg(EPSG))
        header.scales, header.offsets = [.01] * 3, [E0, N0, 0]
        las = laspy.LasData(header)
        las.x, las.y, las.z, las.classification = E0 + gx, N0 - gz, top, kind.astype(np.uint8)
        cls.las = Path(cls.temp.name) / 'cloud.laz'
        las.write(cls.las)

        W = ('--work', w)
        run('get-elevation', *W, '--source', cls.dem, '--vertical', 'EPSG:5703', '--label', 'test', '--collected', '2020-01-01', '--licence', 'none needed', '--pad-m', 40)
        run('get-imagery', *W, '--file', cls.photo, '--name', 'photo', '--date', '2024-01-01', '--source', 'test', '--licence', 'none needed')
        run('get-lidar', *W, '--files', cls.las, '--collected', '2020-01-01')
        cls.ambiguous = run('build-course', *W, ok=False)
        run('build-course', *W, '--course', 'short', '--only-this-course', '--title', 'Short Course')
        cls.short = json.loads((w / 'course.json').read_text())
        run('build-course', *W, '--named-holes', '--rebuild')
        cls.traced = run('trace-bunkers', *W, '--images', 'photo')
        run('trace-bunkers', *W, '--images', 'photo', '--add', 'found--25-60')
        run('clean-fairways', *W)
        run('add-buildings', *W)
        run('find-trees', *W, '--still-standing', 'photo')
        run('add-forest-floor', *W, '--cover', 'pine straw', '--min-area-m2', 50)
        cls.details = w / 'details.json'
        cls.details.write_text(json.dumps({'environment': {'sand': {'value': 'white', 'evidence': 'test', 'confidence': 'observed'}},
                                           'features': {f'osm-way-{cls.bunker}': {'depthM': 1.5, 'face': 'grass', 'evidence': 'test', 'confidence': 'observed'}}}))
        run('apply-details', *W, '--details', cls.details)
        card = w / 'card.json'
        card.write_text(json.dumps({'pars': [4, 4], 'yards': [383, 318]}))
        # The invented licence is not USGS, so the two lidar sources must be flagged.
        cls.check = run('check-course', *W, '--card', card, ok=False)
        run('draw-course', *W, '--hole', 1, '--trees')
        cls.out = Path(cls.temp.name) / 'out'
        run('export-course', *W, '--out', cls.out)
        cls.c = json.loads((cls.out / 'course.json').read_text())
        cls.F = cls.c['features']

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_two_courses_stop_and_are_listed(self):
        self.assertNotEqual(self.ambiguous.returncode, 0)
        self.assertIn('Two routes share a hole number', self.ambiguous.stderr)
        self.assertIn('osm-way-103', self.ambiguous.stdout)

    def test_one_course_of_several(self):
        c = self.short
        self.assertEqual((c['name'], len(c['holes']), c['holes'][0]['number'], c['holes'][0]['par']), ('Short Course', 1, 1, 3))
        self.assertEqual((len(c['features']['greens']), len(c['features']['tees'])), (1, 1))

    def test_holes(self):
        one, two = self.c['holes']
        self.assertEqual((one['name'], one['par'], len(one['tees']), len(two['tees'])), ('Out', 4, 2, 1))
        self.assertGreater(two['route'][-1][1], 100)                       # turned round to run tee to green
        self.assertAlmostEqual(one['route'][0][2], float(ground(0, 200)), delta=.05)
        pin = next(g for g in self.F['greens'] if g['hole'] == 1)
        self.assertEqual(pin['pinStatus'], 'mapped')
        self.assertAlmostEqual(pin['pin'][0], 22, delta=.01)

    def test_the_other_course_keeps_its_features(self):
        self.assertEqual(sum(g['hole'] is None for g in self.F['greens']), 1)
        self.assertEqual(sum(t['hole'] is None for t in self.F['tees']), 1)

    def test_bunker_follows_the_sand_not_the_map(self):
        b = self.F['bunkers'][0]
        self.assertTrue(b['status'].startswith('traced'), b['status'])
        truth, got = Polygon(BUNKER), Polygon(b['outline'])
        self.assertGreater(got.intersection(truth).area / got.union(truth).area, .95)
        self.assertEqual(len(b['inner']), 1)
        self.assertEqual((b['depthM'], b['face'], b['depthStatus']), (1.5, 'grass', 'observed'))

    def test_sand_missing_from_the_map(self):
        self.assertIn('not in the map; look at the pink ones: found--25-60\n', self.traced.stdout)
        b = next(b for b in self.F['bunkers'] if b['id'] == 'found--25-60')
        truth, got = Polygon(NEW_BUNKER), Polygon(b['outline'])
        self.assertGreater(got.intersection(truth).area / got.union(truth).area, .9)

    def test_trees(self):
        found = [(t['x'], t['z'], t['heightM'], t['crownRadiusM']) for t in self.c['trees']]
        standing = [t for i, t in enumerate(TREES) if i not in FELLED]
        self.assertEqual(len(found), len(standing))
        for x, z, h, r in standing:
            d, height, crown = min((math.hypot(x - a, z - b), q, c) for a, b, q, c in found)
            self.assertLess(d, 1)
            self.assertAlmostEqual(height, h, delta=.3)
            self.assertAlmostEqual(crown, r, delta=.6)

    def test_building(self):
        b = self.c['buildings'][0]
        self.assertEqual((b['name'], b['heightStatus'], b['onProperty']), ('Clubhouse', 'lidar, building returns', True))
        self.assertAlmostEqual(b['heightM'], 7, delta=.6)

    def test_rasters(self):
        m, b = self.c['elevation']['heightmap'], self.c['bounds']
        h = cv2.imread(str(self.out / m['file']), cv2.IMREAD_UNCHANGED)
        self.assertEqual((h.dtype, h.shape), (np.uint16, (m['height'], m['width'])))
        x, z = b['minX'] + (np.arange(m['width']) + .5) * m['widthM'] / m['width'], b['minZ'] + (np.arange(m['height']) + .5) * m['depthM'] / m['height']
        self.assertLess(abs(m['minM'] + h / 65535 * (m['maxM'] - m['minM']) - ground(*np.meshgrid(x, z))).max(), .05)
        s = self.c['surfaces']
        grid = cv2.imread(str(self.out / s['file']), cv2.IMREAD_UNCHANGED)
        at = lambda x, z: s['legend'][str(grid[int((z - b['minZ']) / s['cellM']), int((x - b['minX']) / s['cellM'])])]
        self.assertEqual([at(20, -152), at(34, -140), at(40, -140), at(10, 20), at(60, 30)], ['greens', 'bunkers', 'other ground', 'fairways', 'water'])
        with rasterio.open(self.out / 'elevation.tif') as t, rasterio.open(self.dem) as source:
            e, n = E0 + 33.5, N0 - 71.5
            self.assertEqual(next(t.sample([(e, n)]))[0], next(source.sample([(e, n)]))[0])

    def test_layers_match_course_json(self):
        to = Transformer.from_crs(4326, EPSG, always_xy=True)
        layer = json.loads((self.out / 'layers/bunkers.geojson').read_text())['features'][0]
        e, n = to.transform(*np.array(layer['geometry']['coordinates'][0]).T)
        got = Polygon(np.column_stack([np.array(e) - E0, N0 - np.array(n)]))
        self.assertLess(got.symmetric_difference(Polygon(self.F['bunkers'][0]['outline'])).area, .05)
        self.assertTrue(Polygon(layer['geometry']['coordinates'][0]).exterior.is_ccw)

    def test_check_flags_only_the_missing_licences(self):
        self.assertEqual(self.check.returncode, 1)
        self.assertEqual(len(re.findall('no licence recorded', self.check.stdout)), 2, self.check.stdout)
        self.assertNotIn('card says', self.check.stdout)

    def test_details_need_evidence(self):
        bad = self.work / 'bad.json'
        bad.write_text(json.dumps({'features': {f'osm-way-{self.bunker}': {'depthM': 3}}}))
        done = run('apply-details', '--work', self.work, '--details', bad, ok=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no evidence', done.stderr)

    def test_format_page_names_every_field(self):
        page = (ROOT / 'skills/course-import/references/course-format.md').read_text()
        keys = set(self.c) | set(self.c['holes'][0]) | set(self.F) | set(self.c['trees'][0]) | set(self.c['buildings'][0]) | set(self.c['frame']) - {'axes', 'toProjected'}
        self.assertEqual([k for k in sorted(keys) if f'`{k}`' not in page and k not in ('id',)], [])

    def test_settled_questions_leave_the_open_list(self):
        (self.work / 'settled.json').write_text(json.dumps({'have no depth': 'left for the greenkeeper'}))
        try:
            run('check-course', '--work', self.work, ok=False)
            found = json.loads((self.work / 'check.json').read_text())
        finally:
            (self.work / 'settled.json').unlink()
            run('check-course', '--work', self.work, ok=False)
        self.assertTrue(found['settled'])
        self.assertFalse([q for q in found['openQuestions'] if 'have no depth' in q])

    def test_square_terrain_for_game_engines(self):
        out = self.work / 'square'
        run('export-course', '--work', self.work, '--out', out, '--raw', 129)
        c = json.loads((out / 'course.json').read_text())
        raw, b = c['elevation']['raw'], c['bounds']
        z = np.fromfile(out / 'terrain.raw', '<u2').reshape(129, 129) / 65535 * raw['sizeM'][1] + raw['lowestM']
        with rasterio.open(out / 'elevation.tif') as s:
            for row, col in ((20, 30), (64, 64), (100, 90)):      # first row in the south
                x, south = b['minX'] + col / 128 * raw['sizeM'][0], b['maxZ'] - row / 128 * raw['sizeM'][2]
                self.assertAlmostEqual(z[row, col], next(s.sample([(E0 + x, N0 - south)]))[0], delta=.5)


if __name__ == '__main__':
    unittest.main()
