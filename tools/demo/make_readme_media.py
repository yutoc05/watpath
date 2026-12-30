#!/usr/bin/env python3
"""Makes the README's pictures, in docs/media/readme.

The wide ones are drawn by the app's own renderer (tools/scene_preview). The phone ones are cut
from the Simulator recording of the tour (record.py), at the scenes DemoTour marked. All of them
are WebP: it animates in full color, and lets the corners be clear, so they sit on GitHub's light
and dark pages alike.

    tools/demo/make_readme_media.py [--only <name> ...]

Needs build/CampusBundle (make data), and build/demo/raw.mov for the phones.
"""
import argparse
import json
import math
import os
import pathlib
import subprocess
import tempfile

from PIL import Image, ImageChops, ImageDraw, ImageFont

from common import REPO, draw_campus, ease, ffmpeg, run, scene_times, steady

MEDIA = REPO / "docs/media/readme"
WORK = REPO / "build/readme"
WIDE = (900, 470)  # points: a README column, and pictures are drawn at twice that
CORNER = 14
FPS = 25


def rounded(size, radius):
    """A mask with round corners, smooth because it's shrunk from four times the size."""
    mask = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] * 4 - 1, size[1] * 4 - 1), radius * 4, fill=255)
    return mask.resize(size, Image.LANCZOS)


def report(path, note=""):
    print(f"{path.relative_to(REPO)}: {path.stat().st_size / 1e6:.2f} MB{note}")


def save(image, name, scale=2):
    """One picture, with round corners."""
    image = image.convert("RGB")
    image.putalpha(rounded(image.size, CORNER * scale))
    out = MEDIA / f"{name}.webp"
    image.save(out, quality=88, method=6)
    report(out)


def save_film(frames, name, quality):
    """An endless film from (picture, milliseconds) pairs. Pictures already have their corners."""
    pictures, times = zip(*frames)
    out = MEDIA / f"{name}.webp"
    pictures[0].save(out, save_all=True, append_images=pictures[1:], duration=list(times), loop=0,
                     quality=quality, method=4, allow_mixed=False)
    report(out, f", {sum(times) / 1000:.1f} s")


# MARK: - The campus


def hero():
    """The middle of campus, half of it whole and half cut open."""
    camera = "43.4711,-80.5433,560,20,58"
    folder = WORK / "hero"
    draw_campus(folder, WIDE, {"street": f"{camera},0", "path": f"{camera},1"})
    street, path = (Image.open(folder / f"{name}.png").convert("RGB") for name in ("street", "path"))
    width, height = street.size
    cut = Image.new("L", (width * 2, height * 2), 0)
    ImageDraw.Draw(cut).polygon([(width * 1.18, 0), (width * 2, 0), (width * 2, height * 2), (width * 0.82, height * 2)], fill=255)
    street.paste(path, (0, 0), cut.resize((width, height), Image.LANCZOS))
    save(street, "hero")


def floors():
    """QNC from the outside, then cut open and shown floor by floor. Nothing moves between the
    changes, so only they take frames."""
    camera = "43.47125,-80.54411,205,40,56"
    levels = ["1", "2", "3", "4", "5"]
    views, order = {}, []

    def frame(reveal, floor, milliseconds):
        name = f"r{reveal:.3f}-{floor.replace('+', 'u')}"
        views[name] = f"{camera},{reveal:.3f},QNC:{floor}"
        order.append((name, milliseconds))

    step = round(1000 / FPS)

    def cut(floor, down):
        count = 24
        for i in range(1, count):
            t = ease(i / count)
            frame(t if down else 1 - t, floor, step)

    frame(0, levels[0], 1300)
    cut(levels[0], down=True)
    for i, level in enumerate(levels):
        frame(1, level, 950)
        if i + 1 < len(levels):
            for j in range(1, 12):
                frame(1, f"{level}+{ease(j / 12):.3f}", step)
    cut(levels[-1], down=False)

    folder = WORK / "floors"
    draw_campus(folder, WIDE, views)
    size = (WIDE[0] * 3 // 2, WIDE[1] * 3 // 2)
    corners = rounded(size, CORNER * 3 // 2)
    pictures = {}
    for name in views:
        picture = Image.open(folder / f"{name}.png").convert("RGB").resize(size, Image.LANCZOS)
        picture.putalpha(corners)
        pictures[name] = picture
    save_film([(pictures[name], time) for name, time in order], "floors", quality=62)


def details():
    """Close-ups: the goose on Dana Porter's roof, a flock with the one-legged goose, and a train
    going under the bridge to E5."""
    size = (440, 330)
    folder = WORK / "details"
    # The number that scatters the geese puts them elsewhere once the lawns change. Try others then.
    flock = 43.467232, -80.541612
    said = draw_campus(folder, size, {
        "lookout": "43.470690,-80.542699,123.6,353.6,70,0,perch:42",
        "flock": f"{flock[0]},{flock[1]},17,300,72,0,geese:953",
    })
    one = [tuple(map(float, line.split()[2].split(","))) for line in said.splitlines() if line.startswith("goose oneLegged")]
    if not any(abs(lat - flock[0]) < 5e-5 and abs(lon - flock[1]) < 5e-5 for lat, lon in one):
        raise SystemExit(f"the one-legged goose isn't in the picture: it's at {one}")
    for name in ("lookout", "flock"):
        save(Image.open(folder / f"{name}.png"), name)
    # A train takes this long from the bridge to a stop at the station, played twice as fast.
    camera, start, end, fps = "43.47252,-80.54045,150,300,66", 37, 61, 16
    count = (end - start) * fps // 2
    draw_campus(folder, size, {f"train-{i:03}": f"{camera},0,train:{start + 2 * i / fps:.3f}" for i in range(count)})
    corners = rounded(size, CORNER)
    frames = []
    for i in range(count):
        picture = Image.open(folder / f"train-{i:03}.png").convert("RGB").resize(size, Image.LANCZOS)
        picture.putalpha(corners)
        frames.append((picture, 1000 // fps))
    frames[-1] = (frames[-1][0], 1500)
    save_film(frames, "train", quality=80)


# MARK: - Routes

# How each route is drawn: its color, and where its label goes in points.
ROUTES = {
    "Fastest": ("#C0C5D3", (120, 207)),
    "Balanced": ("#FFFFFF", (604, 160)),
    "Most indoor": ("#FED34C", (346, 398)),
}
FONT = "/System/Library/Fonts/SFNS.ttf"  # the app's own


def dashed(path, on, off):
    """The pieces of a line that a dash pattern leaves."""
    pieces, piece, left, drawing = [], [path[0]], on, True
    for a, b in zip(path, path[1:]):
        length = math.dist(a, b)
        while length > left:
            t = left / length
            a = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            length -= left
            if drawing:
                pieces.append(piece + [a])
            piece, drawing = [a], not drawing
            left = on if drawing else off
        left -= length
        piece.append(b)
    return pieces + ([piece] if drawing else [])


def routes():
    """The routes from SLC to E5, found by the app's router and drawn over the Path Map."""
    folder = WORK / "routes"
    folder.mkdir(parents=True, exist_ok=True)
    found = folder / "routes.json"
    run("swift", "test", "--package-path", REPO / "Packages/WatPathKit", "--filter", "ReadmeRoutes", "--quiet",
        env=dict(os.environ, README_ROUTES=str(found)), stdout=subprocess.DEVNULL)
    found = json.loads(found.read_text())
    points = folder / "points.json"
    points.write_text(json.dumps([point for route in found for span in route["spans"] for point in span["points"]]))
    # Every building is open where the route that goes through most of them walks.
    open_at = {code: floor for route in found for code, floor in route["floors"].items()}
    levels = ",".join(f"{code}:{floor}" for code, floor in open_at.items())
    draw_campus(folder, WIDE, {"map": f"43.47200,-80.54255,520,352,50,1,{levels}"}, "--points", points)
    picture = Image.open(folder / "map.png").convert("RGB")
    places = iter(json.loads((folder / "map.json").read_text()))
    over = 2  # drawn this much larger, then shrunk, for smooth edges
    scale = 2 * over
    ink = Image.new("RGBA", (picture.width * over, picture.height * over), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ink)

    def stroke(path, width, fill):
        r = width * scale / 2
        draw.line(path, fill=fill, width=round(width * scale))
        for x, y in path:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    font = ImageFont.truetype(FONT, 14 * scale)
    font.set_variation_by_axes([100, 15, 400, 650])
    for route in found:
        color, _ = ROUTES[route["label"]]
        spans = [(span["kind"], [tuple(v * scale for v in next(places)) for _ in span["points"]]) for span in route["spans"]]
        # A line inside, and dashes outside.
        pieces = [piece for kind, line in spans for piece in (dashed(line, 9 * scale, 7 * scale) if kind == "outdoor" else [line])]
        for width, fill in ((7.5, "#15161D"), (4, color)):
            for piece in pieces:
                stroke(piece, width, fill)
    for route in found:  # over all of the lines
        color, (x, y) = ROUTES[route["label"]]
        minutes, inside = route["minutes"], round(100 * route["inside"] / route["distance"])
        draw.text((x * scale, y * scale), f"{minutes} min, {'all' if inside == 100 else f'{inside}%'} inside", font=font, fill=color,
                  stroke_width=3 * over, stroke_fill="#23252F")
    ink = ink.resize(picture.size, Image.LANCZOS)
    picture.paste(ink, (0, 0), ink)
    save(picture, "routes")
    for route in found:
        print(f"  {route['label']}: {route['minutes']} min, {route['distance']:.0f} m, {route['inside'] / route['distance']:.0%} inside, via {', '.join(route['buildings'])}")


# MARK: - The phones

PHONE = (480, 1042)  # the screen in a clip, in pixels
BEZEL = 11
CLIP_FPS = 16
# Each clip is pieces of the recording, played one after another:
# (from scene, seconds after it, to scene, seconds after it, how fast).
CLIPS = {
    "search": [("search", 0.3, "card", 2.0, 1.5), ("card", 2.0, "story", 2.4, 1.25)],
    "choose": [("directions", 3.9, "directions", 6.4, 1.2), ("directions", 7.6, "routes", 0.0, 2),
               ("routes", 0.0, "navigation", -0.2, 1.3)],
    "walk": [("walk", 0.0, "arrived", 1.5, 1.8)],
}


def phone(name):
    times = scene_times()
    clip = WORK / f"steady-{PHONE[0]}.mp4"
    if not clip.exists() or clip.stat().st_mtime < (REPO / "build/demo/raw.mov").stat().st_mtime:
        steady(clip, *PHONE, 60)
    size = (PHONE[0] + 2 * BEZEL, PHONE[1] + 2 * BEZEL)
    radius = 67
    body = Image.new("RGB", size, "#0B0B0D")
    edge = ImageDraw.Draw(body)
    edge.rounded_rectangle((1, 1, size[0] - 2, size[1] - 2), radius + BEZEL - 1, outline="#4A4A50", width=2)
    outside, screen = rounded(size, radius + BEZEL), rounded(PHONE, radius)
    frames = []
    with tempfile.TemporaryDirectory() as folder:
        for i, (a, da, b, db, speed) in enumerate(CLIPS[name]):
            start, end = times[a] + da, times[b] + db
            ffmpeg("-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", clip,
                   "-vf", f"setpts=PTS/{speed},fps={CLIP_FPS}", pathlib.Path(folder) / f"{i}-%05d.png")
        last = None
        for path in sorted(pathlib.Path(folder).glob("*.png")):
            shot = Image.open(path).convert("RGB")
            if last is not None and still(last, shot):
                frames[-1][1] += 1000 // CLIP_FPS
                continue
            last = shot
            picture = body.copy()
            picture.paste(shot, (BEZEL, BEZEL), screen)
            picture.putalpha(outside)
            frames.append([picture, 1000 // CLIP_FPS])
    # Long waits say nothing, so they're cut short, but the end is held.
    frames = [(picture, min(time, 1400)) for picture, time in frames]
    frames[-1] = (frames[-1][0], 1800)
    save_film(frames, name, quality=48)


def still(a, b):
    """Whether two shots look the same."""
    difference = ImageChops.difference(a, b).convert("L").resize((70, 152), Image.BOX)
    return difference.getextrema()[1] < 3


PICTURES = {"hero": hero, "floors": floors, "routes": routes, "details": details,
            **{name: (lambda name=name: phone(name)) for name in CLIPS}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+", choices=PICTURES, metavar="name", help=", ".join(PICTURES))
    args = parser.parse_args()
    MEDIA.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    for name in args.only or PICTURES:
        PICTURES[name]()


if __name__ == "__main__":
    main()
