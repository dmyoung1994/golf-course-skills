#!/usr/bin/env python3
"""Measure one building's roof from the course's lidar packets.

Turns the building square to its longest direction and writes, in that local
frame (u along, v across, metres from the footprint's centre):
  roof.png     height shading with 1 m contours, the mapped outline and a 10 m grid
  aerial.png   the aerial over the same frame and grid, to read roof edges and colour
  profiles.png cross-sections of every lidar return, coloured by class: slopes, walls,
               overhangs, decks and chimneys that the top-down views cannot show
  survey.json  the frame, the ground height, and a grid of roof heights
and prints the heights, so ridges, eaves and wings can be read off directly.

  python survey-building-roof.py --work WORK --way 871993726 --name clubhouse [--angle DEG] [--cell 0.5]

Needs the map, lidar and an aerial from course-import steps 1 and 2. Heights are metres above
the course's vertical datum, as everywhere in course.json. Lidar sees the top of everything: a
tree over a roof reads as a bump, and a roof newer than the flight is missing.
"""
import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer


def longest_direction(points):
    best = None
    for (x0, z0), (x1, z1) in zip(points, points[1:]):
        a = math.atan2(z1 - z0, x1 - x0)
        c, s = math.cos(a), math.sin(a)
        u = [x * c + z * s for x, z in points]
        v = [-x * s + z * c for x, z in points]
        w, h = max(u) - min(u), max(v) - min(v)
        if best is None or w * h < best[0] - 1e-6:
            best = (w * h, a if w >= h else a + math.pi / 2)
    a = best[1]
    return math.remainder(a, math.pi)      # -90..90: u keeps pointing broadly east


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, required=True, help="the course-import work folder")
    parser.add_argument("--way", required=True, help="the building's map way ID")
    parser.add_argument("--name", required=True, help="short name; results go in WORK/buildings/NAME/survey")
    parser.add_argument("--image", help="aerial to use. Default: the newest")
    parser.add_argument("--angle", type=float, help="degrees; turn u to this direction instead of the footprint's own")
    parser.add_argument("--cell", type=float, default=.5)
    parser.add_argument("--margin", type=float, default=8)
    args = parser.parse_args()
    args.way = args.way.removeprefix("osm-way-")
    args.out = args.work / "buildings" / args.name / "survey"

    site = json.loads((args.work / "site.json").read_text())
    epsg, east, north = int(site["crs"].split(":")[-1]), site["originEasting"], site["originNorthing"]
    images = json.loads((args.work / "imagery/imagery.json").read_text()) if (args.work / "imagery/imagery.json").exists() else {}
    if args.image and args.image not in images:
        parser.error(f"no aerial named {args.image}; have {', '.join(images)}")
    args.aerial = args.work / "imagery" / images[args.image or max(images, key=lambda k: images[k]["date"])]["file"] if images else None

    root = ET.parse(args.work / "map.osm.xml").getroot()
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.iter("node")}
    way = next((w for w in root.iter("way") if w.get("id") == args.way), None)
    if way is None:
        parser.error(f"way {args.way} is not in the map extract")
    to_site = Transformer.from_crs(4326, epsg, always_xy=True)
    outline = []
    for ref in way.iter("nd"):
        e, n = to_site.transform(*nodes[ref.get("ref")])
        outline.append((e - east, north - n))

    angle = math.radians(args.angle) if args.angle is not None else longest_direction(outline)
    c, s = math.cos(angle), math.sin(angle)
    ring = np.array(outline)
    u, v = ring @ (c, s), ring @ (-s, c)
    cu, cv = (u.min() + u.max()) / 2, (v.min() + v.max()) / 2
    centre = (cu * c - cv * s, cu * s + cv * c)
    local = lambda x, z: ((x - centre[0]) * c + (z - centre[1]) * s, -(x - centre[0]) * s + (z - centre[1]) * c)
    ru, rv = local(ring[:, 0], ring[:, 1])
    half_u, half_v = ru.max() + args.margin, rv.max() + args.margin

    roof, ground = [], []
    reach = math.hypot(half_u, half_v)
    for packet in sorted((args.work / "lidar").glob("p*/points.npz")):
        x0, z0, x1, z1 = json.loads((packet.parent / "tile.json").read_text())["area"]
        if x1 < centre[0] - reach or x0 > centre[0] + reach or z1 < centre[1] - reach or z0 > centre[1] + reach:
            continue
        data = np.load(packet)
        points = data[data.files[0]]
        pu, pv = local(points[:, 0], points[:, 1])
        near = (abs(pu) < half_u) & (abs(pv) < half_v)
        rows = np.column_stack([pu[near], pv[near], points[near, 2], points[near, 3]])
        roof.append(rows[rows[:, 3] != 7])
        ground.append(rows[rows[:, 3] == 2])
    if not ground or not sum(map(len, ground)):
        raise SystemExit("no lidar ground returns round this building")
    roof, ground = np.concatenate(roof), np.concatenate(ground)
    base = float(np.median(ground[:, 2]))
    nu, nv = int(2 * half_u / args.cell), int(2 * half_v / args.cell)

    def grid(rows):
        out = np.full((nv, nu), np.nan)
        i = np.clip(((rows[:, 0] + half_u) / args.cell).astype(int), 0, nu - 1)
        j = np.clip(((rows[:, 1] + half_v) / args.cell).astype(int), 0, nv - 1)
        for n in np.argsort(rows[:, 2]):
            out[j[n], i[n]] = rows[n, 2]
        return out

    building = roof[roof[:, 3] == 6]
    heights = grid(building if len(building) > 200 else roof)
    scale = max(1, round(1500 / nu))
    low, high = np.nanpercentile(heights, 1), np.nanpercentile(heights, 99.8)
    t = np.clip((np.nan_to_num(heights, nan=low) - low) / max(high - low, .1), 0, 1)
    shade = np.stack([255 * t, 255 * (1 - abs(2 * t - 1)), 255 * (1 - t)], 2)
    band = np.floor(np.nan_to_num(heights, nan=-99))
    edge = np.zeros_like(band, bool)
    edge[:, 1:] |= band[:, 1:] != band[:, :-1]
    shade[edge] *= .55
    shade[np.isnan(heights)] = 235
    image = Image.fromarray(shade.astype(np.uint8)).resize((nu * scale, nv * scale), Image.NEAREST)

    def annotate(picture, colour):
        draw, k = ImageDraw.Draw(picture), scale / args.cell
        for g in range(-int(half_u // 10) * 10, int(half_u) + 1, 10):
            x = (g + half_u) * k
            draw.line([(x, 0), (x, picture.height)], fill=(120, 120, 120)); draw.text((x + 3, 2), f"u {g}", fill=colour)
        for g in range(-int(half_v // 10) * 10, int(half_v) + 1, 10):
            y = (g + half_v) * k
            draw.line([(0, y), (picture.width, y)], fill=(120, 120, 120)); draw.text((3, y + 2), f"v {g}", fill=colour)
        draw.line([((a + half_u) * k, (b + half_v) * k) for a, b in zip(ru, rv)], fill=(255, 0, 255), width=2)

    annotate(image, (0, 0, 0))
    args.out.mkdir(parents=True, exist_ok=True)
    image.save(args.out / "roof.png")
    if args.aerial:
        import rasterio
        with rasterio.open(args.aerial) as source:
            step = args.cell / scale
            gu, gv = np.meshgrid((np.arange(nu * scale) + .5) * step - half_u, (np.arange(nv * scale) + .5) * step - half_v)
            x, z = centre[0] + gu * c - gv * s, centre[1] + gu * s + gv * c
            inverse = ~source.transform
            col, row = inverse * (x + east, north - z)
            bands = source.read([1, 2, 3])
            picture = bands[:, np.clip(row.astype(int), 0, source.height - 1), np.clip(col.astype(int), 0, source.width - 1)]
        blank = float((picture.max(axis=0) == 0).mean())
        if blank > .02:
            print(f"WARNING: {blank:.0%} of this aerial is blank over the building; use another date")
        picture = Image.fromarray(np.moveaxis(picture, 0, 2).astype(np.uint8))
        annotate(picture, (255, 255, 0))
        picture.save(args.out / "aerial.png")

    # Sections: across the building in six bands of u, then along it in three bands of v.
    colours = {6: (200, 60, 30), 2: (130, 100, 60), 1: (40, 90, 200), 3: (60, 150, 60), 4: (60, 150, 60), 5: (60, 150, 60)}
    panels = []
    inner = [(ru.min(), ru.max()), (rv.min(), rv.max())]
    for axis, bands in ((0, 6), (1, 3)):
        lo, hi = inner[axis]
        size, reach = (hi - lo) / bands, (half_u, half_v)[1 - axis]
        for n in range(bands):
            a = lo + n * size
            rows = roof[(roof[:, axis] >= a) & (roof[:, axis] < a + size)]
            panels.append((f"{'uv'[axis]} {a:.1f} to {a + size:.1f}: height above ground median against {'vu'[axis]}",
                           reach, rows[:, 1 - axis], rows[:, 2] - base, rows[:, 3]))
    tall = min(30, float(np.percentile(building[:, 2] if len(building) else roof[:, 2], 99.9)) - base + 3)
    width = 1500
    heights_px = [int((tall + 4) * width / (2 * p[1])) + 18 for p in panels]
    sections = Image.new("RGB", (width, sum(heights_px)), (255, 255, 255))
    draw, top = ImageDraw.Draw(sections), 0
    for (title, reach, across, up, kind), height in zip(panels, heights_px):
        k = width / (2 * reach)
        at = lambda a, h: ((a + reach) * k, top + height - (h + 4) * k)
        for h in range(-4, int(tall) + 1, 2):
            draw.line([at(-reach, h), at(reach, h)], fill=(225, 225, 225) if h else (120, 120, 120))
            draw.text((2, at(0, h)[1] - 11), str(h), fill=(120, 120, 120))
        for g in range(-int(reach // 5) * 5, int(reach) + 1, 5):
            draw.line([at(g, -4), at(g, tall)], fill=(235, 235, 235))
            draw.text((at(g, -4)[0] + 2, top + height - 12), str(g), fill=(120, 120, 120))
        for a, h, c in zip(across, up, kind):
            if -4 < h < tall:
                x, y = at(a, h)
                draw.ellipse([x - 1.5, y - 1.5, x + 1.5, y + 1.5], fill=colours.get(int(c), (150, 150, 150)))
        draw.text((40, top + 2), title, fill=(0, 0, 0))
        top += height
    sections.save(args.out / "profiles.png")

    us, vs = np.arange(-int(half_u // 5) * 5, half_u, 5), np.arange(-int(half_v // 5) * 5, half_v, 5)
    bare = []
    for q in vs:
        cells = [ground[(abs(ground[:, 0] - p) < 2.5) & (abs(ground[:, 1] - q) < 2.5), 2] for p in us]
        bare.append([None if len(k) < 4 else round(float(np.median(k)) - base, 2) for k in cells])
    (args.out / "survey.json").write_text(json.dumps({
        "format": "roof-survey/1", "osmWay": args.way, "centre": [round(q, 3) for q in centre], "angleDeg": round(math.degrees(angle), 3),
        "frame": "x = cx + u cos a - v sin a; z = cz + u sin a + v cos a", "crs": f"EPSG:{epsg}", "groundMedianM": round(base, 2),
        "ground": {"u": us.tolist(), "v": vs.tolist(), "aboveMedianM": bare}, "cellM": args.cell,
        "outlineUV": [[round(a, 2), round(b, 2)] for a, b in zip(ru.tolist(), rv.tolist())],
        "minU": -half_u, "minV": -half_v, "heightsM": [[None if np.isnan(q) else round(float(q), 2) for q in line] for line in heights]}))
    print(f"centre {centre[0]:.2f}, {centre[1]:.2f}  angle {math.degrees(angle):.2f} deg  ground {base:.2f} m  roof points {len(building)}")
    print("outline u,v:", " ".join(f"({a:.1f},{b:.1f})" for a, b in zip(ru, rv)))
    print("highest roof point above the median ground in each 2.5 m square (u across, v down):")
    n = max(1, round(2.5 / args.cell))
    columns = range(0, nu, n)
    print("  v\\u " + "".join(f"{(i + n / 2) * args.cell - half_u:5.0f}" for i in columns))
    for j in range(0, nv, n):
        cells = [heights[j:j + n, i:i + n] for i in columns]
        print(f"{(j + n / 2) * args.cell - half_v:5.0f} " + "".join("    ." if np.isnan(q).all() else f"{np.nanmax(q) - base:5.1f}" for q in cells))

    print("bare ground against the same median, 5 m squares (blank under the building):")
    print("  v\\u " + "".join(f"{q:6.0f}" for q in us))
    for q, row in zip(vs, bare):
        print(f"{q:5.0f} " + "".join("     ." if k is None else f"{k:6.2f}" for k in row))


if __name__ == "__main__":
    main()
