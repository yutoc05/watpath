"""Bridges between made-up buildings, and the ones on campus."""

import json
from pathlib import Path

import numpy as np
import pytest
import scene_bridges
from scene_buildings import Block
from scene_mesh import Mesh
from shapely.geometry import LineString, Point, box

DATA = Path(scene_bridges.__file__).parents[2] / "data/campus"
LOOKS = json.loads((DATA / "looks.json").read_text())
INDEX = {name: i + 1 for i, name in enumerate(LOOKS["looks"])}
DESIGN = {"width": 4, "bottom": 4, "bands": [{"up": 1, "wall": "#CC4444"}, {"up": 2, "look": "curtain"}, {"up": 1, "wall": "#44CC44"}], "roof": {"up": 0.5, "over": 0.3, "wall": "#FFFFFF"}}
LINE = LineString([(0, 0), (20, 0)])


def block(ground, bottom, top, across=None, **spec):
    return Block(ground, bottom, top, "brownBrick", (0, 0, 0), (0, 0, 0), spec, bottom, across)


WEST, EAST = box(-30, -20, 0, 20), box(20, -20, 50, 20)


def drawn(design=DESIGN, blocks=(block(WEST, 0, 12), block(EAST, 0, 12)), line=LINE):
    mesh = Mesh()
    scene_bridges.add_bridge(mesh, line, design, LOOKS, INDEX, list(blocks))
    return mesh, np.array([position for position, *_ in mesh.vertices])


def test_a_bridge_goes_from_wall_to_wall_and_no_further():
    _, corners = drawn()
    assert corners[:, 0].min() == pytest.approx(-0.3 - scene_bridges.SINK, abs=0.05) and corners[:, 0].max() == pytest.approx(20.3 + scene_bridges.SINK, abs=0.05)
    assert corners[:, 2].min() == 4 and corners[:, 2].max() == pytest.approx(8.5)


def test_it_ends_at_the_wall_behind_an_overhang_and_square_to_neither():
    recessed = [block(box(-30, -20, -5, 20), 0, 12), block(WEST, 9, 12), block(EAST, 0, 12)]
    assert drawn(blocks=recessed)[1][:, 0].min() == pytest.approx(-5.6, abs=0.1)
    slanted = block(LineString([(-40, -30), (0, 30)]).buffer(18, cap_style="flat"), 0, 12)
    body = scene_bridges.body(LineString([(3, 0), (20, 0)]), 4, 4, 8, [slanted, block(EAST, 0, 12)])
    assert body.distance(slanted.shape) == 0 and body.intersection(slanted.shape).area < 2.5
    # Both its corners reach the wall, so there's no gap on the far side.
    west = [Point(p) for p in body.exterior.coords if p[0] < 10]
    assert all(slanted.shape.buffer(0.01).contains(p) for p in west)


def test_it_ends_where_a_curved_roof_is_as_high_as_it_is():
    slope = block(box(-10, -20, 0, 20), 0, 5, across=np.array([-1.0, 0.0]), shape="slope", rise=10)  # 8 m up, 3 m in
    assert drawn(blocks=[slope, block(EAST, 0, 12)])[1][:, 0].min() == pytest.approx(-3 - 0.6, abs=0.2)


def test_a_bridge_through_a_building_is_an_error():
    low = block(box(14, -20, 20, 20), 0, 5)
    with pytest.raises(ValueError, match="runs through 2[0-9] m²"):
        drawn(blocks=[block(WEST, 0, 12), low, block(EAST, 0, 12)])


def test_its_glass_is_set_back_between_solid_bands():
    mesh, _ = drawn()
    out = lambda look: max(abs(p[1]) for p, n, _, _, params in mesh.vertices if params[0] == look and 4 <= p[2] < 8 and abs(n[2]) < 64)
    assert out(INDEX["curtain"]) == pytest.approx(2 - scene_bridges.SET_BACK)
    assert out(0) == pytest.approx(2)


@pytest.mark.parametrize("kind", scene_bridges.LEGS)
def test_its_legs_stand_on_the_ground_where_the_design_says(kind):
    alone, _ = drawn()
    mesh, _ = drawn({**DESIGN, "legs": {"kind": kind, "wall": "#FFFFFF", "at": [0.5]}})
    legs = np.array([position for position, *_ in mesh.vertices[len(alone.vertices):]])
    assert legs[:, 2].min() == pytest.approx(0, abs=0.25) and legs[:, 2].max() >= 3.7
    assert abs(legs[:, 0].mean() - 10) < 1.6 and np.abs(legs[:, 1]).max() < 2.6


def test_mistakes_are_named():
    connections = [{"id": "a", "name": "A–B", "kind": "bridge"}, {"id": "b", "name": "C–D", "kind": "bridge"}, {"id": "t", "name": "T", "kind": "tunnel"}]
    bad = {**DESIGN, "bands": [{"up": 1, "look": "marble"}], "legs": {"kind": "stilts", "wall": "#FFFFFF", "at": [0.5]}}
    problems = scene_bridges.validate({"a": bad, "zz": {"within": "ESC"}}, LOOKS, connections)
    assert len(problems) == 4 and all(any(word in p for p in problems) for word in ("marble", "stilts", "zz", "C–D"))


def test_no_two_real_bridges_look_the_same():
    designs = [d for d in json.loads((DATA / "bridges.json").read_text())["bridges"].values() if "bands" in d]
    looks = {json.dumps([[(b.get("look"), b.get("wall")) for b in d["bands"]], d["roof"], d.get("legs", {}).get("kind")]) for d in designs}
    assert len(designs) == len(looks) == 13
