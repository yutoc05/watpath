import json
from pathlib import Path

import numpy as np
import pytest
import scene_buildings
from scene_mesh import MapFrame, Mesh
from shapely.geometry import LineString, box

DATA = Path(scene_buildings.__file__).parents[2] / "data/campus"
LOOKS = json.loads((DATA / "looks.json").read_text())
ORIGIN = [-80.54, 43.47]
FRAME = MapFrame({"longitude": ORIGIN[0], "latitude": ORIGIN[1]})
X, Y = FRAME.point(ORIGIN)
OUTLINE = box(X, Y, X + 40, Y + 20)


def exterior(*blocks, **more):
    """Facing east, so u runs east from the outline's southwest corner and v north."""
    return {"look": "brownBrick", "at": ORIGIN, "bearing": 90, "blocks": list(blocks), **more}


def layout(*blocks):
    spec = exterior(*blocks)
    return scene_buildings.layout(spec, scene_buildings.Site(spec, OUTLINE, [], FRAME), LOOKS)


def built(*blocks):
    """The mesh's corners, from the outline's own, and how tall the building is."""
    mesh = Mesh()
    names = {name: i + 1 for i, name in enumerate(LOOKS["looks"])}
    height = scene_buildings.add_building(mesh, 0, OUTLINE, [], exterior(*blocks), LOOKS, names, FRAME)
    return np.array([position for position, *_ in mesh.vertices]) - [X, Y, 0], height


def test_a_building_is_described_from_its_own_corner():
    [block] = layout({"area": [0, 0, 10, 5], "top": 8})
    assert block.shape.bounds == pytest.approx((X, Y, X + 10, Y + 5), abs=0.01)


def test_blocks_stay_inside_the_outline_unless_they_are_free():
    inside, free = (layout({"area": [30, 0, 60, 20], "top": 8, **more})[0] for more in ({}, {"free": True}))
    assert inside.shape.area == pytest.approx(200, rel=0.01)
    assert free.shape.area == pytest.approx(600, rel=0.01)


def test_a_block_on_the_ground_replaces_what_came_before_it():
    whole, court = layout({"top": 12}, {"area": [10, 5, 20, 15], "top": 1})
    assert whole.shape.area == pytest.approx(700, rel=0.01) and court.shape.area == pytest.approx(100, rel=0.01)
    whole, upper = layout({"top": 12}, {"area": [10, 5, 20, 15], "bottom": 12, "top": 15})
    assert whole.shape.area == pytest.approx(800, rel=0.01) and upper.bottom == 12


@pytest.mark.parametrize("shape", ["slope", "vault", "gable", "teeth", "hip", "dome"])
def test_a_shaped_roof_rises_from_its_walls(shape):
    more = {"hip": {"to": 0.3}, "dome": {}}.get(shape, {"toward": "+v"})
    corners, height = built({"top": 6, "shape": shape, "rise": 4, **more})
    assert height == 10
    assert corners[:, 2].min() == 0 and corners[:, 2].max() == pytest.approx(10, abs=0.1)


def test_a_slope_climbs_the_way_it_says():
    corners, _ = built({"top": 6, "shape": "slope", "rise": 4, "toward": "+v"})
    south, north = (corners[np.abs(corners[:, 1] - y) < 0.05][:, 2].max() for y in (0, 20))
    assert south == pytest.approx(6, abs=0.05) and north == pytest.approx(10, abs=0.05)


def test_a_panel_moves_onto_the_wall_beside_it():
    blocks = layout({"top": 12})
    meant = LineString([(X + 5, Y - 1), (X + 15, Y - 1)])
    moved = scene_buildings.on_wall(meant, blocks, 0, 10)
    assert [y for _, y in moved.coords] == pytest.approx([Y, Y], abs=0.01) and moved.length == pytest.approx(10)
    far = LineString([(X + 5, Y - 5), (X + 15, Y - 5)])
    assert scene_buildings.on_wall(far, blocks, 0, 10).equals(far)
    # Nor does it move onto a wall that's over by the height it hangs at.
    assert scene_buildings.on_wall(meant, blocks, 13, 15).equals(meant)


def test_mistakes_are_named():
    bad = exterior({"top": 5, "look": "marble"}, {"top": 5, "part": "way/9"}, {"top": 5, "shape": "spire", "rise": 1})
    problems = scene_buildings.validate({"AA": bad, "ZZ": exterior({"top": 5})}, LOOKS, [], {"AA", "BB"})
    assert len(problems) == 5
    assert all(any(word in p for p in problems) for word in ("marble", "way/9", "spire", "ZZ", "BB has no exterior"))


def test_the_real_exteriors_only_use_looks_that_exist():
    exteriors = json.loads((DATA / "exteriors.json").read_text())["buildings"]
    known = [{"properties": {"code": code, "osmId": b["part"]}} for code, e in exteriors.items() for b in e["blocks"] if "part" in b]
    assert scene_buildings.validate(exteriors, LOOKS, known, set(exteriors)) == []
