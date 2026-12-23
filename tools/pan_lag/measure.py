#!/usr/bin/env python3
"""How far the campus trails Apple's map while the Street Map pans.

Give it a screen recording of AppUITests/PanLag.swift. It follows one patch of Apple's map
and one of ours through every frame, and compares how far each has moved.

    tools/pan_lag/measure.py recording.mov

On an iPhone, record with `xcrun devicectl device capture screenrecording`. That keeps every
frame, so say when the map is at rest before it pans, and how wide the screen is:

    tools/pan_lag/measure.py recording.mp4 --start 14 --points 390
"""
import argparse
import subprocess

import cv2
import numpy as np

WIDTH = 804  # what every frame is scaled to
# x, y, width, height in pixels at rest: roads and lawns west of campus, and buildings on it.
APPLE = (20, 1010, 250, 330)
CAMPUS = (420, 960, 250, 330)
PAUSE = 2.5  # seconds
REACH = 150  # the farthest either moves from one frame to the next


def frames(path, start):
    """The frames from `start` on, when the map is at rest before it pans. Without one, that's
    the last long pause: the Simulator only records a frame when something changes."""
    times = [float(stamp.strip(",")) for stamp in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "frame=pts_time", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True,
    ).stdout.split()]
    if start is None:
        first = max(i for i, (a, b) in enumerate(zip(times, times[1:])) if b - a > PAUSE)
    else:
        first = next(i for i, time in enumerate(times) if time >= start)
    video = cv2.VideoCapture(path)
    for index, time in enumerate(times):
        if index < first:
            video.grab()
            continue
        ok, image = video.read()
        if not ok:
            return
        height = round(image.shape[0] * WIDTH / image.shape[1])
        yield time, cv2.cvtColor(cv2.resize(image, (WIDTH, height), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)


class Tracker:
    """Follows a patch by where it matches best, to a fraction of a pixel."""

    def __init__(self, image, box):
        x, y, w, h = box
        self.patch, self.home, self.at = image[y:y + h, x:x + w], np.array([x, y], float), np.array([x, y])

    def find(self, image):
        h, w = self.patch.shape
        x0, y0 = np.maximum(self.at - REACH, 0)
        x1, y1 = min(self.at[0] + REACH + w, image.shape[1]), min(self.at[1] + REACH + h, image.shape[0])
        if x1 - x0 < w or y1 - y0 < h:
            return None, 0
        scores = cv2.matchTemplate(image[y0:y1, x0:x1], self.patch, cv2.TM_CCOEFF_NORMED)
        _, best, _, (x, y) = cv2.minMaxLoc(scores)

        def between(a, b, c):
            return 0 if a - 2 * b + c == 0 else 0.5 * (a - c) / (a - 2 * b + c)

        dx = between(*scores[y, x - 1:x + 2]) if 0 < x < scores.shape[1] - 1 else 0
        dy = between(*scores[y - 1:y + 2, x]) if 0 < y < scores.shape[0] - 1 else 0
        if best > 0.6:
            self.at = np.array([x0 + x, y0 + y])
        return np.array([x0 + x + dx, y0 + y + dy]) - self.home, best


def track(path, start=None, points=402):
    trackers, rows = None, []
    for time, image in frames(path, start):
        if trackers is None:
            trackers = [Tracker(image, APPLE), Tracker(image, CAMPUS)]
        (a, sa), (b, sb) = (t.find(image) for t in trackers)
        if a is not None and b is not None and min(sa, sb) > 0.6:
            if rows and time <= rows[-1][0]:
                rows.pop()  # two frames with one time: the later is what stayed up
            rows.append((time, a[0] * points / WIDTH, b[0] * points / WIDTH))
    return np.array(rows)


def summary(rows):
    time, apple, campus = rows.T
    gap = campus - apple
    speed = np.gradient(apple, time)
    moving = np.abs(speed) > 60
    # The delay that best explains the gap: ours is where Apple's was this long ago.
    delays = np.arange(-0.03, 0.1, 0.001)
    errors = [np.sqrt(np.mean((np.interp(time[moving] - d, time, apple) - campus[moving]) ** 2)) for d in delays]
    best = int(np.argmin(errors))
    print(f"{len(rows)} frames, {moving.sum()} moving, top speed {np.abs(speed).max():.0f} pt/s")
    print(f"off by {np.sqrt(np.mean(gap[moving] ** 2)):.1f} pt (RMS), {np.abs(gap).max():.1f} pt at worst")
    print(f"{abs(delays[best]) * 1000:.0f} ms {'behind' if delays[best] > 0 else 'ahead'}, leaving {errors[best]:.1f} pt unexplained")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("recording")
    parser.add_argument("--start", type=float, help="seconds in, with the map at rest before it pans")
    parser.add_argument("--points", type=float, default=402, help="the screen's width in points")
    options = parser.parse_args()
    summary(track(options.recording, options.start, options.points))
