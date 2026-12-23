import plans

BUILDINGS = [{"code": "MC", "floors": [{"name": n} for n in ("1", "2", "10")]}]
SQUARE = [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]
SHAPES = {"Polygon": SQUARE, "LineString": [[0, 0], [1, 0]]}


def feature(kind, shape="Polygon", code="MC", **properties):
    return {"type": "Feature", "properties": {"kind": kind, "code": code, **properties}, "geometry": {"type": shape, "coordinates": SHAPES[shape]}}


def stairs(lower, upper):
    path = [[0, 0, 0], [1, 1, 1]]
    return feature("stairs", **{"from": lower, "to": upper}, turns=False, path=path)


def read(*features, doors=None):
    issues = []
    document = {"features": list(features), "doors": doors or {}}
    return plans.read(document, BUILDINGS, [{"id": "MC-door", "building": "MC"}], issues), [i.message for i in issues]


def test_everything_traced_goes_to_its_floor():
    found, issues = read(feature("hall", floor="1"), feature("hall", floor="1"), feature("corridor", "LineString", floor="2"))
    assert issues == []
    assert found.floors["MC", "1"].hall == [SQUARE, SQUARE]
    assert found.floors["MC", "2"].corridor == [SHAPES["LineString"]]


def test_floors_are_listed_bottom_to_top():
    found, _ = read(*[feature("hall", floor=name) for name in ("10", "2", "1")])
    assert found.of("MC") == ["1", "2", "10"]
    assert found.of("DC") == []


def test_a_stair_knows_where_its_stepped_onto():
    found, issues = read(feature("hall", floor="1"), feature("hall", floor="2"), stairs("1", "2"))
    assert issues == []
    assert found.stairs[0].ends() == [((0, 0), ("MC", "1")), ((1, 1), ("MC", "2"))]


def test_whats_not_in_the_data_is_an_error():
    _, issues = read(feature("moat", floor="1"), feature("hall", "LineString", floor="1"), feature("hall", code="XX", floor="1"), feature("hall", floor="7"))
    assert len(issues) == 4
    assert "moat" in issues[0] and "LineString" in issues[1] and "XX" in issues[2] and "'7'" in issues[3]


def test_stairs_to_a_floor_that_isnt_traced_are_an_error():
    _, issues = read(feature("hall", floor="1"), stairs("1", "2"))
    assert issues == ["plans.geojson: MC's stairs reach floor 2, which isn't traced"]


def test_the_plans_can_say_which_floor_a_door_opens_on():
    found, issues = read(doors={"MC-door": "2"})
    assert issues == [] and found.doors == {"MC-door": "2"}
    _, issues = read(doors={"MC-door": "7", "MC-gone": "2"})
    assert issues == ["plans.geojson: no door 'MC-door' on a floor '7'", "plans.geojson: no door 'MC-gone' on a floor '2'"]


def test_without_plans_there_is_nothing():
    issues = []
    found = plans.read({}, BUILDINGS, [], issues)
    assert issues == [] and not found.floors and not found.stairs and not found.doors
