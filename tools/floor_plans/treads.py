"""Finds flights of stairs in a sheet's own lines: rows of treads.

A tread is a line about as wide as a person, with the next one a step away and nearly parallel.
Nothing else on a plan comes in rows like that, so this works on sheets with no layers too, and
around the bends of a spiral.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import MultiPoint, Polygon
from shapely.ops import unary_union
from sheet import Fit, Sheet

WIDTH = (0.75, 4.5)  # meters a tread is long
STEP = (0.17, 0.5)  # and from the next one
BEND = 16.0  # degrees between two treads of a winding stair
FEWEST = 5
SAME = 0.07  # lines closer than this draw one tread's nosing
SHORTEST = 0.9  # meters a flight runs, and at least this share of its width
SQUATTEST = 0.35


@dataclass
class Row:
    shape: Polygon
    heading: float  # the way it climbs or its opposite, in degrees
    straight: bool


def lines(sheet: Sheet, fit: Fit) -> tuple[np.ndarray, np.ndarray]:
    """Every line that could be a tread: its middle, and half of it as a vector."""
    segments = []
    for stroke in sheet.strokes:
        if stroke.kind in ("door", "window", "elevator") or stroke.filled:
            continue
        points = fit(np.array(stroke.points, float))
        steps = np.hypot(*np.diff(points, axis=0).T)
        # A tread is a line, not a side of something bigger or a piece of a curve.
        if len(points) < 7 or steps.max() > WIDTH[0]:
            segments += [(a, b) for a, b, s in zip(points, points[1:], steps) if WIDTH[0] < s < WIDTH[1]]
    if not segments:
        return np.zeros((0, 2)), np.zeros((0, 2))
    ends = np.array(segments)
    middles, halves = ends.mean(1), (ends[:, 1] - ends[:, 0]) / 2
    kept: list[int] = []
    tree = cKDTree(middles)
    dropped = np.zeros(len(middles), bool)
    for i in range(len(middles)):
        if dropped[i]:
            continue
        kept.append(i)
        dropped[tree.query_ball_point(middles[i], SAME)] = True
    return middles[kept], halves[kept]


def rows(sheet: Sheet, fit: Fit) -> list[Row]:
    middles, halves = lines(sheet, fit)
    if len(middles) < FEWEST:
        return []
    lengths = np.hypot(*halves.T)
    along = halves / lengths[:, None]
    graph = nx.Graph()
    for i, j in cKDTree(middles).query_pairs(STEP[1] + 0.35):
        between = middles[j] - middles[i]
        parallel = abs(float(along[i] @ along[j]))
        # Across the treads they're a step apart, and along them hardly at all.
        step, slip = abs(between[0] * along[i][1] - between[1] * along[i][0]), abs(float(between @ along[i]))
        alike = min(lengths[i], lengths[j]) > 0.7 * max(lengths[i], lengths[j])
        if parallel > math.cos(math.radians(BEND)) and STEP[0] < step < STEP[1] and slip < 0.3 and alike:
            graph.add_edge(i, j, step=step)
    found = []
    for group in nx.connected_components(graph):
        steps = np.array([d for _, _, d in graph.subgraph(group).edges(data="step")])
        if len(group) < FEWEST or np.std(steps[steps < 1.5 * np.median(steps)]) > 0.2 * np.median(steps):
            continue
        corners = {i: [middles[i] - halves[i], middles[i] + halves[i]] for i in group}
        shape = unary_union([MultiPoint(corners[i] + corners[j]).convex_hull for i, j in graph.subgraph(group).edges])
        shape = max(getattr(shape, "geoms", [shape]), key=lambda part: part.area)
        if shape.geom_type != "Polygon":
            continue
        members = list(group)
        doubled = 2 * np.arctan2(along[members][:, 1], along[members][:, 0])
        across = math.degrees(math.atan2(np.sin(doubled).sum(), np.cos(doubled).sum())) / 2
        turning = math.hypot(np.sin(doubled).mean(), np.cos(doubled).mean())
        run = shape.area / (2 * float(np.mean(lengths[members])))
        if run < max(SHORTEST, SQUATTEST * 2 * float(np.mean(lengths[members]))):
            continue
        found.append(Row(shape.buffer(0), (across + 90) % 180, turning > 0.97))
    return found
