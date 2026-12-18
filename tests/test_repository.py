"""Links resolve, skill headers are valid, every script starts, and the example building builds."""
import json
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


if __name__ == '__main__':
    unittest.main()
