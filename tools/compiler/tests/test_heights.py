import pytest
from heights import MEZZANINE, SHORTEST, STOREY, ground_floors, solve


def building(code, *names, **extra):
    return {"code": code, "floors": [{"name": n} for n in names], **extra}


def joined(kind="bridge", **ends):
    return {"kind": kind, "ends": [{"building": code, "floors": floors} for code, floors in ends.items()]}


def test_a_building_alone_stands_on_the_ground():
    found = solve([building("MC", "B", "1", "2", "3")], [])
    assert found["MC", "1"] == pytest.approx(0, abs=0.01)
    assert found["MC", "B"] == pytest.approx(-STOREY, abs=0.01)
    assert found["MC", "3"] == pytest.approx(2 * STOREY, abs=0.01)


def test_a_bridge_is_level_from_end_to_end():
    found = solve([building("MC", "1", "2", "3"), building("QNC", "1", "2")], [joined(MC=["3"], QNC=["2"])])
    assert found["MC", "3"] == found["QNC", "2"]
    # The two buildings share the difference, rather than one of them bearing it all.
    assert found["MC", "1"] < 0 < found["QNC", "1"]


def test_every_way_across_a_two_storey_bridge_is_level():
    found = solve([building("DC", "1", "2"), building("E3", "1", "2", "3")], [joined(DC=["1", "2"], E3=["2", "3"])])
    assert found["DC", "1"] == found["E3", "2"] and found["DC", "2"] == found["E3", "3"]


def test_no_storey_is_squeezed_flat():
    """Three storeys of one building against one of the other, held at both ends."""
    buildings = [building("A", "1", "2", "3", "4"), building("B", "1", "2")]
    found = solve(buildings, [joined(A=["1"], B=["1"]), joined(A=["4"], B=["2"])])
    for below, above in (("1", "2"), ("2", "3"), ("3", "4")):
        assert found["A", above] - found["A", below] >= SHORTEST - 0.02


def test_a_floor_makes_room_under_its_roof():
    tower, joins = [building("DP", "1", "2", "3", "4")], [joined(A=["1"], B=["1"])]
    found = solve(tower, [], {("DP", "4"): 12.0})
    assert found["DP", "1"] == pytest.approx(0, abs=0.01) and found["DP", "4"] < 10.2
    assert solve(tower, [], {("DP", "4"): 15.1}) == solve(tower, [])
    # What a bridge joins stays where it is, so no other building moves.
    pair = [building("A", "1", "2"), building("B", "1", "2")]
    before, after = solve(pair, joins), solve(pair, joins, {("A", "1"): -10.0, ("A", "2"): 6.0})
    assert after["A", "2"] < before["A", "2"] and all(after[level] == before[level] for level in (("A", "1"), ("B", "1"), ("B", "2")))


def test_a_half_floor_and_a_penthouse_have_sensible_heights():
    found = solve([building("SLC", "1", "1M", "2", "P")], [])
    assert found["SLC", "1M"] - found["SLC", "1"] >= MEZZANINE * 0.9 - 0.02
    assert found["SLC", "P"] - found["SLC", "2"] == pytest.approx(STOREY, abs=0.3)


def test_people_walk_in_on_the_lowest_floor_no_tunnel_reaches():
    buildings = [building("ML", "1", "2"), building("EV1", "B", "1"), building("DP", "1", "2", ground="2")]
    assert ground_floors(buildings, [joined("tunnel", ML=["1"])]) == {"ML": "2", "EV1": "1", "DP": "2"}
