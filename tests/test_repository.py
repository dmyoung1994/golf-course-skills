"""Links resolve, skill headers are valid, every script starts, and the example building builds."""
import json
import random
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Repository(unittest.TestCase):
    def test_links(self):
        for page in ROOT.rglob('*.md'):
            for target in re.findall(r'\]\(([^)#]+)[^)]*\)', page.read_text(encoding='utf-8')):
                if '://' not in target:
                    self.assertTrue((page.parent / target).exists(), f'{page.name}: {target}')

    def test_skill_headers(self):
        for page in ROOT.glob('skills/*/SKILL.md'):
            head = page.read_text(encoding='utf-8').split('---')[1]
            self.assertIn(f'name: {page.parent.name}\n', head)
            self.assertLessEqual(len(head.split('description: ')[1].strip()), 1024)

    def test_commands_in_the_guides_exist(self):
        for page in ROOT.glob('skills/*/SKILL.md'):
            for script, rest in re.findall(r'python ([\w-]+\.py)([^\n`]*(?:\\\n[^\n`]*)*)', page.read_text(encoding='utf-8')):
                source = (page.parent / 'scripts' / script).read_text(encoding='utf-8')
                for option in re.findall(r'--[a-z-]+', rest.split('#')[0]):
                    self.assertIn(option, source, f'{script} {option}')

    def test_every_script_explains_itself(self):
        scripts = [s for s in ROOT.glob('skills/*/scripts/*.py') if '-' in s.name]
        with ThreadPoolExecutor(6) as pool:
            for s, done in zip(scripts, pool.map(lambda s: subprocess.run([sys.executable, s, '--help'], capture_output=True, text=True), scripts)):
                self.assertEqual(done.returncode, 0, f'{s.name}: {done.stderr}')

    def test_requirements_agree(self):
        self.assertEqual(len({(p / 'requirements.txt').read_text() for p in (ROOT, *ROOT.glob('skills/*'))}), 1)

    def test_example_buildings_build(self):
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
            def build(spec):
                out = Path(folder) / (spec.name + '.glb')
                subprocess.run([sys.executable, ROOT / 'skills/clubhouse-builder/scripts/build-building.py', spec, '--out', out], check=True, capture_output=True)
                return spec, out.read_bytes()
            for spec, data in pool.map(build, ROOT.glob('examples/*/*.building.json')):
                extras = json.loads(data[20:20 + int.from_bytes(data[12:16], 'little')])['asset']['extras']
                self.assertEqual(extras['placement']['osmWay'], json.loads(spec.read_text())['placement']['osmWay'])

    def test_a_known_roof_is_read_and_scored(self):
        """A 20 x 12 m gable: eave 4 m, ridge 9 m, with gaps in the lidar as real ones have."""
        random.seed(3)
        heights = [[None if abs(v) > 6 or abs(u) > 10 or random.random() < .25 else round(50 + 4 + 5 * (1 - abs(v) / 6) + random.gauss(0, .04), 2)
                    for u in (-13 + .5 * i + .25 for i in range(52))] for v in (-9 + .5 * j + .25 for j in range(36))]
        survey = {'format': 'roof-survey/1', 'osmWay': '1', 'centre': [0, 0], 'angleDeg': 0, 'groundMedianM': 50, 'cellM': .5, 'minU': -13, 'minV': -9, 'heightsM': heights}
        note = {'evidence': 'test', 'confidence': 'measured'}
        spec = {'format': 'golf-building/1', 'id': 'barn', 'name': 'Barn', 'placement': {'osmWay': '1', 'centre': [0, 0], 'angleDeg': 0, 'datumM': 50, 'crs': None},
                'replaces': [], 'sources': [], 'defaults': {'wall': 'wall', 'trim': 'wall', 'roof': 'roof', 'deck': 'roof', 'shutter': 'wall', 'foot': -.5},
                'materials': {k: {'color': [.6, .6, .6], 'surface': 'plain', 'roughness': .9} for k in ('wall', 'roof', 'glass', 'muntin', 'porch')},
                'volumes': [{'id': 'barn', 'rect': [-10, -6, 10, 6], 'eave': 4, 'roof': {'overhang': 0, 'profile': [[6, 9]], 'sides': {'e': 0, 'w': 0}}, **note}],
                'dormers': [{'on': 'barn', 'side': 'n', 'at': [0], 'w': 1.5, 'front': -5, 'depth': 2, 'base': 4.5, 'top': 5.6, 'peak': 6.2, 'window': False, **note}]}
        scripts = ROOT / 'skills/clubhouse-builder/scripts'
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'survey.json').write_text(json.dumps(survey))
            (folder / 'barn.json').write_text(json.dumps(spec))
            told = subprocess.run([sys.executable, scripts / 'read-roof.py', folder / 'survey.json'], check=True, capture_output=True, text=True).stdout
            planes = re.findall(r'plane \d+ +faces ([+-]v) +([\d.]+) deg', told)
            self.assertEqual(sorted(f for f, _ in planes), ['+v', '-v'], told)
            for _, slope in planes:
                self.assertAlmostEqual(float(slope), 39.8, delta=1)
            subprocess.run([sys.executable, scripts / 'build-building.py', folder / 'barn.json', '--out', folder / 'barn.glb', '--survey', folder / 'survey.json',
                            '--report', folder, '--views', folder / 'views.png'], check=True, capture_output=True)
            fit = json.loads((folder / 'fit.json').read_text())
            self.assertGreater(fit['coverage'], .98)
            self.assertGreater(fit['sameCellWithin30cm'], .9)
            self.assertNotIn(b'"glass"', (folder / 'barn.glb').read_bytes())
            self.assertTrue((folder / 'views.png').exists())


if __name__ == '__main__':
    unittest.main()
