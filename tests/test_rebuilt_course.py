"""Changes laid over a traced course, the faults the check looks for, shaded sand, close-set woods and
houses the map lacks. Small invented work folders, written directly.

  python -m unittest discover tests
"""
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import Point, Polygon

SCRIPTS = Path(__file__).resolve().parent.parent / 'skills/course-import/scripts'
E0, N0, EPSG, HALF = 500000.0, 4000000.0, 26917, 200
KINDS = ('tees', 'greens', 'fairways', 'rough', 'bunkers', 'water', 'forestFloor', 'woods', 'flowerBeds', 'sand', 'drivingRange', 'bridges', 'streams', 'cartPaths', 'roads')
SEEN = {'date': '2025-11', 'evidence': 'invented', 'confidence': 'observed'}


def run(script, work, *args, ok=True):
    done = subprocess.run([sys.executable, SCRIPTS / f'{script}.py', '--work', work, *map(str, args)], capture_output=True, text=True)
    if ok and done.returncode:
        raise AssertionError(f'{script}: {done.stdout}\n{done.stderr}')
    return done


def ring(x, z, rx, rz=None, n=48):
    return [[round(x + rx * math.cos(2 * math.pi * k / n), 3), round(z + (rz or rx) * math.sin(2 * math.pi * k / n), 3)] for k in range(n)]


def area(i, outline, **more):
    return {'id': i, 'status': 'mapped', 'outline': outline, 'areaM2': round(Polygon(outline).area, 1), **more}


def tree(i, x, z, r=3, h=15):
    return {'id': i, 'x': x, 'z': z, 'heightM': h, 'crownRadiusM': r, 'shape': 'rounded', 'inBounds': True, 'groundM': 10.0}


class Folder(unittest.TestCase):
    """One par 4 running north from z 150 to -150 on level ground at 10 m."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.w = w = Path(temp.name)
        for folder in ('terrain', 'imagery', 'lidar/p01'):
            (w / folder).mkdir(parents=True)
        n = 2 * HALF + 1
        np.zeros((n, n), '<f4').tofile(w / 'terrain/heights.f32')
        (w / 'terrain/manifest.json').write_text(json.dumps({'grid': {'bounds': {'minX': -HALF, 'minZ': -HALF, 'maxX': HALF, 'maxZ': HALF}, 'width': n, 'height': n, 'spacing': 1, 'heightOriginM': 10, 'pixelEdgeBounds': [-HALF - .5, -HALF - .5, HALF + .5, HALF + .5]},
                                                             'source': {'label': 'test', 'resampled': False}}))
        F = {k: [] for k in KINDS}
        F['tees'] = [area('tee', [[-4, 146], [4, 146], [4, 154], [-4, 154]], hole=1, toGreenM=300.0)]
        F['greens'] = [area('green', ring(0, -150, 10), hole=1, pin=[2, -152, 10.0], pinStatus='mapped')]
        F['fairways'] = [area('fairway', [[-15, 60], [15, 60], [15, -130], [-15, -130]], hole=1)]
        F['bunkers'] = [area('left', ring(-30, 0, 6), hole=1, depthM=None), area('right', ring(30, 0, 6), hole=1, depthM=None)]
        F['water'] = [area('pond', ring(70, 0, 20), hole=1, surfaceM=9.8, depthM=None)]
        F['cartPaths'] = [{'id': 'path', 'status': 'mapped', 'line': [[-60, 150], [-60, -150]], 'widthM': 3}]
        self.course = {'name': 'Invented', 'frame': {'crs': f'EPSG:{EPSG}', 'verticalCrs': 'EPSG:5703', 'originEasting': E0, 'originNorthing': N0}, 'bounds': {'minX': -150, 'minZ': -190, 'maxX': 150, 'maxZ': 190},
                       'lengthM': 300.0, 'holes': [{'number': 1, 'name': None, 'par': 4, 'route': [[0, 150, 10.0], [0, -150, 10.0]], 'lengthM': 300.0, 'green': 'green', 'tees': ['tee']}],
                       'features': F, 'trees': [tree('a', -90, 0), tree('b', -45, 60), tree('c', 45, -60)], 'buildings': [],
                       'sources': {'trees': {'what': 'trees', 'source': 'test', 'licence': 'none needed', 'checkedAgainst': ['2024']}}}
        self.save()

    def save(self):
        (self.w / 'course.json').write_text(json.dumps(self.course))

    def read(self, name='course.json'):
        return json.loads((self.w / name).read_text())

    def change(self, *changes, ok=True):
        (self.w / 'changes.json').write_text(json.dumps({'changes': [SEEN | c for c in changes]}))
        return run('apply-changes', self.w, ok=ok)

    def feature(self, i):
        return next((f for items in self.read()['features'].values() for f in items if f['id'] == i), None)

    def asked(self):
        run('check-course', self.w, ok=False)
        found = self.read('check.json')
        return '\n'.join(found['errors']), '\n'.join(found['openQuestions'])


class Changes(Folder):
    ALL = ({'do': 'move', 'id': 'left', 'by': [5, -2], 'goodToM': 2}, {'do': 'resize', 'id': 'pond', 'scale': .5}, {'do': 'remove', 'id': 'right'},
           {'do': 'add', 'kind': 'bunkers', 'id': 'new-pot', 'hole': 1, 'at': [45, -60], 'radiusM': 4, 'confidence': 'inferred'}, {'do': 'move', 'id': 'green', 'by': [0, -8]},
           {'do': 'start', 'hole': 1, 'at': [0, 165]}, {'do': 'add', 'kind': 'trees', 'at': [-100, 40], 'heightM': 12, 'crownRadiusM': 3}, {'do': 'remove', 'kind': 'trees', 'at': [-91, 0]})

    def test_each_change_lands(self):
        self.change(*self.ALL)
        c = self.read()
        self.assertAlmostEqual(Polygon(self.feature('left')['outline']).centroid.x, -25, delta=.01)
        self.assertEqual(self.feature('left')['changed'][0]['goodToM'], 2)
        self.assertAlmostEqual(self.feature('pond')['areaM2'], Polygon(ring(70, 0, 20)).area / 4, delta=.5)
        self.assertIsNone(self.feature('right'))
        self.assertIn('inferred', self.feature('new-pot')['status'])
        h = c['holes'][0]
        self.assertEqual((h['lengthM'], h['route'][-1][:2], self.feature('green')['pin'][:2]), (323.0, [0, -158], [2, -160]))
        self.assertEqual([t['id'] for t in c['trees']], ['b', 'new-tree--100-40'])       # a is felled, c stood in the new bunker

    def test_again_is_the_same_and_none_is_the_original(self):
        self.change(*self.ALL)
        once = self.read()
        self.change(*self.ALL)
        self.assertEqual(self.read(), once)
        self.change()
        self.assertEqual(self.read()['features'], self.course['features'])
        self.assertEqual((self.read()['holes'], self.read()['trees']), (self.course['holes'], self.course['trees']))

    def test_an_earlier_step_run_again_is_kept_and_the_check_notices(self):
        self.change(*self.ALL)
        self.assertNotIn('no longer in the course', self.asked()[0])
        c = self.read()
        c['features']['bunkers'] = [area('left', ring(-31, 0, 7), hole=1, depthM=1.2, details={'depthM': {}}), area('right', ring(30, 0, 5), hole=1, depthM=None)]     # traced afresh
        c['trees'] = [tree('n1', -91, 1), tree('n2', -45, 60)]
        (self.w / 'course.json').write_text(json.dumps(c))
        self.assertIn('no longer in the course', self.asked()[0])
        self.change(*self.ALL)
        left = self.feature('left')
        self.assertAlmostEqual(left['areaM2'], Polygon(ring(0, 0, 7)).area, delta=.1)
        self.assertAlmostEqual(Polygon(left['outline']).centroid.x, -26, delta=.01)
        self.assertEqual((left['depthM'], self.feature('right')), (1.2, None))
        self.assertEqual([t['id'] for t in self.read()['trees']], ['n2', 'new-tree--100-40'])
        self.change()
        self.assertAlmostEqual(self.feature('right')['areaM2'], Polygon(ring(0, 0, 5)).area, delta=.1)

    def test_offsets_from_a_tee_are_refused(self):
        """The same bunker told from the tee (30 right, 150 out) is not where the site has it."""
        for bad in ({'do': 'move', 'id': 'right', 'to': [30, -150]}, {'do': 'add', 'kind': 'bunkers', 'id': 'new-1', 'hole': 1, 'at': [30, -290], 'radiusM': 4},
                    {'do': 'add', 'kind': 'bunkers', 'id': 'new-1', 'hole': 1, 'at': [140, 0], 'radiusM': 4}, {'do': 'start', 'hole': 1, 'at': [0, 0]}):
            done = self.change({'do': 'remove', 'id': 'left'}, bad, ok=False)
            self.assertIn('offsets from a tee', done.stderr)
            self.assertEqual(self.read(), self.course)     # not even the good one

    def test_changes_not_laid_yet_are_an_error(self):
        (self.w / 'changes.json').write_text('{"changes": []}')
        self.assertIn('has not been laid', self.asked()[0])

    def test_a_change_needs_its_evidence(self):
        self.assertIn('evidence', self.change({'do': 'remove', 'id': 'left', 'evidence': ''}, ok=False).stderr)
        self.assertIn('confidence', self.change({'do': 'remove', 'id': 'left', 'confidence': 'sure'}, ok=False).stderr)

    def test_one_floor_of_sand_in_two_pieces(self):
        self.course['features']['bunkers'] = [area('west', [[0, 0], [10, 0], [10, 8], [0, 8]], hole=1), area('east', [[12, 0], [20, 0], [20, 8], [12, 8]], hole=1)]
        self.save()
        self.change({'do': 'join', 'id': 'west', 'with': ['east']})
        self.assertAlmostEqual(self.feature('west')['areaM2'], 160, delta=4)
        self.assertIsNone(self.feature('east'))

    def test_changes_reach_the_sources_page(self):
        self.change(*self.ALL)
        run('export-course', self.w, '--out', self.w / 'out')
        page = (self.w / 'out/SOURCES.md').read_text()
        self.assertIn('| move left | 2025-11 | invented | observed, good to 2 m |', page)


class Faults(Folder):
    def test_a_sound_course_raises_none(self):
        errors, questions = self.asked()
        self.assertEqual(errors, '')
        for words in ('reach into water', 'stand in', 'one spot', 'across the tee shot', 'no fairway', 'too small'):
            self.assertNotIn(words, questions)

    def test_every_fault_is_found(self):
        F = self.course['features']
        F['bunkers'] += [area('wet', ring(50, 0, 6), hole=1), area('scrap', ring(-40, 30, 1), hole=1), area('astray', ring(140, 180, 6), hole=1)]
        self.course['holes'][0]['route'] = [[0, 150, 10.0], [0, -150, 10.0]]
        F['bunkers'][-1]['outline'] = ring(-140, -20, 6)
        F['fairways'][0]['outline'] = [[-15, 60], [15, 60], [15, -70], [-15, -70]]
        self.course['trees'] += [tree('drowned', 70, 0), tree('on-path', -60, 20), tree('in-sand', -30, 0), tree('twin', -45, 60), tree('wide', 11, 90, 10, 20), tree('low', -11, 60, 10, 5), tree('slim', 11, 100, 3, 20)]
        self.save()
        errors, questions = self.asked()
        self.assertIn('astray: 134 m from hole 1', errors)
        self.assertIn('b and twin', errors)
        self.assertIn('1 bunkers reach into water', questions)
        for words in ('1 trees stand in water', '1 trees stand in paths and roads', '1 trees stand in bunkers', '1 bunkers are too small', 'no fairway for'):
            self.assertIn(words, questions)
        self.assertIn('1 crowns reach across the tee shot within 130 m of the back tee', questions)
        self.assertIn('wide at 11,90', questions)


class Shade(Folder):
    """A tree's shadow lies across the sand and cuts it in two."""
    BUNKER = ring(30, 0, 9, 6)

    def picture(self, name, date, band):
        size = HALF * 8
        photo = np.empty((size, size, 3), np.int16)
        photo[:] = (110, 150, 90)
        px = lambda points: np.int32([((x + HALF) * 4 - .5, (z + HALF) * 4 - .5) for x, z in points])
        cv2.fillPoly(photo, [px(self.BUNKER)], (232, 226, 210))
        if band:
            photo[:, slice(*((np.array(band) + HALF) * 4).astype(int))] = photo[:, slice(*((np.array(band) + HALF) * 4).astype(int))] * .42
        photo = np.clip(photo + np.random.default_rng(3).integers(-4, 5, photo.shape), 1, 255).astype(np.uint8)
        with rasterio.open(self.w / f'imagery/{name}.tif', 'w', driver='GTiff', width=size, height=size, count=3, dtype='uint8', crs=f'EPSG:{EPSG}', transform=from_origin(E0 - HALF, N0 + HALF, .25, .25)) as d:
            d.write(np.moveaxis(photo, 2, 0))
        index = self.w / 'imagery/imagery.json'
        index.write_text(json.dumps((json.loads(index.read_text()) if index.exists() else {}) | {name: {'file': f'{name}.tif', 'date': date, 'source': 'test', 'licence': 'none needed'}}))

    def traced(self, images):
        self.course['features']['bunkers'] = [area('b', [[x + .8, z] for x, z in self.BUNKER], hole=1), area('other', ring(-30, 40, 5), hole=1)]
        self.save()
        run('trace-bunkers', self.w, '--images', images)
        b, truth = self.feature('b'), Polygon(self.BUNKER)
        got = Polygon(b['outline'])
        return b['status'], got.intersection(truth).area / got.union(truth).area

    def test_joined_across_shade_and_said_so(self):
        self.picture('dim', '2024-01-01', (30, 34))
        status, overlap = self.traced('dim')
        self.assertIn('traced from dim', status)
        self.assertIn('joined across shade', status)
        self.assertGreater(overlap, .93)

    def test_an_open_view_is_preferred(self):
        self.picture('dim', '2024-01-01', (30, 34))
        self.picture('open', '2022-01-01', None)
        status, overlap = self.traced('dim,open')
        self.assertIn('traced from open', status)
        self.assertNotIn('shade', status)

    def test_mostly_shaded_sand_keeps_the_map(self):
        self.picture('dark', '2024-01-01', (24, 36))
        self.assertTrue(self.traced('dark')[0].startswith('mapped'))


class Lidar(Folder):
    def cloud(self, returns, seed=1, count=900000):
        rng = np.random.default_rng(seed)
        x, z = rng.uniform(-HALF / 2, HALF / 2, (2, count))
        top, kind = np.full(count, 10.), np.full(count, 2.)
        returns(rng, x, z, top, kind)
        np.savez(self.w / 'lidar/p01/points.npz', points=np.column_stack([x, z, top, kind]))
        (self.w / 'lidar/p01/tile.json').write_text(json.dumps({'survey': 'test', 'collected': '2020', 'source': 'test'}))

    def test_close_set_woods(self):
        """Trees 5 m apart: the finder keeps one top to a clump. The rest are inferred, on canopy only."""
        rng = np.random.default_rng(2)
        wood = [(x + rng.normal(0, 1), z + rng.normal(0, 1), rng.uniform(16, 24), rng.uniform(2.4, 3.4)) for x in np.arange(-95, -30, 5) for z in np.arange(-95, 90, 5)]
        lone = (60, 60, 15, 4)

        def returns(rng, x, z, top, kind):
            for a, b, h, r in (*wood, lone):
                d = np.hypot(x - a, z - b)
                y = 10 + h * (1 - .35 * (d / r) ** 2)
                hit = (d < r) & (rng.random(x.size) < .85) & (y > top)
                top[hit], kind[hit] = y[hit], 1
        self.cloud(returns)
        self.course['features']['water'] = [area('pond', ring(-60, 0, 12), hole=1)]
        self.save()
        gx, gz = np.meshgrid(np.arange(-93, -32, .5), np.arange(-93, 85, .5))
        cover = lambda trees: np.any([np.hypot(gx - x, gz - z) < r for x, z, r in trees], axis=0)
        truth = cover([(x, z, r) for x, z, _, r in wood]) & (np.hypot(gx + 60, gz) > 14)
        share, false = {}, {}
        for option in ((), ('--fill-canopy',)):
            run('find-trees', self.w, *option)
            trees = self.read()['trees']
            got = cover([(t['x'], t['z'], t['crownRadiusM']) for t in trees])
            share[option], false[option] = (got & truth).sum() / truth.sum(), (got & ~cover([(x, z, r) for x, z, _, r in wood])).sum() / got.sum()
            added = [t for t in trees if 'status' in t]
            self.assertEqual(bool(added), bool(option))
        self.assertLess(share[()], .85)
        self.assertGreater(share[('--fill-canopy',)], .92)
        self.assertLess(false[('--fill-canopy',)], false[()] + .02)
        self.assertTrue(all(t['status'].startswith('inferred') and 12 < t['heightM'] < 25 for t in added))
        self.assertFalse([t for t in added if math.hypot(t['x'] + 60, t['z']) < 11.9 or math.hypot(t['x'] - 60, t['z'] - 60) < 8])

    def test_houses_the_map_lacks(self):
        box = lambda x, z, w=12, d=10: [(x, z), (x + w, z), (x + w, z + d), (x, z + d)]
        known, missing, tent = box(20, 20), box(60, 20), box(20, 60)

        def returns(rng, x, z, top, kind):
            for house in (known, missing):
                hit = (x > house[0][0]) & (x < house[2][0]) & (z > house[0][1]) & (z < house[2][1])
                top[hit], kind[hit] = 16, 1                # no class for roofs
        self.cloud(returns)
        back = Transformer.from_crs(EPSG, 4326, always_xy=True)
        lonlat = lambda points: [list(back.transform(E0 + x, N0 - z)) for x, z in (*points, points[0])]
        edge = lonlat([(-150, -190), (150, -190), (150, 190), (-150, 190)])
        lon, lat = zip(*edge)
        (self.w / 'boundary.geojson').write_text(json.dumps({'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [edge]}}))
        (self.w / 'site.json').write_text(json.dumps({'crs': f'EPSG:{EPSG}', 'originEasting': E0, 'originNorthing': N0, 'bbox': [min(lon), min(lat), max(lon), max(lat)]}))
        corners = lonlat(known)[:-1]
        (self.w / 'map.osm.xml').write_text('<osm>' + ''.join(f'<node id="{k}" lon="{x}" lat="{y}"/>' for k, (x, y) in enumerate(corners, 1))
                                            + '<way id="9">' + ''.join(f'<nd ref="{k}"/>' for k in (1, 2, 3, 4, 1)) + '<tag k="building" v="yes"/></way></osm>')
        feature = lambda points: {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Polygon', 'coordinates': [lonlat(points)]}}
        more = [feature([(x + 1, z + 1) for x, z in known]), feature(missing), feature(tent), feature([(x + 90000, z) for x, z in missing])]
        lines, whole = self.w / 'lines.geojsonl', self.w / 'whole.geojson'
        lines.write_text('\n'.join(map(json.dumps, more)))
        whole.write_text(json.dumps({'type': 'FeatureCollection', 'features': more}))
        for file in (lines, whole):
            run('add-buildings', self.w, '--footprints', file, '--footprints-source', 'Open Outlines', '--footprints-licence', 'ODbL 1.0')
            c = self.read()
            self.assertEqual([b['id'] for b in c['buildings']], ['osm-way-9', 'footprint-66-25'])
            self.assertAlmostEqual(c['buildings'][1]['heightM'], 6, delta=.1)
            self.assertEqual(c['sources']['footprints']['licence'], 'ODbL 1.0')
        self.assertNotEqual(run('add-buildings', self.w, '--footprints', lines, ok=False).returncode, 0)      # a licence is asked for


if __name__ == '__main__':
    unittest.main()
