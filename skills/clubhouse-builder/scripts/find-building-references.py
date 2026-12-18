#!/usr/bin/env python3
"""Find openly licensed photographs and measured drawings of one building.

Searches, in order of value for reconstruction:
  - Library of Congress: HABS/HAER/HALS surveys (measured drawings, large-format views)
  - Wikimedia Commons: by text, and by coordinates (views taken near the building)

Writes references.json: every hit with its page, licence, size, date and, where
known, the camera position and its bearing to the building. With --download the
images marked open are saved beside it. Anything else is a link only.

  python find-building-references.py --query "Fruitlands Augusta" \
      --query "Augusta National clubhouse" --lat 33.5029 --lon -82.0194 \
      --out WORK/buildings/clubhouse/refs [--radius 400] [--download]

Text hits are often a different building with the same name: look at each image
before using it. The script ranks; it does not identify.
"""
import argparse
import html
import json
import math
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AGENT = "course-reference-search/1.0 (building reference lookup)"
OPEN = re.compile(r"public domain|^pd|cc0|cc by(-sa)?( |$|-)|no known restrictions", re.I)
IMAGE = re.compile(r"\.(jpe?g|png|tiff?)$", re.I)


def context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


CONTEXT = context()


def fetch(url, params=None, tries=2):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=20, context=CONTEXT) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 503) or attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))
        except TimeoutError:
            if attempt == tries - 1:
                raise


def text(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))).strip()


def bearing(lat0, lon0, lat1, lon1):
    """Metres and compass bearing from the camera to the building."""
    dx = math.radians(lon1 - lon0) * math.cos(math.radians(lat0)) * 6371000
    dy = math.radians(lat1 - lat0) * 6371000
    return round(math.hypot(dx, dy)), round(math.degrees(math.atan2(dx, dy)) % 360)


def commons(args):
    api = "https://commons.wikimedia.org/w/api.php"
    detail = {"prop": "imageinfo|coordinates", "iiprop": "url|size|extmetadata", "iiurlwidth": 1920, "format": "json", "action": "query"}
    searches = [{"generator": "search", "gsrnamespace": 6, "gsrlimit": 50, "gsrsearch": f"{q} filetype:bitmap"} for q in args.query]
    if args.lat is not None:
        searches.append({"generator": "geosearch", "ggsnamespace": 6, "ggslimit": 100, "ggsradius": args.radius,
                         "ggscoord": f"{args.lat}|{args.lon}"})
    found = {}
    for search in searches:
        data = json.loads(fetch(api, {**detail, **search}))
        for page in data.get("query", {}).get("pages", {}).values():
            info = (page.get("imageinfo") or [None])[0]
            if not info or not IMAGE.search(page["title"]):
                continue
            meta = {k: text(v.get("value")) for k, v in info.get("extmetadata", {}).items()}
            row = found.setdefault(page["title"], {
                "source": "wikimedia-commons", "title": page["title"], "page": info["descriptionurl"],
                "image": info.get("thumburl") or info["url"], "original": info["url"], "width": info["width"], "height": info["height"],
                "licence": meta.get("LicenseShortName", ""), "author": meta.get("Artist", ""), "date": meta.get("DateTimeOriginal", ""),
                "description": meta.get("ImageDescription", "")[:400], "matched": []})
            row["matched"].append("near" if search["generator"] == "geosearch" else search["gsrsearch"])
            spot = (page.get("coordinates") or [None])[0]
            if spot and args.lat is not None:
                row["cameraDistanceM"], row["bearingToBuildingDeg"] = bearing(spot["lat"], spot["lon"], args.lat, args.lon)
        time.sleep(1)
    return list(found.values())


def library_of_congress(args):
    rows = {}
    for query in args.query:
        url = "https://www.loc.gov/collections/historic-american-buildings-landscapes-and-engineering-records/"
        try:
            results = json.loads(fetch(url, {"q": query, "fo": "json", "c": 25})).get("results", [])
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as error:
            print(f"Library of Congress: {query!r} failed ({error})")
            continue
        for hit in results:
            page = hit.get("id") or hit.get("url")
            item = rows.setdefault(page, {"source": "library-of-congress-habs", "title": text(hit.get("title")), "page": page, "licence": "no known restrictions (confirm on the item page)",
                                          "date": text(hit.get("date")), "description": text(" ".join(hit.get("description") or []))[:400],
                                          "location": hit.get("location"), "image": None, "matched": []})
            item["matched"].append(query)
        time.sleep(2)
    return list(rows.values())


def loc_images(item):
    """Every view and drawing of one survey, largest JPEG first."""
    data = json.loads(fetch(item["page"].replace("http:", "https:"), {"fo": "json"}))
    images = []
    for resource in data.get("resources", []):
        for group in resource.get("files", []):
            pictures = [f for f in group if str(f.get("mimetype")) == "image/jpeg" and f.get("url")]
            if pictures:
                images.append(max(pictures, key=lambda f: f.get("width") or 0)["url"])
    return images


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--query", action="append", required=True, help="repeat for the club, the house's older name, the architect")
    parser.add_argument("--lat", type=float)
    parser.add_argument("--lon", type=float)
    parser.add_argument("--radius", type=int, default=400, help="metres around the building for Commons views")
    parser.add_argument("--require", help="keep Library of Congress hits whose title, place or notes match this pattern")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (args.lat is None) != (args.lon is None):
        parser.error("--lat and --lon go together")
    args.out.mkdir(parents=True, exist_ok=True)

    with ThreadPoolExecutor(2) as pool:
        surveys, photos = pool.submit(library_of_congress, args), pool.submit(commons, args)
        surveys, photos = surveys.result(), photos.result()
    if args.require:
        surveys = [s for s in surveys if re.search(args.require, json.dumps(s), re.I)]
    rows = surveys + photos
    for row in rows:
        row["open"] = bool(OPEN.search(row["licence"]))
        row["reviewStatus"] = "unreviewed"
    rows.sort(key=lambda r: (r["source"] != "library-of-congress-habs", "near" not in r["matched"], r.get("cameraDistanceM", 1e9)))

    if args.download:
        for index, row in enumerate(rows):
            if not row["open"]:
                continue
            try:
                urls = loc_images(row)[:30] if row["source"].startswith("library") else [row["image"]]
                row["files"] = []
                for n, url in enumerate(urls):
                    name = f"{index:03d}-{n:02d}{Path(urllib.parse.urlparse(url).path).suffix.lower() or '.jpg'}"
                    (args.out / name).write_bytes(fetch(url))
                    row["files"].append(name)
                    time.sleep(1)
            except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as error:
                row["downloadError"] = str(error)
    (args.out / "references.json").write_text(json.dumps({"queries": args.query, "building": [args.lat, args.lon], "references": rows}, indent=1))
    for index, row in enumerate(rows):
        near = f" {row['cameraDistanceM']} m away" if "cameraDistanceM" in row else ""
        print(f"{index:03d} {'open' if row['open'] else 'LINK'} {row['source'][:9]} {row['title'][:100]} [{row['licence'][:24]}]{near} {row.get('downloadError', '')}")


if __name__ == "__main__":
    main()
