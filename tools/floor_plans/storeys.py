"""How much of a building each floor covers: upper floors are often smaller than the ground's."""

from __future__ import annotations

import cv2
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
from halls import drawn as shaded
from spaces import Spaces
from tidy import PIXELS_PER_METER, clean
from walls import outline

SMALLEST = 25.0  # square meters: less is a stray mark, not a storey
WIDEST_OPENING = 2.6  # meters of outer wall a sheet may leave open, for a door


def storey(spaces: Spaces, building, whole: bool = False, roof=(), rooms=()) -> list[Polygon]:
    """What the drawing's outer walls go around, within the building's mapped outline. Mapped
    outlines are surveyed and drawings are only fitted, so a floor that nearly fills its outline
    takes all of it. So does a `whole` one, whose drawing leaves its outer walls too open to follow,
    and only the `rooms` do where the rest can be. What stands on the `roof` beside it, like
    skylights, isn't part of it."""
    if whole:
        return [p for p in getattr(building, "geoms", [building])]
    walls = (spaces.walls > 0).astype(np.uint8)
    size = int(WIDEST_OPENING * PIXELS_PER_METER) | 1
    pad = size + 2
    solid = walls | shaded(spaces, rooms)
    drawn = cv2.copyMakeBorder(solid & spaces.inside | (spaces.labels > 0).astype(np.uint8), pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    shut = cv2.morphologyEx(drawn, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    outside = shut.copy()
    cv2.floodFill(outside, None, (0, 0), 2)
    built = (outside != 2).astype(np.uint8)[pad:-pad, pad:-pad] & spaces.inside & (1 - shaded(spaces, roof))
    built = cv2.morphologyEx(built, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    if built.sum() > 0.93 * spaces.inside.sum():
        return [p for p in getattr(building, "geoms", [building])]
    built = clean(built, spaces.directions, spaces.inside)
    shapes = []
    for contour in cv2.findContours(built, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        if cv2.contourArea(contour) < SMALLEST * PIXELS_PER_METER**2:
            continue
        ring = [(spaces.origin[0] + (x + 0.5) / PIXELS_PER_METER, spaces.origin[1] - (y + 0.5) / PIXELS_PER_METER) for x, y in contour[:, 0]]
        shapes.append(outline(Polygon(ring).buffer(0), spaces.directions))
    # Along the mapped walls it takes the mapped line, so a storey stands flush on the one below.
    whole = unary_union(shapes).buffer(0.8, join_style="mitre").intersection(building)
    inner = unary_union(shapes).union(whole.difference(building.buffer(-1.6, join_style="mitre")))
    return [p for p in getattr(inner.buffer(0), "geoms", [inner.buffer(0)]) if p.area > SMALLEST]
