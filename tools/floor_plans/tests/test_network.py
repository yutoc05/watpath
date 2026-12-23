"""One network of walking lines on each floor, on made-up halls."""

import math

import pytest

for needed in ("cv2", "networkx", "pymupdf", "skimage"):
    pytest.importorskip(needed, reason="needs tools/floor_plans/requirements.txt")

import networkx as nx
import numpy as np
from detours import out_of_walls, with_shortcuts, without_dead_ends
from halls import Traced, middle_lines
from network import Building, apart, network, passage, straight_in, untie, weld
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union
from tidy import PIXELS_PER_METER


def test_lines_that_nearly_meet_share_a_vertex():
    welded = weld([[(0, 0), (10, 0)], [(5, 0.4), (5, 8)]], [[(10.3, 0.2), (30, 0)]])
    corridor, branch = welded
    assert branch[0] in corridor
    assert corridor[-1] == (10.3, 0.2)


def test_a_tiny_loop_is_drawn_into_a_point():
    lines = [[(0, 0), (10, 0)], [(10, 0), (11, 1)], [(11, 1), (10, 1.5)], [(10, 1.5), (10, 0)], [(11, 1), (20, 1)]]
    untied = untie(lines, [])
    assert len(untied) == 2
    assert untied[0][-1] == untied[1][0] == pytest.approx((10.333, 0.833), abs=0.01)
    assert untie(lines, [[(10.0001, 0), (10, -30)]])[0][-1] == (10, 0)  # a bridge's end doesn't move
    square = [[(0, 0), (5, 0), (5, 5), (0, 5), (0, 0)]]
    assert untie(square, []) == square


def test_a_bridge_that_ends_outside_the_wall_is_met_straight_through_it():
    line = straight_in([(10.5, 5), (8, 9)], box(0, 0, 10, 10))
    assert line[0] == (10.5, 5)
    assert line[1] == pytest.approx((9.6, 5))


OUTLINES = {"AA": box(0, 0, 40, 20), "BB": box(60, 0, 100, 20), "CC": box(100.2, 0, 140, 20)}


def joined(floors, bridges=(), mapped=(), links=(), stairs=(), ways=()):
    """Each floor's lines as one shape, by "AA 1", and the notes."""
    level = lambda name: tuple(name.split())
    ends = lambda joint: {**joint, "ends": tuple(level(end) for end in joint["ends"])}
    lines, notes = network(
        {level(name): floor for name, floor in floors.items()}, OUTLINES, [LineString(m) for m in mapped],
        [ends(b) for b in bridges], [{"ends": (level(a), level(b))} for a, b in links], [ends(s) for s in stairs],
        {level(name): own for name, own in dict(ways).items()},
    )
    return {" ".join(name): unary_union([LineString(line) for line in own]) for name, own in lines.items()}, notes


def hall(x0, x1, y=10.0):
    return Traced([box(x0, y - 1.5, x1, y + 1.5)], [LineString([(x0 + 1, y), (x1 - 1, y)])])


def test_halls_reach_the_bridge_between_them():
    bridge = {"points": [(40, 10), (60, 10)], "ends": ("AA 2", "BB 1"), "name": "bridge"}
    walked, notes = joined({"AA 1": hall(0, 40), "AA 2": hall(0, 40), "BB 1": hall(60, 100)}, [bridge])
    assert walked["AA 2"].distance(Point(40, 10)) < 0.01 and walked["BB 1"].distance(Point(60, 10)) < 0.01
    # The floor it doesn't leave from isn't drawn out to it.
    assert walked["AA 1"].distance(Point(40, 10)) > 0.5
    assert notes == []


def test_halls_reach_the_stairs_on_both_floors():
    stair = {"points": [(20, 12), (26, 12)], "ends": ("AA 1", "AA 2"), "name": "the stairs", "boxes": (box(20.4, 11.2, 25.6, 12.8),) * 2}
    walked, notes = joined({"AA 1": hall(0, 40), "AA 2": hall(0, 40)}, stairs=[stair])
    assert walked["AA 1"].distance(Point(20, 12)) < 0.01 and walked["AA 2"].distance(Point(26, 12)) < 0.01
    assert notes == []


def test_linked_floors_meet_where_the_mapped_corridor_goes_through():
    floors = {"BB 1": hall(60, 100), "CC 1": hall(100.2, 140), "CC 2": hall(100.2, 140)}
    walked, notes = joined(floors, mapped=[[(80, 10), (120, 10)]], links=[("BB 1", "CC 1")])
    assert notes == []
    assert walked["BB 1"].distance(walked["CC 1"]) < 0.01
    assert walked["BB 1"].distance(walked["CC 2"]) > 0.5


def test_a_marked_way_joins_two_buildings():
    halls = {"BB 1": hall(60, 100), "CC 1": hall(100.2, 140, y=16)}
    walked, _ = joined(halls, links=[("BB 1", "CC 1")], ways={"BB 1": [[(98, 12), (103, 14)]]})
    assert walked["BB 1"].distance(walked["CC 1"]) < 0.01
    assert walked["BB 1"].distance(Point(63, 10)) < 0.1 and walked["CC 1"].distance(Point(137, 16)) < 0.1


def test_a_marked_way_takes_the_place_of_the_mapped_corridor():
    halls = {"BB 1": hall(60, 100), "CC 1": hall(100.2, 140)}
    corridor, way = [(80, 10), (120, 10)], [[(90, 9), (98, 4), (103, 4), (110, 9)]]
    at = lambda **more: joined(halls, mapped=[corridor], links=[("BB 1", "CC 1")], **more)[0]["BB 1"]
    assert at().distance(Point(100.1, 10)) < 0.2
    marked = at(ways={"BB 1": way})
    assert marked.distance(Point(100, 4)) < 0.2 and marked.distance(Point(100.1, 10)) > 0.7


def test_a_marked_way_joins_halls_of_one_floor():
    apart = Traced([box(0, 8, 14, 11), box(26, 8, 40, 11)], [LineString([(1, 9.5), (13, 9.5)]), LineString([(27, 9.5), (39, 9.5)])])
    assert any("left out" in note for note in joined({"AA 1": apart})[1])
    walked, notes = joined({"AA 1": apart}, ways={"AA 1": [[(14, 12), (26, 12)]]})
    assert notes == [] and walked["AA 1"].distance(Point(20, 12)) < 0.01


def test_a_hall_nothing_leads_to_is_left_out_and_reported():
    lost = Traced([box(0, 8, 25, 11), box(36, 0, 39, 5)], [LineString([(1, 9.5), (24, 9.5)]), LineString([(37.5, 0.5), (37.5, 4.5)])])
    walked, notes = joined({"AA 1": lost})
    assert walked["AA 1"].distance(Point(37.5, 2)) > 5
    assert len(notes) == 1 and notes[0].startswith("AA 1: left out 4 m")


def test_halls_that_open_into_each_other_are_joined_however_far_their_middles_are():
    wide = Traced([box(0, 0, 19.9, 20), box(20, 0, 40, 20)], [LineString([(2, 2), (2, 18)]), LineString([(38, 2), (38, 18)])])
    walked, notes = joined({"AA 1": wide})
    assert notes == [] and walked["AA 1"].distance(Point(20, 10)) < 0.2
    apart_ = Traced([box(0, 0, 16, 20), box(24, 0, 40, 20)], wide.lines)
    assert any("left out" in note for note in joined({"AA 1": apart_})[1])


def test_an_end_on_another_line_meets_it_even_without_a_shared_vertex():
    long = LineString([(0, 0), (30, 11)])
    spot = long.interpolate(0.37, normalized=True)
    building = Building(("AA", "1"), OUTLINES["AA"], box(0, 0, 40, 20), box(0, 0, 0, 0), [long, LineString([spot, (spot.x, 18)])], [])
    assert sorted(round(p.y) for p in building.tips()) == [0, 11, 18]


def test_a_way_through_a_door_reaches_only_the_lines_that_are_near():
    lines = LineString([(-5, 0), (-5, 9)])
    assert list(passage([(0, 0), (3, 0)], lines).coords) == [(-5, 0), (0, 0), (3, 0)]


def test_lines_are_cut_wherever_another_one_meets_them():
    lines = [[(0, 0), (5, 0), (10, 0)], [(5, 0), (5, 5)]]
    assert apart(lines, []) == [[(0, 0), (5, 0)], [(5, 0), (10, 0)], [(5, 0), (5, 5)]]
    assert len(apart([[(0, 0), (5, 0), (10, 0)]], [[(5, 0), (5, -9)]])) == 2


def test_lines_go_around_what_stands_in_a_hall():
    wall = box(19.8, 8.5, 20.2, 11)
    walked, notes = joined({"AA 1": Traced([box(0, 5, 40, 11)], [LineString([(1, 9.5), (39, 9.5)])], standing=[wall])})
    assert notes == [] and not walked["AA 1"].intersects(wall)
    assert walked["AA 1"].distance(Point(1, 9.5)) < 0.01 and walked["AA 1"].distance(Point(39, 9.5)) < 0.01
    assert walked["AA 1"].geom_type == "LineString" and walked["AA 1"].length < 42


def test_a_wall_right_across_a_hall_has_a_door():
    wall = box(19.8, 8.5, 20.2, 11.5)
    walked, _ = joined({"AA 1": Traced([box(0, 8.5, 40, 11.5)], [LineString([(1, 10), (39, 10)])], standing=[wall])})
    assert walked["AA 1"].intersection(wall).length == pytest.approx(0.4, abs=0.05)


def test_a_wall_with_another_way_around_it_has_no_door():
    wall = box(4.8, -1, 5.2, 1)
    through, around = [(0, 0), (10, 0)], [(0, 0), (0, 5), (10, 5), (10, 0)]
    cut = without_dead_ends([through, around], [wall])
    assert around in cut and through not in cut and not any(LineString(line).intersects(wall) for line in cut)
    assert without_dead_ends([through], [wall]) == [through]


def test_lines_that_meet_in_a_wall_meet_beside_it():
    wall, nothing = box(9.9, 8.5, 10.2, 11.5), box(0, 0, 0, 0)
    lines = [[(1, 10), (10, 10)], [(10, 10), (39, 10)]]
    before, after = out_of_walls(lines, box(0, 8.5, 40, 11.5), wall, nothing, set())
    assert before[-1] == after[0] == pytest.approx((9.6, 10), abs=0.01)
    assert out_of_walls(lines, box(0, 8.5, 40, 11.5), wall, nothing, {(10, 10)}) == lines


def walk(lines, a, b):
    ways = nx.Graph()
    for line in lines:
        ways.add_weighted_edges_from((p, q, math.dist(p, q)) for p, q in zip(line, line[1:]))
    return nx.shortest_path_length(ways, a, b, weight="weight") if ways.has_node(a) and ways.has_node(b) and nx.has_path(ways, a, b) else math.inf


def test_lines_that_pass_close_by_in_open_floor_are_joined():
    room, nothing = box(0, 0, 40, 12), box(0, 0, 0, 0)
    # Two sides of one wide hall, which only meet at its far end.
    lines = [[(1, 4), (39, 4)], [(39, 4), (39, 8), (1, 8)]]
    joined = with_shortcuts(lines, room, [], nothing, [])
    assert walk(joined, (1, 4), (1, 8)) == pytest.approx(4)
    # Not through a wall, over an opening or through a stair, or where it's no shorter.
    wall = box(0, 5.9, 38, 6.1)
    assert with_shortcuts(lines, room, [wall], nothing, []) == lines
    assert with_shortcuts(lines, room, [], wall, []) == lines
    assert with_shortcuts(lines, room, [], nothing, [wall]) == lines
    corner = [[(1, 4), (4, 4)], [(4, 4), (4, 8)]]
    assert with_shortcuts(corner, room, [], nothing, []) == corner


def test_lines_that_touch_share_a_point():
    room, nothing = box(0, 0, 40, 40), box(0, 0, 0, 0)
    tee = with_shortcuts([[(1, 5), (39, 5)], [(20, 5.02), (20, 30)]], room, [], nothing, [])
    assert walk(tee, (1, 5), (20, 30)) == pytest.approx(44, abs=0.1)
    # A line that comes back past a point it already goes through.
    loop = [(20, 5), (39, 5), (39, 30), (1, 30), (1, 5.02), (30, 5.02)]
    around = with_shortcuts([loop], room, [], nothing, [])
    assert walk(around, (1, 5.02), (20, 5)) < 20


def test_a_crossing_of_two_halls_stays_in_one_piece():
    # The halls on the two sides aren't quite across from each other.
    halls = [box(0, 18, 40, 21), box(17, 20, 20, 40), box(18, 0, 21, 20)]
    mask = np.zeros((40 * PIXELS_PER_METER, 40 * PIXELS_PER_METER), np.uint8)
    for left, low, right, high in (np.array(hall.bounds, int) * PIXELS_PER_METER for hall in halls):
        mask[len(mask) - high : len(mask) - low, left:right] = 1
    lines = middle_lines(mask, (0, 40), unary_union(halls), np.zeros_like(mask))
    assert len(lines) > 4 and nx.is_connected(nx.Graph([(line.coords[0], line.coords[-1]) for line in lines]))


def landings(shaft, *halls, lines=((1, 10), (39, 10))):
    return Building(("AA", "1"), OUTLINES["AA"], unary_union(halls), shaft, [LineString(lines)], [])


def test_a_landing_of_its_own_gets_a_short_line_beside_the_stair():
    shaft, hall_, landing = box(10, 1, 15, 3), box(0, 8.5, 40, 11.5), box(8, 0.8, 15, 3.2)
    floor = landings(shaft, hall_, landing)
    line = floor.landing(Point(10, 2), unary_union(floor.lines))
    assert line.coords[0] == (10, 2) and landing.contains(Point(line.coords[-1]))
    assert not line.intersects(shaft.buffer(-0.1))
    # One that opens off a hall with lines in it is joined to those instead.
    assert floor.landing(Point(20, 9), unary_union(floor.lines)) is None
    # And where there's no floor at all, nothing is made up.
    assert floor.landing(Point(30, 2), unary_union(floor.lines)) is None


def test_nobody_squeezes_through_a_gap_too_narrow_to_walk():
    room, nothing = box(0, 0, 40, 12), box(0, 0, 0, 0)
    lines = [[(1, 4), (39, 4)], [(39, 4), (39, 8), (1, 8)]]
    gap = lambda wide: [box(0, 5.9, 1 - wide / 2, 6.1), box(1 + wide / 2, 5.9, 38, 6.1)]
    assert with_shortcuts(lines, room, gap(0.3), nothing, []) == lines
    assert walk(with_shortcuts(lines, room, gap(1.2), nothing, []), (1, 4), (1, 8)) < 20
