#!/usr/bin/env python3
"""Turns the walkthrough that record.py captured into the demo video.

It opens on a flight over the campus, drawn by the app's own renderer. Then come the scenes
DemoTour marked in the Simulator recording, in a phone with a caption beside it, and last the
app's icon (ending.html). Pages are drawn by render.mjs in headless Chrome; ffmpeg does the rest.

    tools/demo/make_video.py [--out docs/media/demo.mp4]
"""
import argparse
import pathlib
import shutil
import subprocess
import urllib.parse

from common import DEMO as WORK, TOOLS, draw_campus, duration, ease, ffmpeg, run, scene_times, steady

FPS = 60
SIZE = (1920, 1080)
# Where the screen sits on stage.html, which draws the frame around it.
PHONE = dict(x=430, y=50, width=450, height=980, radius=68)
FADE = 0.35

# (from scene, seconds after it, to scene, seconds after it, caption)
SEGMENTS = [
    ("street", -1.0, "search", 0.0, "street"),
    ("search", 0.0, "card", 1.6, "search"),
    ("card", 1.6, "pathMap", 0.0, "story"),
    ("pathMap", 0.0, "directions", 0.0, "path"),
    ("directions", 0.0, "routes", 0.0, "directions"),
    ("routes", 0.0, "navigation", 0.0, "routes"),
    ("navigation", 0.0, "arrived", 1.8, "navigation"),
]
CAPTIONS = {
    "street": ("The campus in 3D", "Drawn from scratch, building by building."),
    "search": ("Search for a room", "Or a code, a nickname, or what\u2019s inside."),
    "story": ("Read a story", "Place cards end with a bit of campus history."),
    "path": ("Look inside", "The same view, cut open and shown floor by floor."),
    "directions": ("Get directions", "From a search, a pin, or where you are."),
    "routes": ("Pick how much is outside", "Seven minutes, or eleven without a coat."),
    "navigation": ("Drag to walk it", "The camera takes the turns, stairs and doors."),
}
# The tour waits on the app between steps, so stretches where nothing moves are cut down
# to HOLD seconds, or longer where there's something to read: a stillness that takes in
# one of these scenes or starts within a second of it. LEAD is kept before the next move.
HOLD = 0.7
LONGER_HOLDS = {"street": 1.6, "card": 1.6, "story": 2.3, "routes": 2.0, "arrived": 1.6}
LEAD = 0.3
FLIGHT = 7.2
OUTRO_HOLD = 1.4
CROSSFADE = 0.5


def render(url, out, *extra):
    run("node", TOOLS / "render.mjs", url, out, *extra)


def page(name, **query):
    url = (TOOLS / name).as_uri()
    return f"{url}?{urllib.parse.urlencode(query)}" if query else url


def stills(clip, start, end):
    """Stretches between start and end, in the clip's seconds, where nothing moves."""
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(clip), "-vf", "freezedetect=n=0.002:d=0.8", "-map", "0:v", "-f", "null", "-"],
        check=True, capture_output=True, text=True,
    ).stderr
    marks = [float(line.split(":")[-1]) for line in log.splitlines() if "freeze_start" in line or "freeze_end" in line]
    if len(marks) % 2:
        marks.append(duration(clip))
    return [(max(a, start), min(b, end)) for a, b in zip(marks[::2], marks[1::2]) if b > start and a < end]


def cut_phone(times):
    """The recording's scenes back to back, at the phone's size, and each caption's span."""
    clip = steady(WORK / "steady.mp4", PHONE["width"], PHONE["height"], FPS)
    ranges = [(times[a] + da, times[b] + db, caption) for a, da, b, db, caption in SEGMENTS]
    removed = []
    for still_start, still_end in stills(clip, ranges[0][0], ranges[-1][1]):
        hold = next((value for scene, value in LONGER_HOLDS.items()
                     if still_start <= times[scene] <= still_end or 0 <= still_start - times[scene] < 1.0), HOLD)
        if still_end - still_start > hold:
            removed.append((still_start + hold - LEAD, still_end - LEAD))
    pieces = []
    for a, b, caption in ranges:
        for cut_start, cut_end in removed:
            if cut_end <= a or cut_start >= b:
                continue
            if cut_start > a:
                pieces.append((a, cut_start, caption))
            a = max(a, cut_end)
        if b - a > 1 / FPS:
            pieces.append((a, b, caption))
    trims, spans, clock = [], [], 0.0
    for i, (a, b, caption) in enumerate(pieces):
        trims.append(f"[in{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[s{i}]")
        if spans and spans[-1][0] == caption:
            spans[-1][2] = clock + (b - a)
        else:
            spans.append([caption, clock, clock + (b - a)])
        clock += b - a
    branches = "".join(f"[in{i}]" for i in range(len(pieces)))
    joined = "".join(f"[s{i}]" for i in range(len(pieces)))
    graph = f"[0:v]split={len(pieces)}{branches};" + ";".join(trims) + f";{joined}concat=n={len(pieces)}:v=1:a=0,format=yuv420p[out]"
    phone = WORK / "phone.mp4"
    ffmpeg("-i", clip, "-filter_complex", graph, "-map", "[out]",
           "-c:v", "libx264", "-crf", "12", "-preset", "medium", phone)
    return phone, spans


def stage_and_captions(spans):
    stage = WORK / "stage.png"
    render(page("stage.html"), stage)
    mask = WORK / "mask.png"
    render(
        "data:text/html," + urllib.parse.quote(
            f'<body style="margin:0;background:#000"><div style="width:{PHONE["width"]}px;height:{PHONE["height"]}px;'
            f'border-radius:{PHONE["radius"]}px;background:#fff"></div></body>'),
        mask, "--size", f"{PHONE['width']}x{PHONE['height']}",
    )
    captions = {}
    for key in {span[0] for span in spans}:
        title, body = CAPTIONS[key]
        captions[key] = WORK / f"caption-{key}.png"
        render(page("caption.html", title=title, body=body), captions[key], "--transparent")
    return stage, mask, captions


def compose_main(phone, spans, stage, mask, captions):
    length = duration(phone)
    inputs = ["-loop", "1", "-t", f"{length:.3f}", "-i", stage, "-i", phone,
              "-loop", "1", "-t", f"{length:.3f}", "-i", mask]
    graph = ["[2:v]format=gray[mask]", "[1:v][mask]alphamerge[screen]",
             f"[0:v][screen]overlay={PHONE['x']}:{PHONE['y']}:shortest=1[v0]"]
    for i, (key, start, end) in enumerate(spans):
        inputs += ["-loop", "1", "-t", f"{length:.3f}", "-i", captions[key]]
        fade_in = max(start, 0)
        graph.append(
            f"[{3 + i}:v]format=rgba,fade=t=in:st={fade_in:.3f}:d={FADE}:alpha=1,"
            f"fade=t=out:st={end - FADE:.3f}:d={FADE}:alpha=1[c{i}]"
        )
        graph.append(f"[v{i}][c{i}]overlay=0:0:enable='between(t,{start:.3f},{end:.3f})'[v{i + 1}]")
    graph.append(f"[v{len(spans)}]fps={FPS},format=yuv420p[out]")
    main = WORK / "main.mp4"
    ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[out]",
           "-c:v", "libx264", "-crf", "12", "-preset", "medium", main)
    return main


def flight():
    """Coming down over the campus as the cut comes down through its buildings."""
    frames = WORK / "flight"
    shutil.rmtree(frames, ignore_errors=True)
    count = round(FLIGHT * FPS)

    def view(i):
        t = i / (count - 1)
        near = ease(t * 0.9 + 0.05)

        def along(a, b):
            return a + (b - a) * near

        reveal = ease((t * FLIGHT - 3.0) / 1.5)
        return (f"{along(43.4704, 43.4712):.6f},{along(-80.5440, -80.5432):.6f},{along(1150, 520):.2f},"
                f"{along(-14, 22):.3f},{along(62, 57):.3f},{reveal:.4f}")

    draw_campus(frames, SIZE, {f"frame-{i:04}": view(i) for i in range(count)})
    clip = WORK / "flight.mp4"
    ffmpeg("-framerate", FPS, "-i", frames / "frame-%04d.png", "-vf", f"scale={SIZE[0]}:{SIZE[1]}:flags=lanczos,format=yuv420p",
           "-c:v", "libx264", "-crf", "12", "-preset", "medium", clip)
    return clip


def outro(tagline):
    frames = WORK / "outro"
    shutil.rmtree(frames, ignore_errors=True)
    render(page("ending.html", tagline=tagline), frames, "--frames", FPS)
    clip = WORK / "outro.mp4"
    ffmpeg("-framerate", FPS, "-i", frames / "frame-%04d.png",
           "-vf", f"tpad=stop_mode=clone:stop_duration={OUTRO_HOLD},format=yuv420p",
           "-c:v", "libx264", "-crf", "12", "-preset", "medium", clip)
    return clip


def finish(opening, main, ending, out):
    a, b = duration(opening), duration(main)
    graph = (
        f"[0:v]settb=AVTB,fps={FPS}[i];[1:v]settb=AVTB,fps={FPS}[m];[2:v]settb=AVTB,fps={FPS}[o];"
        f"[i][m]xfade=transition=fade:duration={CROSSFADE}:offset={a - CROSSFADE:.3f}[im];"
        f"[im][o]xfade=transition=fade:duration={CROSSFADE}:offset={a + b - 2 * CROSSFADE:.3f},format=yuv420p[out]"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg("-i", opening, "-i", main, "-i", ending, "-filter_complex", graph, "-map", "[out]",
           "-c:v", "libx264", "-preset", "slow", "-crf", "23", "-profile:v", "high", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-an", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tagline", default="See inside Waterloo.")
    parser.add_argument("--out", type=pathlib.Path, default=WORK / "watpath-demo.mp4")
    args = parser.parse_args()
    phone, spans = cut_phone(scene_times())
    stage, mask, captions = stage_and_captions(spans)
    finish(flight(), compose_main(phone, spans, stage, mask, captions), outro(args.tagline), args.out.resolve())
    print(f"{args.out}: {duration(args.out):.1f} s, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
