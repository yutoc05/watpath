"""Halls, stairs and walking lines traced from the university's own floor plans.

Nobody has said the plans may be published, or what's traced from them: the file lives in
data/private, which git ignores, and only on a computer that has the plans. Everything here
is optional. Without the file, or with `compile.py --public`, the campus compiles from what's
in git (tools/floor_plans writes the file; docs/adr/005-3d-campus.md says why).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from floors import ordinal
from issues import Issue

PATH = "data/private/plans.geojson"
# What a floor can have, and how each is drawn.
KINDS = {"storey": "Polygon", "hall": "Polygon", "standing": "Polygon", "void": "Polygon", "door": "LineString", "open": "LineString", "corridor": "LineString"}

Level = tuple[str, str]  # a building and one of its floors


@dataclass
class Floor:
    """One floor of a building, as [lon, lat]: rings for shapes, points for lines."""

    storey: list = field(default_factory=list)  # how much of the building it covers
    hall: list = field(default_factory=list)
    standing: list = field(default_factory=list)  # columns and partitions in the halls
    void: list = field(default_factory=list)  # openings over the floor below
    door: list = field(default_factory=list)
    open: list = field(default_factory=list)  # edges of halls with no wall
    corridor: list = field(default_factory=list)  # where people walk


@dataclass
class Stair:
    """A stair between two floors. `box` is its foot's left and right, then its far right and left,
    and `path` is where people walk: [lon, lat, how far up from 0 to 1]. One that goes around
    something is `along` a line instead, `width` meters wide, and `box` is its outline. If the
    upper floor shows it differently, `above` has that floor's own box, turns, along and width."""

    code: str
    lower: str
    upper: str
    turns: bool  # up to a landing and back
    box: list
    path: list
    along: list = field(default_factory=list)
    width: float = 0.0
    above: dict | None = None

    def ends(self) -> list[tuple[tuple[float, float], Level]]:
        """Where it's stepped onto, on each floor."""
        return [(tuple(self.path[side][:2]), (self.code, name)) for side, name in ((0, self.lower), (-1, self.upper))]


@dataclass
class Plans:
    floors: dict[Level, Floor] = field(default_factory=dict)
    stairs: list[Stair] = field(default_factory=list)
    doors: dict[str, str] = field(default_factory=dict)  # the floor a door opens on, by id, where that isn't the likeliest one

    def of(self, code: str) -> list[str]:
        """The floors of a building that are traced, bottom to top."""
        return sorted((name for c, name in self.floors if c == code), key=ordinal)


def read(document: dict, buildings: list[dict], doors: list[dict], issues: list[Issue]) -> Plans:
    """Everything traced, checked against the floors and doors each building has."""
    known = {b["code"]: {f["name"] for f in b["floors"]} for b in buildings}
    plans = Plans(doors=document.get("doors", {}))
    owners = {door["id"]: door["building"] for door in doors}
    for door, name in plans.doors.items():
        if name not in known.get(owners.get(door), ()):
            issues.append(Issue("error", f"plans.geojson: no door {door!r} on a floor {name!r}"))
    for feature in document.get("features", []):
        properties, geometry = feature["properties"], feature["geometry"]
        kind, code = properties.get("kind"), properties.get("code")
        names = [properties.get("from"), properties.get("to")] if kind == "stairs" else [properties.get("floor")]
        if kind != "stairs" and KINDS.get(kind) != geometry["type"]:
            issues.append(Issue("error", f"plans.geojson: unknown kind {kind!r}, or it's a {geometry['type']}"))
        elif code not in known:
            issues.append(Issue("error", f"plans.geojson: unknown building {code!r}"))
        elif any(name not in known[code] for name in names):
            issues.append(Issue("error", f"plans.geojson: {code} has no floor {' or '.join(map(repr, names))}"))
        elif kind == "stairs":
            plans.stairs.append(Stair(code, *names, properties["turns"], geometry["coordinates"][0][:-1], properties["path"], properties.get("along", []), properties.get("width", 0.0), properties.get("above")))
        else:
            getattr(plans.floors.setdefault((code, names[0]), Floor()), kind).append(geometry["coordinates"])
    for stair in plans.stairs:
        for name in (stair.lower, stair.upper):
            if (stair.code, name) not in plans.floors:
                issues.append(Issue("error", f"plans.geojson: {stair.code}'s stairs reach floor {name}, which isn't traced"))
    return plans
