"""Halls, stairs and walking lines traced from the university's own floor plans.

Nobody has said the plans may be published, or what's traced from them: the file lives in
data/private, which git ignores, and only on a computer that has the plans. Everything here
is optional. Without the file, or with `compile.py --public`, the campus compiles from what's
in git (tools/floor_plans writes the file; docs/adr/005-3d-campus.md says why).
"""

from __future__ import annotations

from issues import Issue

PATH = "data/private/plans.geojson"
SHAPES = {"hall", "stairs", "elevator"}


def replace_corridors(lines: list[dict], plans: list[dict]) -> list[dict]:
    """The Path Map's lines with every corridor taken from the plans instead. The bridges and
    tunnels stay: the plans' corridors were traced to end on them."""
    return [f for f in lines if f["properties"].get("kind") != "corridor"] + [f for f in plans if f["properties"].get("kind") == "corridor"]


def shapes(plans: list[dict], codes: set[str], issues: list[Issue]) -> list[dict]:
    """What the plans say each building's inside looks like."""
    found = [f for f in plans if f["properties"].get("kind") != "corridor"]
    for feature in found:
        kind, code = feature["properties"].get("kind"), feature["properties"].get("code")
        if kind not in SHAPES:
            issues.append(Issue("error", f"plans.geojson: unknown kind {kind!r}"))
        if code not in codes:
            issues.append(Issue("error", f"plans.geojson: unknown building {code!r}"))
    return found
