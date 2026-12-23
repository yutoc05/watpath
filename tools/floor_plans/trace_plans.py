#!/usr/bin/env python3
"""Traces halls, stairs and walking lines from the university's floor plans.

    make plans                                  everything, into data/private/plans.geojson
    make plans ARGS="--spaces MC"               a picture of one plan's spaces, to choose halls from

Nobody has said the plans may be published. They, the choices made from them (halls.json) and
what this writes all stay in data/private, which git ignores; only this tool is in git. Needs a compiled
campus (`make data`) for the outlines the plans are fitted to.

halls.json has, for each building: `sheet`, the plan of the floor its bridges meet; `scale` and
`angle` of the drawing, where they're known; `doorway`, half the widest doorway in meters, if the
sheet draws doors as gaps; `cuts`, lines that close a gap; `ways`, lines through doors, often into
the next building, that the tracing alone doesn't join; `with`, neighbors the sheet also draws; and
the fields of halls.Choice. Points are in the pixels of the --spaces picture. `together` lists the
buildings that share a sheet.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, fields
from functools import partial
from pathlib import Path

import cv2
import numpy as np
from shapely.geometry import LineString
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "compiler"))

import halls as halls_module
import network as network_module
from scene_mesh import MapFrame
from sheet import Sheet, fit
from spaces import Spaces, split
from tidy import PIXELS_PER_METER

PLANS = REPO / "data/private/floor-plans"
OUTPUT = REPO / "data/private/plans.geojson"
REVIEW = REPO / "build/floor-plans"
COMMENT = "Traced from the university's floor plans. Never commit or publish this without Plant Operations' permission."
WORKERS = 5


class Campus:
    def __init__(self):
        campus = json.loads((REPO / "build/CampusBundle/campus.json").read_text())
        self.frame = MapFrame(campus["origin"])
        self.outlines = {
            b["code"]: unary_union([self.frame.polygon([p["outline"]]).buffer(0) for p in b["parts"]])
            for b in campus["buildings"]
        }
        self.lines = json.loads((REPO / "data/campus/lines.geojson").read_text())["features"]

    def points(self, feature: dict) -> list[tuple[float, float]]:
        return [self.frame.point(p) for p in feature["geometry"]["coordinates"]]

    def lonlat(self, point) -> list[float]:
        x, y = point
        latitude = math.degrees(2 * math.atan(math.exp(y / self.frame.scale + self.frame.y0)) - math.pi / 2)
        return [round(self.frame.lon0 + math.degrees(x / self.frame.scale), 7), round(latitude, 7)]


def read_spaces(code: str, settings: dict, together: list[str], outlines: dict) -> Spaces:
    """A plan split into spaces, kept until the plan, its settings or the code reading it change."""
    path = PLANS / f"{settings['sheet']}.pdf"
    used = {k: settings.get(k) for k in ("sheet", "scale", "angle", "doorway", "cuts")}
    source = [path.read_bytes(), *((HERE / f"{name}.py").read_bytes() for name in ("sheet", "spaces", "tidy"))]
    shapes = [outlines[c].wkb for c in together]
    key = hashlib.sha256(b"".join([json.dumps(used).encode(), *source, *shapes])).hexdigest()[:16]
    cached = REVIEW / f"cache/{code}-{key}.pickle"
    if cached.exists():
        return pickle.loads(cached.read_bytes())
    sheet = Sheet(path)
    target = unary_union([outlines[c].buffer(0.3) for c in together])
    placed = fit(sheet, target, settings.get("scale"), settings.get("angle"))
    spaces = split(sheet, placed, outlines[code], settings.get("cuts") or (), settings.get("doorway"))
    cached.parent.mkdir(parents=True, exist_ok=True)
    for old in cached.parent.glob(f"{code}-*.pickle"):
        old.unlink()
    cached.write_bytes(pickle.dumps(spaces))
    return spaces


@dataclass
class Result:
    code: str
    traced: halls_module.Traced
    review: Review
    ways: list  # in map meters


class Review:
    """A small picture of a plan to draw the result on, for checking by eye."""

    def __init__(self, code: str, spaces: Spaces, side: int = 700):
        image = np.full((*spaces.walls.shape, 3), 255, np.uint8)
        image[spaces.inside > 0] = 236
        image[spaces.walls > 0] = 110
        zoom = side / max(image.shape[:2])
        image = cv2.resize(image, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA)
        below, beside = side - image.shape[0], side - image.shape[1]
        self.image = cv2.copyMakeBorder(image, 0, below, 0, beside, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        self.origin, self.scale = spaces.origin, zoom * PIXELS_PER_METER
        self.title = f"{code}, {spaces.off:.2f} m off"

    def pixels(self, points) -> np.ndarray:
        return np.round((np.array(points) - self.origin) * [self.scale, -self.scale]).astype(np.int32)

    def drawn(self, traced: halls_module.Traced, lines: list[list]) -> np.ndarray:
        """Halls in green, stairs in orange, walking lines in red."""
        shaded = np.full_like(self.image, 255)
        for shapes, color in ((traced.halls, (150, 225, 150)), (traced.stairs, (80, 150, 255))):
            for shape in shapes:
                cv2.fillPoly(shaded, [self.pixels(ring.coords) for ring in (shape.exterior, *shape.interiors)], color)
        image = np.minimum(self.image, shaded)
        for line in lines:
            cv2.polylines(image, [self.pixels(line)], False, (0, 0, 220), 2, cv2.LINE_AA)
        return cv2.putText(image, self.title, (6, image.shape[0] - 8), 0, 0.5, (160, 0, 0), 1, cv2.LINE_AA)


def trace_one(outlines: dict, job: tuple[str, dict, list[str]]) -> Result:
    code, settings, together = job
    spaces = read_spaces(code, settings, together, outlines)
    known = {field.name for field in fields(halls_module.Choice)}
    choice = halls_module.Choice(**{key: value for key, value in settings.items() if key in known})
    try:
        ways = [halls_module.on_map(spaces, way) for way in settings.get("ways", ())]
        return Result(code, halls_module.trace(spaces, choice), Review(code, spaces), ways)
    except ValueError as problem:
        raise ValueError(f"{code}: {problem}") from None


def picture_of_spaces(spaces: Spaces) -> np.ndarray:
    """Each space in its own color with a grid of picture pixels over it, to read points off."""
    colors = np.random.default_rng(3).integers(150, 250, (len(spaces.area), 3)).astype(np.uint8)
    colors[0] = 255
    image = colors[spaces.labels]
    image[(spaces.labels == 0) & (spaces.inside > 0)] = 225
    image[spaces.stairs > 0] = (60, 120, 255)
    image[spaces.walls > 0] = 60
    image = cv2.resize(image, None, fx=spaces.zoom, fy=spaces.zoom, interpolation=cv2.INTER_AREA)
    for at in range(100, 1000, 100):
        cv2.line(image, (at, 0), (at, image.shape[0]), (200, 0, 200), 1)
        cv2.line(image, (0, at), (image.shape[1], at), (200, 0, 200), 1)
        cv2.putText(image, str(at), (at + 2, 12), 0, 0.4, (200, 0, 200), 1, cv2.LINE_AA)
        cv2.putText(image, str(at), (2, at - 2), 0, 0.4, (200, 0, 200), 1, cv2.LINE_AA)
    return image


def write(campus: Campus, results: list[Result], lines: list[list]) -> int:
    """plans.geojson, without the scraps of hall no line reaches. Returns how many shapes it has."""
    exact = {
        tuple(np.round(campus.frame.point(p), 3)): p
        for f in campus.lines
        if f["properties"]["kind"] != "corridor"
        for p in f["geometry"]["coordinates"]
    }
    features = []
    for line in lines:
        points = [exact.get(tuple(np.round(p, 3))) or campus.lonlat(p) for p in line]
        points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
        if len(points) > 1:
            features.append(
                {
                    "type": "Feature",
                    "properties": {"kind": "corridor"},
                    "geometry": {"type": "LineString", "coordinates": points},
                }
            )
    walked = unary_union([LineString(line) for line in lines])
    count = len(features)
    for result in results:
        halls = [h for h in result.traced.halls if h.distance(walked) < 0.3]
        stairs = [s for s in result.traced.stairs if any(s.distance(h) < 1.5 for h in halls)]
        for kind, shapes in (("hall", halls), ("stairs", stairs)):
            for shape in shapes:
                rings = [[campus.lonlat(p) for p in ring.coords] for ring in (shape.exterior, *shape.interiors)]
                features.append(
                    {
                        "type": "Feature",
                        "properties": {"code": result.code, "kind": kind},
                        "geometry": {"type": "Polygon", "coordinates": rings},
                    }
                )
    OUTPUT.write_text(
        json.dumps({"type": "FeatureCollection", "comment": COMMENT, "features": features}, separators=(",", ":"))
    )
    return len(features) - count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--spaces", metavar="CODE", help="only draw this building's spaces, to choose halls from")
    chosen = parser.parse_args().spaces
    settings_path = PLANS / "halls.json"
    if not settings_path.exists():
        print(f"No {settings_path.relative_to(REPO)}: the floor plans aren't on this computer.", file=sys.stderr)
        return 1
    settings = json.loads(settings_path.read_text())
    campus = Campus()
    REVIEW.mkdir(parents=True, exist_ok=True)
    sheets = {code: group for group in settings["together"] for code in group}
    jobs = [
        (code, own, [*sheets.get(code, [code]), *own.get("with", [])]) for code, own in settings["buildings"].items()
    ]
    if chosen:
        job = next((j for j in jobs if j[0] == chosen), None)
        if job is None:
            print(f"halls.json has no {chosen}.", file=sys.stderr)
            return 1
        picture = REVIEW / f"spaces-{chosen}.png"
        cv2.imwrite(str(picture), picture_of_spaces(read_spaces(*job, campus.outlines)))
        print(picture.relative_to(REPO))
        return 0

    with ProcessPoolExecutor(WORKERS) as pool:
        results = list(pool.map(partial(trace_one, campus.outlines), jobs))
    mapped = [LineString(campus.points(f)) for f in campus.lines if f["properties"]["kind"] == "corridor"]
    bridges = [
        {
            "points": campus.points(f),
            "ends": (f["properties"].get("from"), f["properties"].get("to")),
            "name": f["properties"]["connection"],
        }
        for f in campus.lines
        if f["properties"]["kind"] != "corridor"
    ]
    traced = {result.code: result.traced for result in results}
    lines, notes = network_module.network(traced, campus.outlines, mapped, bridges, {r.code: r.ways for r in results})
    shapes = write(campus, results, lines)
    tiles = [result.review.drawn(result.traced, lines) for result in results]
    for start in range(0, len(tiles), 9):
        page = tiles[start : start + 9]
        page += [np.full_like(page[0], 255)] * (9 - len(page))
        cv2.imwrite(str(REVIEW / f"review{start // 9}.png"), np.vstack([np.hstack(page[i : i + 3]) for i in (0, 3, 6)]))
    print("\n".join(notes))
    print(
        f"{len(results)} buildings: {len(lines)} walking lines, {shapes} halls and stairs, into {OUTPUT.relative_to(REPO)}"
    )
    print(f"Check them in {REVIEW.relative_to(REPO)}/review*.png, then run `make data`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
