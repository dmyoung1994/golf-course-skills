"""Step 6: does it play? Tests the golf, the way check-course.py tests the data.

  check-design.py --work WORK [--hole 7]

For each hole: carries over water and to each bunker from every tee, what the player can see,
how steep the landing areas are, how much of the green can take a pin. For the course: holes
that crowd each other, long walks, and sameness. PROBLEM must be fixed or explained to the user;
LOOK may well be what you meant. Writes check-design.json.
"""
import argparse
import math
from collections import Counter

import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from design_lib import Design, Line, write
from course_lib import Terrain, polygon_of

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--work', required=True)
ap.add_argument('--hole', type=int)
a = ap.parse_args()
work = Design(a.work)
c, D, t = work.course, work.design, Terrain(work)
F, holes = c['features'], c['holes']
problems, looks = [], []
# Carry and total of a full tee shot, metres. Override with "players" in design.json, one per tee, longest first.
PLAYERS = D.get('players', [{'carryM': 240, 'totalM': 262}, {'carryM': 200, 'totalM': 220}, {'carryM': 130, 'totalM': 150}])
lines = {h['number']: Line(h['route']) for h in holes}
wet = unary_union([polygon_of(f) for f in F['water']] + [LineString(f['line']).buffer(f['widthM'] / 2) for f in F['streams']]) if F['water'] or F['streams'] else None
tops = np.array([[q['x'], q['z'], q['crownRadiusM'], q['groundM'] + q['heightM']] for q in c['trees']]).reshape(-1, 4)


def sees(p, q, up=1.6, lift=.3):
    """Is the spot q in view from eye height at p? Counts the ground only."""
    s = np.linspace(0, 1, 80)[1:-3]
    z0, z1 = float(t.at(*p)) + up, float(t.at(*q)) + lift
    return bool((t.at(p[0] + (q[0] - p[0]) * s, p[1] + (q[1] - p[1]) * s) < z0 + (z1 - z0) * s + .05).all())


def carries(line, start, shape):
    """Where a line of play runs into something: distances from `start` to its near and far edge."""
    play = LineString([line.at(s) for s in np.arange(start, line.length, 2)])
    hit = play.intersection(shape)
    if hit.is_empty:
        return []
    parts = [g for g in getattr(hit, 'geoms', [hit]) if g.geom_type == 'LineString']
    out = sorted((play.project(Point(g.coords[0])), play.project(Point(g.coords[-1]))) for g in parts)
    return [tuple(sorted(p)) for p in out]


report = []
for h in holes:
    n, line, par = h['number'], lines[h['number']], h['par']
    if a.hole and n != a.hole:
        continue
    say = lambda what, where=looks: where.append(f'hole {n}: {what}')
    g = next(f for f in F['greens'] if f['hole'] == n)
    tees = sorted((f for f in F['tees'] if f['hole'] == n), key=lambda f: -f['toGreenM'])
    spots = [np.mean(f['outline'], 0) for f in tees]
    at = [line.locate(*p)[0] for p in spots]
    row = {'hole': n, 'par': par, 'lengthM': h['lengthM'], 'tees': [round(f['toGreenM']) for f in tees], 'climbM': round(h['route'][-1][2] - h['route'][0][2], 1), 'bunkers': []}
    if par == 3 and h['lengthM'] > 235 or par == 4 and not 230 <= h['lengthM'] <= 475 or par == 5 and not 430 <= h['lengthM'] <= 600:
        say(f"{h['lengthM']:.0f} m is unusual for a par {par}")
    fair = [polygon_of(f) for f in F['fairways'] if f['hole'] == n]
    short = unary_union(fair) if fair else None
    for f in tees:
        if wet is not None and polygon_of(f).distance(wet) < 3:
            say(f"{f['name']} tee stands at the water's edge", problems)
    # Water: a forced carry must be within reach from that tee.
    for k, (s, f) in enumerate(zip(at, tees)):
        who = PLAYERS[min(k, len(PLAYERS) - 1)]
        for near, far in carries(line, s, wet) if wet is not None else []:
            row.setdefault('water', []).append([f['name'], round(near), round(far)])
            reach = who['carryM'] if par > 3 or f['toGreenM'] > who['carryM'] else f['toGreenM'] + 10
            if far - near < 4:
                continue
            if near < who['totalM'] and far > reach and near < 60:
                say(f"{f['name']} tee: water from {near:.0f} to {far:.0f} m is beyond a {who['carryM']} m carry, with no room to lay up", problems)
            elif who['carryM'] - 25 < far and near < who['totalM'] + 5:
                say(f"{f['name']} tee: a full drive ({who['carryM']}-{who['totalM']} m) on the line of play meets water at {near:.0f}-{far:.0f} m")
    if wet is not None and tees and any(far - near > 4 and far > 100 for near, far in carries(line, at[-1], wet)):
        say(f"the {tees[-1]['name']} tee, the shortest, still has to carry water for over 100 m: give short hitters a tee nearer, or a way round")
    # Where the shots land.
    if par > 3:
        s, who = at[0], PLAYERS[0]
        mown = [polygon_of(f) for f in F['fairways'] if f['hole'] == n]
        land = []
        for d in np.arange(who['carryM'] - 15, who['totalM'] + 10, 8):
            on = [o for o in range(-60, 61, 4) if any(q.contains(Point(line.at(s + d, o))) for q in mown)]    # the fairway may lie beside the line
            land += [line.at(s + d, (np.mean(on) if on else 0) + o) for o in (-12, -6, 0, 6, 12)]
        z = np.array([float(t.at(*p)) for p in land]).reshape(-1, 5)
        across = float(np.median(np.abs(z[:, -1] - z[:, 0]))) / 24
        row['landingSlope'] = round(across, 3)
        if across > .09:
            say(f'the landing area tilts {across:.0%} across the line: balls will run off it', problems if across > .2 else looks)
        spot = line.at(s + who['carryM'])
        if not sees(spots[0], spot, lift=1.0):
            say('blind tee shot: the landing area is hidden from the back tee')
        if short is not None:
            width = LineString([line.at(s + who['carryM'], -60), line.at(s + who['carryM'], 60)]).intersection(short).length
            row['fairwayAtDriveM'] = round(width)
            if width < 22:
                say(f'the fairway is {width:.0f} m wide where a back-tee drive lands')
        else:
            say('a par 4 or 5 with no fairway', problems)
        last = line.at(max(line.length - 150, at[0] + who['totalM'] * .9) if line.length - at[0] - who['totalM'] > 60 else line.length - 80)
    else:
        last = spots[0]
    row['greenVisible'] = sees(last, g['pin'][:2], lift=.9)
    if not row['greenVisible']:
        say('the flag is hidden from the approach' if par > 3 else 'the flag is hidden from the back tee', looks if par > 3 else problems)
    # Trees in the way of the opening shot.
    if len(tops):
        e = line.at(min(line.length, at[0] + 170))
        way = LineString([spots[0], e])
        near = tops[[way.distance(Point(p[0], p[1])) < p[2] + 1 for p in tops]] if len(tops) < 4000 else np.array([p for p in tops[np.hypot(tops[:, 0] - spots[0][0], tops[:, 1] - spots[0][1]) < 190] if way.distance(Point(p[0], p[1])) < p[2] + 1]).reshape(-1, 4)
        if len(near):
            say(f'{len(near)} trees stand in the opening shot from the back tee', problems)
    # Bunkers: where they are for each player, and whether they ask anything.
    for f in [f for f in F['bunkers'] if f['hole'] == n]:
        s = polygon_of(f)
        u = [line.locate(*p) for p in f['outline']]
        front, rear, side = min(p[0] for p in u), max(p[0] for p in u), min((p[1] for p in u), key=abs)
        to_green, to_short = s.distance(polygon_of(g)), s.distance(short) if short is not None else 999
        from_tees = [f'{front - q:.0f}-{rear - q:.0f}' for q in at if front > q]
        row['bunkers'].append({'id': f['id'], 'carryM': from_tees, 'sideM': round(side), 'toGreenM': round(to_green, 1), 'toFairwayM': round(to_short, 1)})
        drive = any(front - q < w['totalM'] + 15 and rear - q > w['carryM'] - 45 for q, w in zip(at, PLAYERS))
        if front - at[0] < 60:
            say(f"{f['id']} is {front - at[0]:.0f} m off the back tee: nobody plays into it")
        elif to_green > 25 and to_short > 14:
            say(f"{f['id']} is {min(to_green, to_short):.0f} m from anything mown: move it into play or drop it")
        elif par == 4 and to_green > 35 and not drive and line.length - rear > 130:
            say(f"{f['id']} is out of every tee's driving range and short of any second shot")
        if not f.get('why'):
            row['bunkers'][-1]['why'] = None
    silent = [b['id'] for b in row['bunkers'] if 'why' in b]
    if silent:
        say(f'{len(silent)} bunkers give no "why"')
    # The green.
    row['green'] = {'areaM2': g['areaM2'], 'pins': len(g['pins']), 'pinnableShare': g['pinnableShare']}
    if len(g['pins']) < 4 or g['pinnableShare'] < .2:
        say(f"only {len(g['pins'])} pins and {g['pinnableShare']:.0%} of the green is quiet enough for one", problems if len(g['pins']) < 2 else looks)
    if not 280 <= g['areaM2'] <= 1400:
        say(f"the green is {g['areaM2']:.0f} m2")
    s = polygon_of(g)
    x, z = s.exterior.coords.xy
    x0, z0, x1, z1 = s.bounds
    X, Z = np.meshgrid(np.arange(x0, x1, 1), np.arange(z0, z1, 1))
    inside = np.array([[s.contains(Point(p, q)) for p, q in zip(r1, r2)] for r1, r2 in zip(X, Z)])
    G = t.at(X, Z)
    edge = float(t.at(np.array(x), np.array(z)).min())
    if inside.any() and edge - float(G[inside].min()) > .06:
        say(f'water would stand on the green, {edge - float(G[inside].min()):.2f} m deep: open a way off it', problems)
    report.append(row)

if not a.hole:
    for i, p in enumerate(holes):
        for q in holes[i + 1:]:
            A, B = lines[p['number']].shape, lines[q['number']].shape
            gap = A.distance(B)
            if A.crosses(B):
                problems.append(f"holes {p['number']} and {q['number']} cross")
            elif gap < 45 and q['number'] - p['number'] > 1:
                problems.append(f"holes {p['number']} and {q['number']} come within {gap:.0f} m: someone gets hit")
    for p, q in zip(holes, holes[1:]):
        walk = math.dist(p['route'][-1][:2], q['route'][0][:2])
        if walk > 160 and not (len(holes) == 18 and p['number'] == 9):
            looks.append(f"{walk:.0f} m walk from green {p['number']} to tee {q['number']}")
    for p in holes:                                       # a tee or green in another hole's landing area
        for q in holes:
            if p is q or q['par'] == 3:
                continue
            spot = Point(lines[q['number']].at(PLAYERS[0]['carryM']))
            for what, xy in (('tee', p['route'][0]), ('green', p['route'][-1])):
                if spot.distance(Point(xy[:2])) < 48:
                    problems.append(f"the {what} of hole {p['number']} is in the landing area of hole {q['number']}")
    for k in ('bunkers', 'water'):
        for f in F[k]:
            s = polygon_of(f)
            for g in F['greens']:
                if s.intersection(polygon_of(g)).area > 2:
                    problems.append(f"{f['id']} lies on the green of hole {g['hole']}")
    way = [round(math.degrees(math.atan2(h['route'][-1][0] - h['route'][0][0], h['route'][0][1] - h['route'][-1][1])) % 360 / 45) % 8 for h in holes]
    if len(holes) >= 9 and len(set(way)) < 5:
        looks.append(f'the holes run in only {len(set(way))} directions: the wind will ask the same question all day')
    pars = [h['par'] for h in holes]
    if any(x == y == 3 for x, y in zip(pars, pars[1:])):
        looks.append('two par 3s in a row')
    forms = Counter((h.get('green', {}).get('shape', 'oval'), tuple(sorted(k['kind'] for k in h.get('green', {}).get('contours', [])))) for h in D['holes'])
    (form, times) = forms.most_common(1)[0]
    if len(holes) >= 9 and times > len(holes) / 3:
        looks.append(f"{times} greens share one form ({form[0]}, {', '.join(form[1]) or 'plain tilt'})")
    ideas = Counter(h.get('idea') for h in D['holes'])
    if ideas.get(None):
        looks.append(f"{ideas[None]} holes have no \"idea\": say in one line what each asks of the player")
    threes = [h['lengthM'] for h in holes if h['par'] == 3]
    if len(threes) > 2 and max(threes) - min(threes) < 40:
        looks.append('the par 3s are all about the same length')

for r in report:
    print(f"{r['hole']:2d}  par {r['par']}  {r['lengthM']:4.0f} m  tees {'/'.join(map(str, r['tees']))}  {r['climbM']:+.0f} m  "
          + (f"fairway {r.get('fairwayAtDriveM', '-')} m at the drive, slope {r['landingSlope']:.0%}  " if 'landingSlope' in r else '') + f"green {r['green']['areaM2']:.0f} m2, {r['green']['pins']} pins")
    if a.hole:
        for b in r['bunkers']:
            print(f"      {b['id']}: {', '.join(b['carryM'])} m from the tees, {b['sideM']:+d} m off line, {b['toGreenM']:.0f} m from the green, {b['toFairwayM']:.0f} m from the fairway")
        for w in r.get('water', []):
            print(f'      water from the {w[0]} tee: {w[1]}-{w[2]} m')
write(work.dir / 'check-design.json', {'problems': problems, 'looks': looks, 'holes': report})
print('No problems.' if not problems else 'PROBLEM  ' + '\nPROBLEM  '.join(problems))
if looks:
    print('LOOK     ' + '\nLOOK     '.join(looks))
raise SystemExit(1 if problems else 0)
