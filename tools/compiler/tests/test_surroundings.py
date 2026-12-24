import json
from pathlib import Path

import pytest
import scene_mesh
import surroundings
from shapely.geometry import Polygon, box

DATA = Path(surroundings.__file__).parents[2] / "data"
LOOKS = json.loads((DATA / "campus/looks.json").read_text())
INDEX = {name: i + 1 for i, name in enumerate(LOOKS["looks"])}
ORIGIN = [-80.54, 43.47]
FRAME = scene_mesh.MapFrame({"longitude": ORIGIN[0], "latitude": ORIGIN[1]})
EAST, NORTH = FRAME.point([-80.53, 43.47])[0], FRAME.point([-80.54, 43.48])[1]


def square(x, size, **properties):
    """A building with its southwest corner `x` meters east of the origin."""
    ring = [(x, 0), (x + size, 0), (x + size, size), (x, size), (x, 0)]
    return {"properties": properties, "geometry": {"coordinates": [[[-80.54 + u / EAST * 0.01, 43.47 + v / NORTH * 0.01] for u, v in ring]]}}


SHED = square(0, 10, osmId="way/1", levels=1)
KIOSK = square(30, 10, osmId="way/2", levels=3)


def design(*blocks, **more):
    return {"note": "a shed", "osm": ["way/1"], "at": ORIGIN, "bearing": 90, "look": "brownBrick", "blocks": list(blocks) or [{"top": 5}], **more}


def drawn(*structures, features=(SHED, KIOSK), built=Polygon()):
    found = surroundings.mapped(features, box(-50, -50, 90, 90), built, Polygon(), FRAME)
    standing, overhead = scene_mesh.Mesh(), scene_mesh.Mesh()
    blocks, paving, undescribed = surroundings.add_surroundings(standing, overhead, {"structures": structures}, found, built, LOOKS, INDEX, FRAME)
    return standing, overhead, blocks, paving, undescribed


def test_what_nobody_has_described_is_a_plain_block():
    standing, _, blocks, _, undescribed = drawn(design({"top": 5}))
    assert undescribed == ["way/2"]
    assert [(b.look, b.top) for b in blocks] == [("brownBrick", 5), ("plain", pytest.approx(3 * surroundings.STOREY))]
    assert {vertex[4][1] for vertex in standing.vertices} == {scene_mesh.NO_BUILDING}, "nobody can tap them"


def test_what_crosses_overhead_goes_with_the_outsides():
    standing, overhead, *_ = drawn(design(), features=[SHED])
    assert standing.indices and not overhead.indices
    standing, overhead, *_ = drawn(design(overhead=True), features=[SHED])
    assert overhead.indices and not standing.indices


def test_our_own_buildings_come_first():
    *_, blocks, paving, _ = drawn(design(ground=[{"kind": "plaza", "area": [-5, -5, 15, 15]}]), features=[SHED], built=box(5, -50, 50, 50))
    [block], [paved] = blocks, paving["plaza"]
    assert block.shape.bounds[2] == pytest.approx(5 - surroundings.GAP, abs=0.01)
    assert paved.bounds == pytest.approx((-5, -5, 5, 15), abs=0.01)


def test_a_structure_osm_doesnt_have_brings_its_own_outline():
    new = design({"top": 9}, outline=[[0, 0], [20, 0], [20, 5], [0, 5]])
    del new["osm"]
    *_, blocks, _, undescribed = drawn(new, features=[])
    assert [b.shape.area for b in blocks] == [pytest.approx(100, rel=0.01)] and undescribed == []


def test_mistakes_say_where_they_are():
    with pytest.raises(ValueError, match="surroundings.json: a shed: .* hangs in the air"):
        drawn(design({"area": [0, 0, 4, 10], "top": 3}, {"area": [4, 0, 10, 10], "bottom": 3, "top": 6}))
    bad = [design({"top": 5, "look": "marble"}), design(osm=["way/7"]), design(outline=[[0, 0], [1, 0], [1, 1]])]
    problems = surroundings.validate({"structures": bad, "grounds": []}, [SHED], LOOKS)
    assert len(problems) == 4
    assert all(any(word in p for p in problems) for word in ("marble", "way/7", "needs either", "way/1 is described twice"))


def test_ways_move_with_the_building_work():
    ways = [{"type": "Feature", "properties": {"osmId": f"way/{i}"}, "geometry": {"type": "LineString", "coordinates": [[i, 0], [i, 1]]}} for i in range(3)]
    kept = surroundings.rerouted(ways, {"way/0": None, "way/1": [[5, 5], [6, 6]]})
    assert [(f["properties"]["osmId"], f["geometry"]["coordinates"]) for f in kept] == [("way/1", [[5, 5], [6, 6]]), ("way/2", [[2, 0], [2, 1]])]


def test_everything_around_the_campus_is_described_and_checks_out():
    real = json.loads((DATA / "campus/surroundings.json").read_text())
    features = json.loads((DATA / "osm/surroundings.geojson").read_text())["features"]
    assert surroundings.validate(real, features, LOOKS) == []
    mapped = {f["properties"]["osmId"] for name in ("landscape", "footpaths") for f in json.loads((DATA / f"osm/{name}.geojson").read_text())["features"]}
    assert set(real["ways"]) <= mapped


def test_grounds_bring_the_paving_and_the_planting_osm_lacks():
    lot = {
        "note": "a lot", "at": ORIGIN, "bearing": 90, "conifers": 0,
        "ground": [{"kind": "parking", "ring": [[0, 0], [60, 0], [60, 40], [0, 40]]}],
        "rows": [{"line": [[5, 20], [55, 20]], "every": 10}], "clumps": [[80, 20, 8]], "trees": [[-5, 0]],
    }
    paving, trees = surroundings.add_grounds([lot], FRAME)
    assert paving["parking"][0].area == pytest.approx(60 * 40, rel=0.01)
    [bed] = paving["lawn"]  # what a row of trees stands in
    assert bed.bounds[3] - bed.bounds[1] == pytest.approx(surroundings.BED, abs=0.1)
    assert not any(conifer for _, conifer in trees)
    row, clump, own = [t for t, _ in trees if bed.contains(t)], [t for t, _ in trees if t.x > 70], [t for t, _ in trees if t.x < 0]
    assert (len(row), len(own)) == (5, 1) and len(clump) + 6 == len(trees) and len(clump) >= 3
    assert surroundings.add_grounds([lot], FRAME)[1] == trees, "the same trees every time"


def test_mistakes_in_the_grounds_say_where_they_are():
    lot = {"note": "a lot", "ground": [{"kind": "lava", "ring": [[0, 0], [1, 0], [1, 1]]}, {"kind": "parking", "ring": [[0, 0], [9, 9], [9, 0], [0, 9]]}], "rows": [{"line": [[0, 0]], "every": 5}]}
    problems = surroundings.validate({"structures": [], "grounds": [lot]}, [], LOOKS)
    assert len(problems) == 3 and all(p.startswith("a lot") for p in problems)
    assert all(any(word in p for p in problems) for word in ("lava", "crosses itself", "a row needs"))
