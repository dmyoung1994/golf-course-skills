"""Draw a hole, trace it, build it, and find the camera that took its picture.

The plan is drawn to known numbers and the view is projected from a known camera, so both
tracing and matching can be compared with the truth.
"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'skills/concept-to-course/scripts'
IMPORT = ROOT / 'skills/course-import/scripts'


def run(script, *args, folder=SCRIPTS):
    done = subprocess.run([sys.executable, folder / f'{script}.py', *map(str, args)], capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(f'{script}: {done.stdout}\n{done.stderr}')
    return done.stdout


def drawing():
    """A 350 m par 4 at 0.5 m a pixel, play running up the picture, sea on the right."""
    im = np.full((860, 420, 3), (70, 120, 90), np.uint8)
    cv2.rectangle(im, (330, 0), (420, 860), (150, 100, 40), -1)
    cv2.ellipse(im, (200, 350), (32, 200), 0, 0, 360, (95, 175, 130), -1)
    cv2.ellipse(im, (200, 90), (26, 30), 0, 0, 360, (140, 215, 175), -1)
    cv2.ellipse(im, (150, 110), (14, 10), 0, 0, 360, (200, 225, 240), -1)
    cv2.ellipse(im, (255, 400), (12, 20), 0, 0, 360, (200, 225, 240), -1)
    cv2.rectangle(im, (190, 780), (210, 800), (120, 190, 150), -1)
    noise = np.random.default_rng(3).normal(0, 4, im.shape)
    return cv2.GaussianBlur((im + noise).clip(0, 255).astype(np.uint8), (0, 0), 1)


class Concept(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.work = w = Path(cls.temp.name) / 'work'
        (w / 'pictures').mkdir(parents=True)
        cv2.imwrite(str(w / 'pictures/plan.png'), drawing())
        at = lambda kind, x, y: {'kind': kind, 'at': [x, y]}
        cls.book = {'name': 'Test Links', 'plans': [{
            'image': 'plan.png', 'hole': 1, 'par': 4, 'lengthM': 350, 'tee': [200, 790], 'green': [200, 90], 'place': {'tee': [0, 0], 'headingDeg': 90},
            'features': [at('greens', 200, 90), at('fairways', 200, 350), at('tees', 200, 790) | {'name': 'back'}, at('bunkers', 150, 110), at('bunkers', 255, 400), at('other', 100, 500),
                         {'kind': 'sea', 'outline': [[330, -900], [330, 1700], [2500, 1700], [2500, -900]]}]}]}
        cls.save()
        run('trace-plan', '--work', w)
        design = json.loads((w / 'design.json').read_text())
        design['land'] |= {'style': 'flat', 'reliefM': 3, 'marginM': 130, 'spots': [{'hole': 1, 'along': 0, 'heightM': 24, 'reachM': 70}, {'hole': 1, 'along': 200, 'heightM': 13}, {'hole': 1, 'along': 350, 'heightM': 14}],
                           'rocks': [{'hole': 1, 'at': [150, 95], 'sizeM': 12, 'heightM': 7}]}
        design['land']['coast'] |= {'shore': 'cliff', 'cliffM': 14}
        (w / 'design.json').write_text(json.dumps(design))
        run('make-land', '--work', w)
        run('build-design', '--work', w)
        cls.course = json.loads((w / 'course.json').read_text())

    @classmethod
    def save(cls):
        (cls.work / 'pictures.json').write_text(json.dumps(cls.book))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def feature(self, kind, n=0):
        return self.course['features'][kind][n]

    def test_traced_shapes_have_the_drawn_size_and_place(self):
        self.assertEqual(len(self.course['features']['bunkers']), 2)
        green, sand = Polygon(self.feature('greens')['outline']), Polygon(self.feature('bunkers')['outline'])
        self.assertAlmostEqual(green.area, math.pi * 13 * 15, delta=90)
        self.assertLess(math.hypot(green.centroid.x - 350, green.centroid.y), 2)       # heading 90: play runs east, right is south
        self.assertLess(math.hypot(sand.centroid.x - 340, sand.centroid.y + 25), 2)
        self.assertAlmostEqual(Polygon(self.feature('fairways')['outline']).area, math.pi * 16 * 100, delta=700)

    def test_ground_follows_the_picture(self):
        tee, green = self.feature('tees')['elevationM'], self.feature('greens')['elevationM']
        self.assertAlmostEqual(tee, 24, delta=2)
        self.assertAlmostEqual(green, 14.6, delta=2)
        sea = next(f for f in self.course['features']['water'] if f.get('name') == 'sea')
        self.assertEqual(sea['surfaceM'], 0)
        self.assertAlmostEqual(min(z for _, z in sea['outline']), 65, delta=14)
        self.assertEqual(len(self.course['features']['rocks']), 1)

    def test_camera_is_found(self):
        eye, heading, focal, horizon, wide, tall = (-3.0, 2.0, 27.5), math.radians(91), 1100, 260, 1200, 800

        def pixel(x, z, y):
            d = math.sin(heading), -math.cos(heading)
            v = x - eye[0], z - eye[1]
            depth, right = v[0] * d[0] + v[1] * d[1], -v[0] * d[1] + v[1] * d[0]
            return [wide / 2 + focal * right / depth, horizon - focal * (y - eye[2]) / depth]
        middle = lambda f: np.mean(f['outline'], 0)
        ground = self.ground()
        spots = {'green': self.feature('greens'), 'bunker:1': self.feature('bunkers'), 'bunker:2': self.feature('bunkers', 1)}
        cv2.imwrite(str(self.work / 'pictures/view.png'), np.full((tall, wide, 3), 120, np.uint8))
        foot = pixel(300, -40, ground(300, -40))
        self.book['views'] = [{'image': 'view.png', 'hole': 1, 'horizon': horizon, 'points': [{'is': k, 'at': pixel(*middle(f), ground(*middle(f)))} for k, f in spots.items()],
                               'trees': [{'foot': foot, 'top': [foot[0], foot[1] - 12 * focal / 303], 'crown': [foot[0] - 15, foot[0] + 15]}],
                               'features': [{'kind': 'sea', 'outline': [pixel(*p, 0) for p in ((150, 70), (250, 75), (330, 90), (330, 160), (150, 160))]}]}]
        self.save()
        run('match-view', '--work', self.work)
        found = json.loads((self.work / 'match.json').read_text())['1']
        self.assertLess(max(p['pixelsOff'] for p in found['points']), 12)
        self.assertAlmostEqual(found['camera']['headingDeg'], 91, delta=1.5)
        self.assertAlmostEqual(found['camera']['heightM'], 27.5, delta=1.5)
        self.assertAlmostEqual(found['trees'][0]['side'], -40, delta=5)
        self.assertAlmostEqual(found['trees'][0]['heightM'], 12, delta=2)
        shore = np.array(found['features'][0]['outline'])
        self.assertLess(np.abs(shore[:, 1] - [70, 75, 90, 160, 160]).max(), 8)
        self.assertTrue((self.work / 'review/match-1.jpg').exists())

    def test_bends_given_on_the_site(self):
        w = Path(self.temp.name) / 'bends'
        (w / 'pictures').mkdir(parents=True)
        cv2.imwrite(str(w / 'pictures/plan.png'), drawing())
        plan = {k: v for k, v in self.book['plans'][0].items()} | {'bendsAt': [[200, 40]], 'place': {'tee': [0, 0], 'toGreenDeg': 90}}
        (w / 'pictures.json').write_text(json.dumps({'name': 'Bent', 'plans': [plan]}))
        run('trace-plan', '--work', w)
        tee, bend, green = np.array(json.loads((w / 'design.json').read_text())['holes'][0]['route'])
        self.assertLess(np.hypot(*(bend - [200, 40])), .5)
        self.assertLess(abs(green[1]), .5)                # still due east of the tee
        self.assertAlmostEqual(np.hypot(*(bend - tee)) + np.hypot(*(green - bend)), 350, delta=1)

    def test_example_still_matches_its_pictures(self):
        w = Path(self.temp.name) / 'example'
        shutil.copytree(ROOT / 'examples/pacific-headlands', w)
        for step in ('make-land', 'build-design', 'match-view'):
            said = run(step, '--work', w)
        for n, view in json.loads((w / 'match.json').read_text()).items():
            self.assertLess(np.median([p['pixelsOff'] for p in view['points']]) / 1448, .04, f'view {n}')
        self.assertEqual(said.count('framing tree: '), 4)                          # none is left without a place
        found = json.loads((w / 'match.json').read_text())
        self.assertTrue(all(8 < v['sea']['windMps'] < 20 for v in found.values()))    # whitecaps in the art: a strong breeze to a gale
        course = json.loads((w / 'course.json').read_text())
        F = course['features']
        self.assertGreater(course['environment']['sea']['value']['waveHeightM'], 1)
        self.assertGreater(max(f['heightM'] for f in F['cliffs']), 8)
        scrub = [Polygon(f['outline'], f.get('inner', [])) for f in F['scrub']]
        self.assertGreater(sum(p.area for p in scrub), 10000)
        self.assertTrue(all(p.is_valid for p in scrub))
        for f in F['tees'] + F['greens'] + F['fairways'] + F['bunkers']:
            golf = Polygon(f['outline']).buffer(0)
            self.assertFalse(any(p.intersection(golf).area > .1 for p in scrub), f['id'])

    def ground(self):
        sys.path.insert(0, str(IMPORT))
        from course_lib import Terrain, Work
        t = Terrain(Work(self.work))
        return lambda x, z: float(t.at(x, z))

    def test_checks_and_export(self):
        self.assertIn('par 4', run('check-design', '--work', self.work))
        run('check-course', '--work', self.work, folder=IMPORT)
        out = Path(self.temp.name) / 'out'
        run('export-course', '--work', self.work, '--out', out, folder=IMPORT)
        made = json.loads((out / 'course.json').read_text())
        self.assertEqual(made['kind'], 'designed')
        self.assertIsNone(made['frame']['crs'])
        self.assertIn('plan.png', (out / 'SOURCES.md').read_text())
        self.assertNotIn('OpenStreetMap', (out / 'SOURCES.md').read_text())
        green = json.loads((out / 'layers/greens.geojson').read_text())['features'][0]['geometry']['coordinates'][0]
        self.assertAlmostEqual(np.mean(green, 0)[0], 350, delta=4)


if __name__ == '__main__':
    unittest.main()
