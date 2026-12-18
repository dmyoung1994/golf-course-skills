#!/usr/bin/env python3
"""Build one real building from a measured description, as a plain GLB.

The description (golf-building/1) is data, not code: parts in metres in the
building's own frame, each with the evidence behind it. See
references/spec-format.md.

  python build-building.py SPEC.json --out WORK/models/NAME.glb \
      [--survey WORK/buildings/NAME/survey/survey.json --report WORK/buildings/NAME/fit]

The GLB is y-up in metres: x = u, z = v, y = height above the spec's datum, one
primitive per material, no textures. Each material's extras.surface says what it is
(siding, shingle, glass, ...) and TEXCOORD_0 is in metres (window lites on glass), so
an engine can shade it its own way. _SKY is the share of sky light reaching each vertex
(baked: how dark it is under the porches). `placement` in the GLB's asset.extras puts it on
the site.

--survey scores the model's roof against the lidar roof it was read from and draws
where they differ (fit.png: red = model too high, blue = too low).
"""
import argparse
import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

SIDES = {"n": (0, -1), "s": (0, 1), "e": (1, 0), "w": (-1, 0)}       # outward, in u, v
SURFACES = {"siding", "batten", "masonry", "plain", "shingle", "tile", "metal", "membrane", "glass", "muntin", "stripe", "paving"}


class Mesh:
    def __init__(self, materials):
        self.materials, self.parts = materials, defaultdict(list)

    def tri(self, material, points, uv, out):
        if material not in self.materials:
            raise SystemExit(f"material {material!r} is not in the spec's materials")
        a, b, c = (np.asarray(p, float) for p in points)
        n = np.cross(b - a, c - a)
        size = np.linalg.norm(n)
        if size < 1e-7:
            return
        n /= size
        if np.dot(n, out) < 0:
            b, c, uv, n = c, b, [uv[0], uv[2], uv[1]], -n
        for p, t in zip((a, b, c), uv):
            self.parts[material].append((*p, *n, *t))

    def quad(self, material, p, uv, out):
        self.tri(material, (p[0], p[1], p[2]), (uv[0], uv[1], uv[2]), out)
        self.tri(material, (p[0], p[2], p[3]), (uv[0], uv[2], uv[3]), out)

    def wall(self, material, u0, v0, u1, v1, y0, y1, out):
        """A vertical rectangle; uv in metres along and above the datum."""
        length = math.hypot(u1 - u0, v1 - v0)
        start = u0 if abs(u1 - u0) > abs(v1 - v0) else v0
        sign = 1 if (u1 - u0) + (v1 - v0) >= 0 else -1
        ends = (start, start + sign * length)
        if length > 1 and y1 - y0 > 1 and self.materials.get(material, {}).get("surface") in ("siding", "batten", "masonry"):
            nx, ny = math.ceil(length / 1.6), math.ceil((y1 - y0) / 1.2)      # fine enough to carry occlusion
            at = lambda i, j: ((u0 + (u1 - u0) * i / nx, y0 + (y1 - y0) * j / ny, v0 + (v1 - v0) * i / nx), (start + sign * length * i / nx, y0 + (y1 - y0) * j / ny))
            for i in range(nx):
                for j in range(ny):
                    corners = [at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)]
                    self.quad(material, [c[0] for c in corners], [c[1] for c in corners], (out[0], 0, out[1]))
            return
        self.quad(material, [(u0, y0, v0), (u1, y0, v1), (u1, y1, v1), (u0, y1, v0)],
                  [(ends[0], y0), (ends[1], y0), (ends[1], y1), (ends[0], y1)], (out[0], 0, out[1]))

    def level(self, material, rect, y, up=True):
        u0, v0, u1, v1 = rect
        self.quad(material, [(u0, y, v0), (u1, y, v0), (u1, y, v1), (u0, y, v1)],
                  [(u0, v0), (u1, v0), (u1, v1), (u0, v1)], (0, 1 if up else -1, 0))

    def box(self, material, rect, y0, y1, top=None, bottom=False):
        u0, v0, u1, v1 = rect
        self.wall(material, u0, v0, u1, v0, y0, y1, SIDES["n"])
        self.wall(material, u0, v1, u1, v1, y0, y1, SIDES["s"])
        self.wall(material, u0, v0, u0, v1, y0, y1, SIDES["w"])
        self.wall(material, u1, v0, u1, v1, y0, y1, SIDES["e"])
        self.level(top or material, rect, y1)
        if bottom:
            self.level(material, rect, y0, up=False)


def grow(rect, d, sides=None):
    s = {k: 1 for k in SIDES} | (sides or {})
    return [rect[0] - d * s["w"], rect[1] - d * s["n"], rect[2] + d * s["e"], rect[3] + d * s["s"]]


def roof(mesh, volume, spec):
    """Rings of slope inward from the eave. `profile` is [[metres in from the wall, height], ...];
    sides set to 0 stay vertical (a gable end, or a wall the roof dies into)."""
    r, rect, eave = volume["roof"], volume["rect"], volume["eave"]
    sides = {k: 1 for k in SIDES} | r.get("sides", {})
    over, material = r.get("overhang", .4), r.get("material", spec["defaults"]["roof"])
    trim, deck = r.get("trim", spec["defaults"]["trim"]), r.get("deckMaterial", spec["defaults"].get("deck", "membrane"))
    profile = r.get("profile")
    if not profile:                                             # flat: a parapet round a deck
        top, y = eave, eave - r.get("parapet", .3)
        mesh.box(trim, grow(rect, .08), top - .22, top, bottom=True) if r.get("cornice", True) else None
        inner = grow(rect, -.2)
        for k, (a, b, c, d) in {"n": (0, 1, 2, 1), "s": (0, 3, 2, 3), "w": (0, 1, 0, 3), "e": (2, 1, 2, 3)}.items():
            mesh.wall(trim, inner[a], inner[b], inner[c], inner[d], y, top, [-q for q in SIDES[k]])
        mesh.level(deck, inner, y)
        return y
    first = profile[0]
    rise = (first[1] - eave) / max(first[0], 1e-6)
    rings = [(grow(rect, over, sides), r.get("edge", eave - over * rise))]        # edge: a flatter run over a porch
    for inset, height in profile:
        ring = grow(rect, -inset, sides)
        if ring[0] > ring[2]:
            ring[0] = ring[2] = (ring[0] + ring[2]) / 2
        if ring[1] > ring[3]:
            ring[1] = ring[3] = (ring[1] + ring[3]) / 2
        rings.append((ring, height))
    wall = volume.get("wall", spec["defaults"]["wall"]) or trim
    rake = {k: r.get("rake", 0) * (sides[k] == 0) for k in SIDES}               # how far the slopes run past a gable end
    wide = lambda q: [q[0] - rake["w"], q[1] - rake["n"], q[2] + rake["e"], q[3] + rake["s"]]
    up = 0.0
    for (a, ya), (b, yb) in zip(rings, rings[1:]):
        corners = lambda q, y: {"nw": (q[0], y, q[1]), "ne": (q[2], y, q[1]), "se": (q[2], y, q[3]), "sw": (q[0], y, q[3])}
        lo, hi = corners(a, ya), corners(b, yb)
        lo2, hi2 = corners(wide(a), ya), corners(wide(b), yb)
        run = max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]), abs(a[3] - b[3]))
        slope = math.hypot(run, yb - ya)
        for side, (p, q) in {"n": ("nw", "ne"), "s": ("sw", "se"), "e": ("ne", "se"), "w": ("nw", "sw")}.items():
            axis = 0 if side in "ns" else 2
            points = [lo[p], lo[q], hi[q], hi[p]]
            if sides[side]:
                points = [lo2[p], lo2[q], hi2[q], hi2[p]]
                ends = (p[1], q[1]) if side in "ns" else (p[0], q[0])
                for end, (i, j) in zip(ends, ((0, 3), (1, 2))):
                    if rake[end]:                               # the sloping board at the gable's edge
                        e, f = points[i], points[j]
                        low = lambda t: (t[0], t[1] - .2, t[2])
                        mesh.quad(trim, [low(e), low(f), f, e], [(0, 0), (1, 0), (1, .2), (0, .2)], (SIDES[end][0], 0, SIDES[end][1]))
                uv = [(points[0][axis], up), (points[1][axis], up), (points[2][axis], up + slope), (points[3][axis], up + slope)]
                mesh.quad(material, points, uv, (SIDES[side][0], 1.5, SIDES[side][1]))
            else:
                uv = [(k[axis], k[1]) for k in points]
                mesh.quad(wall, points, uv, (SIDES[side][0], 0, SIDES[side][1]))
        up += slope
    edge, y = rings[0]
    for side, (a, b, c, d) in {"n": (0, 1, 2, 1), "s": (0, 3, 2, 3), "w": (0, 1, 0, 3), "e": (2, 1, 2, 3)}.items():
        if sides[side]:                                         # fascia board
            mesh.wall(trim, edge[a], edge[b], edge[c], edge[d], y - r.get("fascia", .24), y, SIDES[side])
    if over > 0:
        mesh.level(r.get("soffit", trim), edge, y - r.get("fascia", .24), up=False)
    last, top = rings[-1]
    if last[2] - last[0] > .01 and last[3] - last[1] > .01:
        well = r.get("well", top)
        if well < top - .01:
            for side, (a, b, c, d) in {"n": (0, 1, 2, 1), "s": (0, 3, 2, 3), "w": (0, 1, 0, 3), "e": (2, 1, 2, 3)}.items():
                mesh.wall(deck, last[a], last[b], last[c], last[d], well, top, [-q for q in SIDES[side]])
        mesh.level(deck, last, well)
    return top


def post(mesh, u, v, y0, y1, size, material, caps=True):
    h = size / 2
    mesh.box(material, [u - h, v - h, u + h, v + h], y0, y1)
    if caps:
        for a, b in ((y0, y0 + .16), (y1 - .3, y1 - .2), (y1 - .12, y1)):
            mesh.box(material, [u - h - .035, v - h - .035, u + h + .035, v + h + .035], a, b, bottom=True)


def rail(mesh, a, b, y, height, material, spacing=.14):
    """Top and bottom rails with square balusters between two points on the same side."""
    along = 0 if abs(b[0] - a[0]) > abs(b[1] - a[1]) else 1
    lo, hi, other = min(a[along], b[along]), max(a[along], b[along]), a[1 - along]
    rect = lambda s, e, w: [s, other - w, e, other + w] if along == 0 else [other - w, s, other + w, e]
    mesh.box(material, rect(lo, hi, .045), y + height - .07, y + height, bottom=True)
    mesh.box(material, rect(lo, hi, .03), y + .08, y + .14, bottom=True)
    n = max(1, round((hi - lo) / spacing))
    for i in range(n):
        s = lo + (i + .5) * (hi - lo) / n
        u0, v0, u1, v1 = rect(s - .018, s + .018, .018)
        for side, q in {"n": (u0, v0, u1, v0), "s": (u0, v1, u1, v1), "w": (u0, v0, u0, v1), "e": (u1, v0, u1, v1)}.items():
            mesh.wall(material, *q, y + .14, y + height - .07, SIDES[side])


def spread(lo, hi, count):
    return [lo + (hi - lo) * i / (count - 1) for i in range(count)] if count > 1 else [(lo + hi) / 2]


def gallery(mesh, g, spec):
    """A porch of posts round some or all sides of a block, with its upper floors and railings."""
    inner, outer, trim = g["inner"], g["outer"], g.get("material", spec["defaults"]["trim"])
    size, top, foot = g.get("post", .3), g["top"], g.get("foot", 0)
    lines = {"n": ((outer[0], outer[1]), (outer[2], outer[1])), "s": ((outer[0], outer[3]), (outer[2], outer[3])),
             "w": ((outer[0], outer[1]), (outer[0], outer[3])), "e": ((outer[2], outer[1]), (outer[2], outer[3]))}
    slabs = {"n": [outer[0], outer[1], outer[2], inner[1]], "s": [outer[0], inner[3], outer[2], outer[3]],
             "w": [outer[0], inner[1], inner[0], inner[3]], "e": [inner[2], inner[1], outer[2], inner[3]]}
    done = set()
    for side in g["sides"]:
        (u0, v0), (u1, v1) = lines[side]
        count = g["posts"][side]
        spots = list(zip(spread(u0, u1, count), spread(v0, v1, count)))
        for u, v in spots:
            if (round(u, 2), round(v, 2)) not in done:
                done.add((round(u, 2), round(v, 2)))
                post(mesh, u, v, foot, top, size, trim)
        h = size * .42                                          # the beam the roof sits on
        mesh.box(trim, [min(u0, u1) - h, min(v0, v1) - h, max(u0, u1) + h, max(v0, v1) + h], top, top + g.get("beam", .3), bottom=True)
        for floor in g["floors"]:
            y, thick = floor["height"], floor.get("thick", .28)
            outward = size * .5
            mesh.box(floor.get("material", trim), grow(slabs[side], outward, {k: int(k == side) for k in SIDES}), y - thick, y,
                     top=floor.get("top", "porch"), bottom=True)
            if floor.get("rail"):
                for a, b in zip(spots, spots[1:]):
                    d = np.sign(np.subtract(b, a)) * size / 2
                    if not any(math.hypot(m[0] - (a[0] + b[0]) / 2, m[1] - (a[1] + b[1]) / 2) < 1 for m in floor.get("gaps", [])):
                        rail(mesh, np.add(a, d), np.subtract(b, d), y, floor["rail"], trim)


def opening(mesh, plane, side, centre, o, spec):
    """A window or door: glass, frame, sash bars, shutters, sitting on the wall plane."""
    out, w, h, y = SIDES[side], o["w"], o["h"], o["sill"]
    trim, lites = o.get("trim", spec["defaults"]["trim"]), o.get("lites", [2, 4])
    at = lambda s, d: (s, plane + out[1] * d) if out[1] else (plane + out[0] * d, s)

    def panel(material, s0, s1, y0, y1, d, uv=None):
        (a, b), (c, e) = at(s0, d), at(s1, d)
        mesh.quad(material, [(a, y0, b), (c, y0, e), (c, y1, e), (a, y1, b)],
                  uv or [(s0, y0), (s1, y0), (s1, y1), (s0, y1)], (out[0], 0, out[1]))

    def bar(material, s0, s1, y0, y1, depth):
        p, q = at(s0, 0), at(s1, depth)
        mesh.box(material, [min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])], y0, y1, bottom=True)

    s0, s1, f = centre - w / 2, centre + w / 2, o.get("frame", .09)
    solid = o.get("solid", 0)                                   # a door's lower panel
    if solid:
        panel(o.get("panel", trim), s0, s1, y, y + solid, .03)
    columns, rows = lites
    panel("glass", s0, s1, y + solid, y + h, .03, [(0, 0), (columns, 0), (columns, rows), (0, rows)])
    for i in range(1, columns):
        s = s0 + w * i / columns
        panel("muntin", s - .012, s + .012, y + solid, y + h, .036)
    for j in range(1, rows):
        t = y + solid + (h - solid) * j / rows
        panel("muntin", s0, s1, t - .012, t + .012, .036)
    bar(trim, s0 - f, s0, y - .02, y + h + f, .07)
    bar(trim, s1, s1 + f, y - .02, y + h + f, .07)
    bar(trim, s0 - f - .04, s1 + f + .04, y + h, y + h + f + .04, .1)
    if o.get("kind", "window") == "window":
        bar(trim, s0 - f - .05, s1 + f + .05, y - .08, y, .13)
    if o.get("shutters"):
        size = o.get("shutterWidth", w / 2)
        for a in (s0 - f - .02 - size, s1 + f + .02):
            bar(spec["defaults"]["shutter"], a, a + size, y - .04, y + h + .04, .05)


def dormer(mesh, d, centre, spec):
    """A gabled dormer whose front stands on the roof; the back runs into the slope."""
    out, w, trim = SIDES[d["side"]], d["w"], spec["defaults"]["trim"]
    wall, cover, y0, y1, peak = d.get("wall", spec["defaults"]["wall"]), d.get("material", spec["defaults"]["roof"]), d["base"], d["top"], d["peak"]
    front, depth, over = d["front"], d["depth"], .14
    at = lambda s, b, y: (s, y, front - out[1] * b) if out[1] else (front - out[0] * b, y, s)
    s0, s1, face = centre - w / 2, centre + w / 2, (out[0], 0, out[1])
    mesh.quad(wall, [at(s0, 0, y0), at(s1, 0, y0), at(s1, 0, y1), at(s0, 0, y1)], [(0, y0), (w, y0), (w, y1), (0, y1)], face)
    mesh.tri(wall, [at(s0, 0, y1), at(s1, 0, y1), at(centre, 0, peak)], [(0, y1), (w, y1), (w / 2, peak)], face)
    for s, sign in ((s0, -1), (s1, 1)):
        side = (0, 0, 0)
        side = (sign, 0, 0) if out[1] else (0, 0, sign)
        mesh.quad(wall, [at(s, 0, y0), at(s, depth, y0), at(s, depth, y1), at(s, 0, y1)], [(0, y0), (depth, y0), (depth, y1), (0, y1)], side)
        slope = math.hypot(w / 2, peak - y1)
        drop, e = over * (peak - y1) / (w / 2), s + sign * over
        up = (sign * .5, 1, 0) if out[1] else (0, 1, sign * .5)
        mesh.quad(cover, [at(e, -over, y1 - drop), at(e, depth, y1 - drop), at(centre, depth, peak), at(centre, -over, peak)],
                  [(0, 0), (depth, 0), (depth, slope), (0, slope)], up)
        under = [at(e, -over, y1 - drop - .12), at(centre, -over, peak - .12), at(centre, -over, peak), at(e, -over, y1 - drop)]
        mesh.quad(trim, under, [(0, 0), (1, 0), (1, .1), (0, .1)], face)
    window = {"w": w * .58, "h": (y1 - y0) * .86, "sill": y0 + (y1 - y0) * .08, "lites": d.get("lites", [3, 4]), "frame": .07}
    opening(mesh, front, d["side"], centre, window, spec)


def awning(mesh, a, spec):
    """A canopy falling toward one side, with a valance and two front poles."""
    u0, v0, u1, v1 = a["rect"]
    out, hi, lo, fabric = SIDES[a["side"]], a["high"], a["low"], a["material"]
    h = {"n": (lo, lo, hi, hi), "s": (hi, hi, lo, lo), "w": (lo, hi, hi, lo), "e": (hi, lo, lo, hi)}[a["side"]]
    c = [(u0, h[0], v0), (u1, h[1], v0), (u1, h[2], v1), (u0, h[3], v1)]
    uv = [(p[0] if out[1] else p[2], p[2] if out[1] else p[0]) for p in c]
    mesh.quad(fabric, c, uv, (0, 1, 0))
    mesh.quad(fabric, [(p[0], p[1] - .02, p[2]) for p in c], uv, (0, -1, 0))
    drop = a.get("valance", .25)
    edges = {"n": (u0, v0, u1, v0), "s": (u0, v1, u1, v1), "w": (u0, v0, u0, v1), "e": (u1, v0, u1, v1)}
    mesh.wall(fabric, *edges[a["side"]], lo - drop, lo, out)
    for end in (edges[a["side"]][:2], edges[a["side"]][2:]):
        post(mesh, *end, a.get("foot", 0), lo, .08, spec["defaults"]["trim"], caps=False)


def build(spec):
    mesh = Mesh(spec["materials"])
    volumes = {v["id"]: v for v in spec["volumes"]}
    problems = []
    for v in spec["volumes"]:
        u0, v0, u1, v1 = v["rect"]
        if u1 - u0 < .5 or v1 - v0 < .5 or v["eave"] <= v.get("foot", spec["defaults"]["foot"]):
            problems.append(f"volume {v['id']}: empty or upside down")
        wall, foot = v.get("wall", spec["defaults"]["wall"]), v.get("foot", spec["defaults"]["foot"])
        for side, q in {"n": (u0, v0, u1, v0), "s": (u0, v1, u1, v1), "w": (u0, v0, u0, v1), "e": (u1, v0, u1, v1)}.items():
            if wall:                                            # "wall": null is a roof on posts
                mesh.wall(wall, *q, foot, v["eave"], SIDES[side])
        roof(mesh, v, spec)
    for g in spec.get("galleries", []):
        gallery(mesh, g, spec)
    for line in spec.get("colonnades", []):
        (u0, v0), (u1, v1) = line["from"], line["to"]
        size, trim = line.get("post", .24), line.get("material", spec["defaults"]["trim"])
        for u, v in zip(spread(u0, u1, line["count"]), spread(v0, v1, line["count"])):
            post(mesh, u, v, line.get("foot", spec["defaults"]["foot"]), line["top"], size, trim)
        h = size * .42
        mesh.box(trim, [min(u0, u1) - h, min(v0, v1) - h, max(u0, u1) + h, max(v0, v1) + h], line["top"], line["top"] + line.get("beam", .24), bottom=True)
    for o in spec.get("openings", []):
        v = volumes[o["on"]]
        r, side = v["rect"], o["side"]
        plane = {"n": r[1], "s": r[3], "w": r[0], "e": r[2]}[side]
        lo, hi = (r[0], r[2]) if side in "ns" else (r[1], r[3])
        centres = o.get("at") or spread(lo + o["margin"], hi - o["margin"], o["count"])
        for c in centres:
            if c - o["w"] / 2 < lo or c + o["w"] / 2 > hi or o["sill"] + o["h"] > v["eave"] + .05:
                problems.append(f"opening on {o['on']} {side} at {c:.1f} runs off its wall")
            x, z = (c, plane + SIDES[side][1] * .1) if side in "ns" else (plane + SIDES[side][0] * .1, c)
            for q in spec["volumes"]:                           # a wall of another volume standing in front
                b, middle = q["rect"], o["sill"] + o["h"] / 2
                if (q is not v and q.get("wall", spec["defaults"]["wall"]) and b[0] < x < b[2] and b[1] < z < b[3]
                        and q.get("foot", spec["defaults"]["foot"]) < middle < q["eave"]):
                    problems.append(f"opening on {o['on']} {side} at {c:.1f} is buried inside volume {q['id']}")
            opening(mesh, plane, side, c, o, spec)
    for d in spec.get("dormers", []):
        for c in d["at"]:
            dormer(mesh, d, c, spec)
    for b in spec.get("boxes", []):
        mesh.box(b["material"], b["rect"], b["foot"], b["top"], top=b.get("cap"))
        if b.get("crown"):
            mesh.box(b["crown"], grow(b["rect"], .07), b["top"] - .3, b["top"] - .12, bottom=True)
            mesh.box(b.get("cap", b["crown"]), grow(b["rect"], .03), b["top"], b["top"] + .06)
    for a in spec.get("awnings", []):
        awning(mesh, a, spec)
    return mesh, problems


def sky_seen(mesh, rays=64, reach=14.0):
    """Share of the sky's light that reaches each vertex past the building's own roofs,
    floors and walls (1 = open). Posts, rails and sashes are too thin to count."""
    big = np.concatenate([np.array(v)[:, :3].reshape(-1, 3, 3) for k, v in mesh.parts.items() if v and mesh.materials[k]["surface"] not in ("glass", "muntin")])
    e1, e2 = big[:, 1] - big[:, 0], big[:, 2] - big[:, 0]
    keep = np.linalg.norm(np.cross(e1, e2), axis=1) > 1.8
    a, e1, e2 = big[keep, 0], e1[keep], e2[keep]
    a, e1, e2 = a.astype(np.float32), e1.astype(np.float32), e2.astype(np.float32)        # twice as fast, and shade needs no more
    normal = np.cross(e1, e2)
    k = np.arange(rays) + .5
    up, turn = 1 - k / rays, k * math.pi * (3 - math.sqrt(5))
    flat = np.sqrt(1 - up ** 2)
    directions = np.column_stack([flat * np.cos(turn), up, flat * np.sin(turn)]).astype(np.float32)
    # Neighbouring vertices with one facing share a sample: 0.4 m is finer than a porch's shade.
    names = [k for k, v in mesh.parts.items() if v]
    data = np.concatenate([np.array(mesh.parts[k])[:, :6] for k in names])
    key = np.column_stack([np.round(data[:, :3] / .4), np.round(data[:, 3:], 2)])
    _, first, back = np.unique(key, axis=0, return_index=True, return_inverse=True)
    origin, facing = data[first, :3] + data[first, 3:] * .06, data[first, 3:]
    origin, facing = origin.astype(np.float32), facing.astype(np.float32)
    origin[:, 1] = np.maximum(origin[:, 1], .1)                  # nothing below grade is seen
    lit, whole = np.zeros(len(origin)), np.zeros(len(origin))
    # Moller-Trumbore with every term written as origin @ matrix - constant.
    along = origin @ normal.T - np.einsum("ij,ij->i", a, normal)
    for d in directions:
        p, q = np.cross(d, e2), np.cross(e1, d)
        det = np.einsum("ij,ij->i", e1, p)
        ok = abs(det) > 1e-9
        inverse = 1 / np.where(ok, det, 1)
        u = (origin @ p.T - np.einsum("ij,ij->i", a, p)) * inverse
        v = (origin @ q.T - np.einsum("ij,ij->i", a, q)) * inverse
        distance = along * inverse
        blocked = (ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (distance > .02) & (distance < reach)).any(1)
        weight = np.clip(facing @ d, 0, None) + .15 * d[1]
        lit += weight * ~blocked
        whole += weight
    share = (lit / np.maximum(whole, 1e-6))[back.ravel()]
    cuts = np.cumsum([len(mesh.parts[k]) for k in names])[:-1]
    return dict(zip(names, np.split(share, cuts)))


def write_glb(mesh, spec, path):
    blob, views, accessors, primitives, materials = b"", [], [], [], []
    linear = lambda c: [round(v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4, 5) for v in c]
    sky = sky_seen(mesh)
    for name, vertices in mesh.parts.items():
        if not vertices:
            continue
        m = mesh.materials[name]
        if m["surface"] not in SURFACES:
            raise SystemExit(f"material {name}: unknown surface {m['surface']!r} (one of {', '.join(sorted(SURFACES))})")
        data = np.array(vertices, np.float32)
        attributes = {}
        for key, part, kind in (("POSITION", data[:, :3], "VEC3"), ("NORMAL", data[:, 3:6], "VEC3"), ("TEXCOORD_0", data[:, 6:8], "VEC2"), ("_SKY", sky[name], "SCALAR")):
            raw = part.astype("<f4").tobytes()
            accessor = {"bufferView": len(views), "componentType": 5126, "count": len(part), "type": kind}
            if key == "POSITION":
                accessor |= {"min": [float(q) for q in part.min(0)], "max": [float(q) for q in part.max(0)]}
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), "target": 34962})
            attributes[key] = len(accessors)
            accessors.append(accessor)
            blob += raw
        primitives.append({"attributes": attributes, "material": len(materials)})
        materials.append({"name": name, "doubleSided": m["surface"] == "stripe", "extras": {"surface": m["surface"]},
                          "pbrMetallicRoughness": {"baseColorFactor": [*linear(m["color"]), 1], "metallicFactor": 0, "roughnessFactor": m.get("roughness", .85)}})
    document = {"asset": {"version": "2.0", "generator": "golf-course-skills build-building.py", "extras": {"placement": spec["placement"], "replaces": spec.get("replaces", []),
                          "footprint": [v["rect"] for v in spec["volumes"]]}},
                "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": spec["id"]}], "meshes": [{"primitives": primitives}],
                "materials": materials, "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    head = json.dumps(document, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(blob)) + struct.pack("<I4s", len(head), b"JSON") + head
                     + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    return len(blob)


def roof_grid(mesh, survey, skip):
    """The model's highest surface in each survey cell."""
    cell, rows, columns = survey["cellM"], len(survey["heightsM"]), len(survey["heightsM"][0])
    top = np.full((rows, columns), -np.inf)
    for name, vertices in mesh.parts.items():
        if name in skip:
            continue
        for t in np.array(vertices)[:, :3].reshape(-1, 3, 3):
            p = np.column_stack([(t[:, 0] - survey["minU"]) / cell - .5, (t[:, 2] - survey["minV"]) / cell - .5])
            area = (p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1]) - (p[2, 0] - p[0, 0]) * (p[1, 1] - p[0, 1])
            if abs(area) < 1e-9:
                continue
            i0, j0 = np.maximum(np.ceil(p.min(0)), 0).astype(int)
            i1, j1 = np.minimum(np.floor(p.max(0)), [columns - 1, rows - 1]).astype(int)
            if i1 < i0 or j1 < j0:
                continue
            x, y = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1))
            a = ((p[1, 0] - x) * (p[2, 1] - y) - (p[2, 0] - x) * (p[1, 1] - y)) / area
            b = ((p[2, 0] - x) * (p[0, 1] - y) - (p[0, 0] - x) * (p[2, 1] - y)) / area
            hit = (a >= -1e-9) & (b >= -1e-9) & (a + b <= 1 + 1e-9)
            h = np.where(hit, a * t[0, 1] + b * t[1, 1] + (1 - a - b) * t[2, 1], -np.inf)
            top[j0:j1 + 1, i0:i1 + 1] = np.maximum(top[j0:j1 + 1, i0:i1 + 1], h)
    return top


def score(mesh, spec, survey_path, report):
    from PIL import Image, ImageDraw
    survey = json.loads(survey_path.read_text())
    if spec["placement"]["osmWay"] != survey["osmWay"] or abs(spec["placement"]["angleDeg"] - survey["angleDeg"]) > .01:
        raise SystemExit("the survey is in a different frame from this spec")
    lidar = np.array([[np.nan if h is None else h for h in row] for row in survey["heightsM"]], float) - spec["placement"]["datumM"]
    model = roof_grid(mesh, survey, {"stripe"})
    has_lidar, has_model = ~np.isnan(lidar) & (lidar > 1.5), np.isfinite(model) & (model > 1.5)
    both = has_lidar & has_model
    d = np.where(both, model - np.nan_to_num(lidar), 0)
    # Lidar lands on either side of every edge; judge each cell against the best match one cell away.
    near = np.full(d.shape, np.inf)
    for j in (-1, 0, 1):
        for i in (-1, 0, 1):
            shifted = np.roll(model, (j, i), (0, 1))
            near = np.where(np.isfinite(shifted) & (abs(shifted - np.nan_to_num(lidar)) < abs(near)), shifted - np.nan_to_num(lidar), near)
    e = near[both]
    result = {"cells": int(both.sum()), "medianM": round(float(np.median(e)), 3), "meanAbsM": round(float(abs(e).mean()), 3),
              "p90AbsM": round(float(np.percentile(abs(e), 90)), 3), "within30cm": round(float((abs(e) < .3).mean()), 3),
              "roofMissingFromModelM2": round(float((has_lidar & ~has_model).sum()) * survey["cellM"] ** 2 / max(.05, float(has_lidar[has_model].mean())), 1),
              "coverage": round(float(both.sum() / max(1, has_lidar.sum())), 3)}
    report.mkdir(parents=True, exist_ok=True)
    (report / "fit.json").write_text(json.dumps(result, indent=1))
    rows, columns = np.nonzero(has_lidar & ~has_model)
    if len(rows):                                               # name them: a gap between volumes hides among stray tree returns
        spots = defaultdict(list)
        for j, i in zip(rows, columns):
            u, v = (i + .5) * survey["cellM"] + survey["minU"], (j + .5) * survey["cellM"] + survey["minV"]
            spots[(round(u / 3) * 3, round(v / 3) * 3)].append((u, v, lidar[j, i]))
        print("lidar roof with no model under it (cells, mean u, v, height):")
        for cells in sorted(spots.values(), key=len, reverse=True)[:12]:
            u, v, h = np.mean(cells, 0)
            print(f"  {len(cells):3d}  u {u:6.1f}  v {v:6.1f}  h {h:4.1f}")
    picture = np.full((*d.shape, 3), 245, np.uint8)
    picture[has_model] = 215
    t = np.clip(near / 1.0, -1, 1)
    good = np.stack([np.where(t > 0, 235, 235 * (1 + t)), 235 * (1 - abs(t)), np.where(t < 0, 235, 235 * (1 - t))], 2)
    picture[both] = good[both].astype(np.uint8)
    picture[has_lidar & ~has_model] = (255, 160, 0)             # roof the model lacks
    k = max(1, round(1400 / d.shape[1]))
    image = Image.fromarray(picture).resize((d.shape[1] * k, d.shape[0] * k), Image.NEAREST)
    draw = ImageDraw.Draw(image)
    s = k / survey["cellM"]
    for v in spec["volumes"]:
        u0, v0, u1, v1 = v["rect"]
        box = [(u0 - survey["minU"]) * s, (v0 - survey["minV"]) * s, (u1 - survey["minU"]) * s, (v1 - survey["minV"]) * s]
        draw.rectangle(box, outline=(60, 60, 60)); draw.text((box[0] + 3, box[1] + 3), v["id"], fill=(0, 0, 0))
    image.save(report / "fit.png")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--survey", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text())
    if spec.get("format") != "golf-building/1":
        parser.error("not a golf-building/1 file")
    for group in ("volumes", "galleries", "colonnades", "openings", "dormers", "boxes", "awnings"):
        for item in spec.get(group, []):
            if item.get("evidence", "") == "" or item.get("confidence") not in ("measured", "observed", "inferred"):
                parser.error(f"{group}: {item.get('id') or item.get('on')} needs evidence and a confidence (measured, observed or inferred)")
    mesh, problems = build(spec)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        raise SystemExit(1)
    size = write_glb(mesh, spec, args.out)
    triangles = {k: len(v) // 3 for k, v in mesh.parts.items() if v}
    print(f"{args.out.name}: {sum(triangles.values())} triangles, {size / 1e6:.2f} MB;", ", ".join(f"{k} {n}" for k, n in sorted(triangles.items(), key=lambda q: -q[1])))
    if args.survey:
        print("roof against lidar:", json.dumps(score(mesh, spec, args.survey, args.report or args.out.parent)))


if __name__ == "__main__":
    main()
