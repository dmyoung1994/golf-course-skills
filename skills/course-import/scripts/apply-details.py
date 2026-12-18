"""Step 9: add what only photographs and club sources can tell, each with its evidence.

  apply-details.py --work WORK --details details.json

  {"environment": {"fairwayTurf": {"value": "bermudagrass", "evidence": "https://...", "confidence": "observed"},
                   "trees": {"value": [{"species": "Pinus taeda", "share": 0.8, "shape": "conical"}], "evidence": "...", "confidence": "inferred"}},
   "features": {"osm-way-123": {"depthM": 1.8, "face": "grass", "evidence": "https://...", "confidence": "observed"}},
   "holes": {"12": {"name": "Golden Bell", "evidence": "https://...", "confidence": "observed"}}}

confidence is measured, observed or inferred. Entries without evidence are refused, so a guess
cannot pass as a fact later. Any key is allowed; see references/photographs.md for the usual ones.
Keep details.json: after build-course.py --rebuild, run this again.
"""
import argparse

from course_lib import AREAS, LINES, Work, read

GEOMETRY = {'id', 'outline', 'inner', 'line', 'route', 'mapped', 'number'}
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--details', required=True)
a = ap.parse_args()
work = Work(a.work)
course, details = work.course, read(a.details)
wrong = [f'unknown section "{k}"' for k in details if k not in ('environment', 'features', 'holes')]
features = {f['id']: f for k in (*AREAS, *LINES) for f in course['features'][k]} | {b['id']: b for b in course['buildings']}
holes = {str(h['number']): h for h in course['holes']}


def checked(where, entry):
    if not entry.get('evidence'):
        wrong.append(f'{where}: no evidence')
    if entry.get('confidence') not in ('measured', 'observed', 'inferred'):
        wrong.append(f'{where}: confidence must be measured, observed or inferred')
    if GEOMETRY & entry.keys():
        wrong.append(f'{where}: geometry is not a detail ({", ".join(GEOMETRY & entry.keys())})')
    return entry


changes = []
for name, entry in details.get('environment', {}).items():
    if 'value' not in entry:
        wrong.append(f'environment {name}: no value')
    course.setdefault('environment', {})[name] = checked(f'environment {name}', entry)
for section, items in (('features', features), ('holes', holes)):
    for key, entry in details.get(section, {}).items():
        checked(f'{section} {key}', entry)
        if key not in items:
            wrong.append(f'{section} {key}: not in this course')
            continue
        note = {'evidence': entry.get('evidence'), 'confidence': entry.get('confidence')}
        changes.append((items[key], {k: v for k, v in entry.items() if k not in note}, note))
if wrong:
    raise SystemExit('Nothing applied:\n  ' + '\n  '.join(wrong))
for item, values, note in changes:
    item.update(values)
    item.setdefault('details', {}).update({k: note for k in values})
    if 'depthM' in values:
        item['depthStatus'] = note['confidence']
work.save(course)
print(len(details.get('environment', {})), 'environment entries,', len(changes), 'features and holes')
