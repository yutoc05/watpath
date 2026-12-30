"""What the demo video and the README's pictures share: running tools, the Simulator
recording's scenes, and drawing the campus with the app's own renderer."""
import json
import pathlib
import subprocess
from concurrent.futures import ThreadPoolExecutor

REPO = pathlib.Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools/demo"
DEMO = REPO / "build/demo"


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def ffmpeg(*args):
    run("ffmpeg", "-loglevel", "error", "-y", *args)


def duration(path):
    return float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path,
                     capture_output=True, text=True).stdout)


def scene_times():
    """When each of the tour's scenes started, in the recording's seconds."""
    started = json.loads((DEMO / "recording.json").read_text())["started"]
    return {scene["name"]: scene["time"] - started for scene in json.loads((DEMO / "scenes.json").read_text())}


def steady(out, width, height, fps):
    """The recording at a steady frame rate, on its true clock.

    The Simulator writes a frame only when the screen changes, and its presentation times
    are slightly out of order, so ffmpeg would otherwise fall back on decode times, which
    run about four seconds behind. +igndts makes it keep the presentation times."""
    ffmpeg("-fflags", "+igndts", "-i", DEMO / "raw.mov",
           "-vf", f"fps={fps},scale={width}:{height}:flags=lanczos,format=yuv420p",
           "-c:v", "libx264", "-crf", "8", "-preset", "fast", out)
    return out


def draw_campus(out, size, views, *options, jobs=3):
    """Draws views of the 3D campus as PNGs, twice as large as size, with tools/scene_preview.

    views maps each picture's name to what scene-preview takes: a camera, how far the cut has
    come down, and floors, trains and geese. Returns what it printed, like where the geese are."""
    package = REPO / "tools/scene_preview"
    build = ["swift", "build", "-c", "release", "--package-path", package]
    run(*build, stdout=subprocess.DEVNULL)
    tool = pathlib.Path(run(*build, "--show-bin-path", capture_output=True, text=True).stdout.strip()) / "scene-preview"
    out.mkdir(parents=True, exist_ok=True)
    arguments = [f"{name}={view}" for name, view in views.items()]
    batches = [batch for batch in (arguments[i::jobs] for i in range(jobs)) if batch]
    with ThreadPoolExecutor(jobs) as pool:
        draw = lambda batch: run(tool, out, "--size", f"{size[0]}x{size[1]}", *options, *batch, capture_output=True, text=True).stdout
        return "".join(pool.map(draw, batches))


def ease(t):
    """Smoothstep, from 0 to 1."""
    t = min(max(t, 0), 1)
    return t * t * (3 - 2 * t)
