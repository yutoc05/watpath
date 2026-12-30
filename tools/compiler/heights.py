"""How high every floor is, in meters above the ground, so the campus can be drawn standing up.

Nobody publishes this, but it's nearly settled by what is known: storeys are about as tall as
each other, a bridge is level from one end to the other, and people walk in at ground level. That
settles the floors that bridges join. A building's other floors then make room under its roofs.
"""

from __future__ import annotations

import math

import numpy as np
from floors import ordinal

STOREY = 4.2  # meters from one floor to the next, unless something says otherwise
SHORTEST = 3.0  # what a storey may be squeezed to
MEZZANINE = 2.6  # a half floor may be this close to its neighbors
ON_THE_GROUND = 0.35  # how firmly a ground floor sits at 0, against a storey's height
HEADROOM = 2.4  # meters from a floor to the roof over it, at the least
UNDER_ROOF = 3.0  # how firmly a roof holds a floor down
FIRMLY = 50  # how firmly what's settled stays

Level = tuple[str, str]  # a building and one of its floors


def ground_floors(buildings: list[dict], connections: list[dict]) -> dict[str, str]:
    """The floor most people walk into: the lowest numbered one that no tunnel reaches,
    unless inventory.json names another."""
    tunnels = {(e["building"], f) for c in connections if c["kind"] == "tunnel" for e in c["ends"] for f in e["floors"]}
    found = {}
    for b in buildings:
        names = [f["name"] for f in b["floors"]]
        found[b["code"]] = b.get("ground") or next((n for n in names if n.isdigit() and (b["code"], n) not in tunnels), names[0])
    return found


def solve(buildings: list[dict], connections: list[dict], roofs: dict[Level, float] | None = None) -> dict[Level, float]:
    """A height for every floor of every building. `roofs` are how high the roof over a floor is, by floor."""
    storeys = {b["code"]: [f["name"] for f in b["floors"]] for b in buildings}
    group: dict[Level, Level] = {(code, name): (code, name) for code, names in storeys.items() for name in names}

    def root(level: Level) -> Level:
        while group[level] != level:
            level = group[level]
        return level

    # Floors that a bridge, tunnel or link joins are one floor.
    for connection in connections:
        ends = connection["ends"]
        for index in range(min((len(e["floors"]) for e in ends if e["floors"]), default=0)):
            joined = [(e["building"], e["floors"][index]) for e in ends if index < len(e["floors"])]
            for other in joined[1:]:
                group[root(other)] = root(joined[0])

    slots = {level: i for i, level in enumerate(sorted({root(level) for level in group}))}
    slot = {level: slots[root(level)] for level in group}
    rows, values = [], []

    def equation(terms: list[tuple[Level, float]], value: float, weight: float) -> None:
        row = np.zeros(len(slots))
        for level, factor in terms:
            row[slot[level]] += factor * weight
        rows.append(row)
        values.append(value * weight)

    steps = []
    for code, names in storeys.items():
        for below, above in zip(names, names[1:]):
            rise = rises(below, above)
            steps.append(((code, below), (code, above), rise))
            equation([((code, above), 1), ((code, below), -1)], rise, 1)
    grounds = ground_floors(buildings, connections)
    for level in grounds.items():
        equation([(level, 1)], 0, ON_THE_GROUND)

    height = settled(slot, rows, values, steps)
    joined = {(e["building"], f) for c in connections for e in c["ends"] for f in e["floors"]}
    tied = {code for code, _ in joined}
    for level in joined | {level for level in grounds.items() if level[0] not in tied}:
        equation([(level, 1)], height[level], FIRMLY)
    # A floor that ends up too close to its roof, or over it, comes down.
    for level, roof in (roofs or {}).items():
        if level not in joined and height[level] > roof - HEADROOM + 0.01:
            equation([(level, 1)], roof - HEADROOM, UNDER_ROOF)
    return {level: round(z, 2) for level, z in settled(slot, rows, values, steps).items()}


def settled(slot: dict[Level, int], rows: list, values: list, steps: list) -> dict[Level, float]:
    """The heights that come closest to all the equations. Least squares may still squeeze a storey
    flat, so any that are too short are held at the least."""
    held: dict[tuple, float] = {}
    each = np.eye(len(rows[0]))
    for _ in range(len(steps) + 1):
        least_rises = [FIRMLY * (each[slot[above]] - each[slot[below]]) for below, above in held]
        solved = np.linalg.lstsq(np.vstack([*rows, *least_rises]), np.array([*values, *(FIRMLY * least for least in held.values())]), rcond=None)[0]
        height = {level: float(solved[i]) for level, i in slot.items()}
        short = [
            (below, above, least)
            for below, above, rise in steps
            if height[above] - height[below] < (least := min(SHORTEST, rise) if rise > MEZZANINE else rise * 0.9) - 0.01 and (below, above) not in held
        ]
        if not short:
            break
        held.update({(below, above): least for below, above, least in short})
    return height


def rises(below: str, above: str) -> float:
    """Meters from one floor to the next one up. A penthouse is one storey above the last floor."""
    low, high = ordinal(below), ordinal(above)
    return STOREY if math.isinf(high) else max(MEZZANINE, STOREY * min(high - low, 1.5))
