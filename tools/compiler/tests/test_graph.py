import math

from arms import LocalFrame
import pytest
from floors import ordinal
from graph import Graph, Line, build_graph, crossing_levels, crossings, meters_per_degree, stretches, true_length
from plans import Floor, Plans, Stair
from shapely.geometry import LineString, Polygon

ORIGIN = {"latitude": 43.47, "longitude": -80.54}
FRAME = LocalFrame(ORIGIN)


def at(east, north):
    """A coordinate this many meters from the origin."""
    return FRAME.to_lonlat((east, north))


def building(code, west, south, east, north, shown="1", **extra):
    corners = [at(west, south), at(east, south), at(east, north), at(west, north), at(west, south)]
    return {"code": code, "parts": [{"outline": corners, "holes": []}], "shown": shown, **extra}


def door(door_id, code, east, north, kind="entrance", level=None, verified=False):
    return {"id": door_id, "building": code, "kind": kind, "coordinate": at(east, north), "level": level, "verified": verified}


def footpath(*points):
    return {"geometry": {"coordinates": [at(*p) for p in points]}}


def connection(connection_id, kind, ends, paths=(), closed=False):
    return {
        "id": connection_id,
        "kind": kind,
        "closed": closed,
        "buildings": list(ends),
        "ends": [{"building": code, "floors": floors} for code, floors in ends.items()],
        "paths": list(paths),
    }


def traced(floors, stairs=()):
    """Plans with these walking lines, by (building, floor), and stairs of (building, lower,
    upper, foot, head)."""
    plans = Plans({level: Floor(corridor=[[at(*p) for p in line] for line in lines]) for level, lines in floors.items()})
    for code, lower, upper, foot, head in stairs:
        plans.stairs.append(Stair(code, lower, upper, False, [], [[*at(*foot), 0], [*at(*head), 1]]))
    return plans


def way_in(door, code, name):
    """Stands in for what a floor's walls allow: from a step inside, straight to the door."""
    x, y = FRAME.to_meters(door)
    return [at(x, y), door]


def compile_graph(buildings, doors=(), connections=(), corridors=(), footpaths=(), plans=None):
    """The graph, its notes and the messages. Floors are 4 m apart, with floor 1 on the ground."""
    issues, plans = [], plans or Plans()
    names = {(b["code"], b["shown"]) for b in buildings} | set(plans.floors)
    names |= {(end["building"], name) for c in connections for end in c["ends"] for name in end["floors"]}
    heights = {level: 4.0 * (ordinal(level[1]) - 1) for level in names}
    shown = {b["code"]: b["shown"] for b in buildings}
    graph, notes = build_graph(
        list(buildings), list(doors), list(connections), crossings(list(connections), heights, shown, plans),
        [[at(*p) for p in line] for line in corridors], plans, heights, list(footpaths), FRAME, ORIGIN["latitude"], issues, way_in,
    )
    return graph, notes, [i.message for i in issues]


def edges_of(graph, kind):
    return [edge for edge in graph["edges"] if edge["kind"] == kind]


def level_of(graph, node):
    index = graph["nodes"][node][3]
    return None if index < 0 else (graph["levels"][index]["building"], graph["levels"][index]["floor"])


def joins(graph, kind):
    """The floors each edge of a kind joins."""
    return sorted(tuple(sorted(str(level_of(graph, edge[end])) for end in "ab")) for edge in edges_of(graph, kind))


def between(*pairs):
    return sorted(tuple(sorted(map(str, pair))) for pair in pairs)


def test_true_length_uses_the_real_size_of_a_degree():
    east, north = meters_per_degree(43.47)
    assert abs(east - 80_910) < 20
    assert abs(north - 111_100) < 20
    assert abs(true_length([(0, 43.47), (0.001, 43.47)], 43.47) - east / 1000) < 1e-9


def test_a_corridor_in_one_building_is_one_stretch():
    shape = Polygon([(0, 0), (100, 0), (100, 50), (0, 50)])
    assert stretches(LineString([(10, 25), (90, 25)]), {"MC": shape}) == [(0.0, 80.0, "MC")]


def test_a_corridor_across_two_buildings_changes_owner_at_the_wall():
    shapes = {"A": Polygon([(0, 0), (50, 0), (50, 50), (0, 50)]), "B": Polygon([(50, 0), (100, 0), (100, 50), (50, 50)])}
    assert stretches(LineString([(10, 25), (90, 25)]), shapes) == [(0.0, 40.0, "A"), (40.0, 80.0, "B")]


def test_grazing_a_neighbor_for_a_moment_doesnt_count():
    shapes = {"A": Polygon([(0, 0), (50, 0), (50, 50), (0, 50)]), "B": Polygon([(50, 0), (100, 0), (100, 50), (50, 50)])}
    assert [run[2] for run in stretches(LineString([(10, 25), (51, 25)]), shapes)] == ["A"]


def test_where_buildings_overlap_the_smaller_one_owns_the_corridor():
    shapes = {"BIG": Polygon([(0, 0), (100, 0), (100, 50), (0, 50)]), "SMALL": Polygon([(50, 0), (100, 0), (100, 50), (50, 50)])}
    assert [run[2] for run in stretches(LineString([(10, 25), (90, 25)]), shapes)] == ["BIG", "SMALL"]


def test_a_two_storey_bridge_has_two_ways_across():
    bridge = connection("c", "bridge", {"DC": ["1", "2"], "E3": ["2", "3"]})
    assert crossing_levels(bridge) == [[("DC", "1"), ("E3", "2")], [("DC", "2"), ("E3", "3")]]


def test_an_end_whose_floor_nobody_knows_is_taken_as_the_one_shown():
    bridge = connection("c", "bridge", {"A": ["2"], "B": []})
    assert crossing_levels(bridge) == [[("A", "2"), None]]
    heights = {("A", "2"): 4.0, ("B", "1"): 0.0}
    [crossing] = crossings([bridge], heights, {"A": "1", "B": "1"}, Plans())
    assert crossing["levels"] == [("A", "2"), ("B", "1")] and crossing["z"] == 4.0


def test_a_way_across_to_a_floor_the_plans_leave_out_isnt_one():
    bridge = connection("c", "bridge", {"DC": ["1", "2"], "E3": ["2", "3"]})
    heights = {("DC", "1"): 0.0, ("DC", "2"): 4.0, ("E3", "2"): 0.0, ("E3", "3"): 4.0}
    [crossing] = crossings([bridge], heights, {"DC": "2", "E3": "2"}, traced({("DC", "2"): []}))
    assert crossing["levels"] == [("DC", "2"), ("E3", "3")] and crossing["lowest"]


def test_lines_are_cut_at_shared_vertices_only():
    graph = Graph(FRAME, {})
    a, b, c, d = (0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (1.0, 1.0)
    graph.add_lines([Line([a, b, c], "outdoor", None), Line([b, d], "outdoor", None)])
    assert sorted((len(e.points), graph.nodes[e.a].point, graph.nodes[e.b].point) for e in graph.edges) == [(2, a, b), (2, b, d), (2, b, c)]
    # A line that merely crosses another isn't joined to it.
    graph = Graph(FRAME, {})
    graph.add_lines([Line([(0.0, 0.0), (2.0, 0.0)], "outdoor", None), Line([(1.0, -1.0), (1.0, 1.0)], "outdoor", None)])
    assert len(graph.edges) == 2 and len(graph.nodes) == 4


def test_lines_on_different_floors_never_meet():
    graph = Graph(FRAME, {("MC", "1"): 0.0, ("MC", "2"): 4.0})
    a, b, c = (0.0, 0.0), (1.0, 0.0), (2.0, 0.0)
    graph.add_lines([Line([a, b, c], "corridor", ("MC", "1")), Line([a, b, c], "corridor", ("MC", "2"))])
    assert len(graph.edges) == 2 and len(graph.nodes) == 4
    assert sorted(node.z for node in graph.nodes) == [0.0, 0.0, 4.0, 4.0]


def test_splitting_an_edge_keeps_its_shape_and_length():
    graph = Graph(FRAME, {("MC", "1"): 0.0})
    corner = tuple(at(50, 0))
    graph.add_lines([Line([tuple(at(0, 0)), corner, tuple(at(50, 50))], "corridor", ("MC", "1"))])
    before = true_length(graph.edges[0].points, 43.47)
    first, second, start = graph.split([(0, 30.0), (0, 70.0), (0, 0.0)])
    assert start == graph.edges[0].a
    assert len(graph.edges) == 3
    assert abs(sum(true_length(e.points, 43.47) for e in graph.edges) - before) < 1e-3
    assert corner in [p for e in graph.edges for p in e.points]
    assert {first, second} <= {n for e in graph.edges for n in (e.a, e.b)}
    assert all(node.level == ("MC", "1") for node in graph.nodes)


def test_a_corridor_crossing_a_wall_gets_a_link_between_the_floors():
    graph, _, issues = compile_graph(
        [building("A", 0, 0, 50, 50), building("B", 50, 0, 100, 50)],
        connections=[connection("c", "link", {"A": ["1"], "B": ["2"]})],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 60), (100, 60))],
        doors=[door("A-door", "A", 10, 50)],
    )
    assert issues == []
    assert joins(graph, "link") == between((("A", "1"), ("B", "2")))
    assert edges_of(graph, "link")[0]["length"] == 0
    assert {level_of(graph, e["a"])[0] for e in edges_of(graph, "corridor")} == {"A", "B"}


def test_a_wall_with_no_link_in_the_data_is_reported():
    _, _, issues = compile_graph(
        [building("A", 0, 0, 50, 50), building("B", 50, 0, 100, 50)],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 60), (100, 60))],
        doors=[door("A-door", "A", 10, 50)],
    )
    assert issues == ["graph: lines join A and B, which no connection links"]


OUTSIDE = {"doors": [door("MC-door", "MC", 30, 50)], "footpaths": [footpath((0, 70), (100, 70))]}


def test_the_plans_stairs_join_the_floors_they_run_between():
    plans = traced({("MC", "1"): [[(10, 25), (40, 25)]], ("MC", "2"): [[(48, 25), (90, 25)]]}, [("MC", "1", "2", (40, 25), (48, 25))])
    graph, _, issues = compile_graph([building("MC", 0, 0, 100, 50)], plans=plans, **OUTSIDE)
    assert issues == []
    assert joins(graph, "stairs") == between((("MC", "1"), ("MC", "2")))
    [stair] = edges_of(graph, "stairs")
    assert stair["storeys"] == 1 and stair["length"] == pytest.approx(8, abs=0.1)
    assert sorted(graph["nodes"][stair[end]][2] for end in "ab") == [0, 4]


def test_a_floor_no_stairs_reach_is_left_out_and_reported():
    plans = traced({("MC", "1"): [[(10, 25), (90, 25)]], ("MC", "2"): [[(10, 25), (90, 25)]]})
    graph, _, issues = compile_graph([building("MC", 0, 0, 100, 50)], plans=plans, **OUTSIDE)
    assert graph["levels"] == [{"building": "MC", "floor": "1"}]
    assert issues == ["graph: 2 points of MC floor 2 can't be reached"]


def test_stairs_that_miss_the_corridor_are_reported():
    plans = traced({("MC", "1"): [[(10, 25), (40, 25)]], ("MC", "2"): [[(48, 25), (90, 25)]]}, [("MC", "1", "2", (40, 25), (48, 30))])
    _, _, issues = compile_graph([building("MC", 0, 0, 100, 50)], plans=plans, **OUTSIDE)
    assert "graph: no corridor meets MC's stairs 1–2 on floor 2" in issues


def test_with_no_plans_there_are_stairs_where_a_bridge_comes_in_upstairs():
    bridge = connection("c", "bridge", {"A": ["2"], "B": ["1"]}, paths=[{"points": [at(50, 25), at(60, 25)], "from": 0, "to": 1, "width": 2.5}])
    graph, _, issues = compile_graph(
        [building("A", 0, 0, 50, 50), building("B", 60, 0, 100, 50)],
        connections=[bridge],
        doors=[door("A-door", "A", 30, 50)],
        corridors=[[(10, 25), (50, 25)], [(60, 25), (90, 25)]],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    assert issues == []
    assert joins(graph, "bridge") == between((("A", "2"), ("B", "1")))
    assert joins(graph, "stairs") == between((("A", "1"), ("A", "2")))
    # Nobody knows which floor the door is on, so it opens on both.
    assert joins(graph, "door") == between((("A", "1"), None), (("A", "2"), None))


def test_a_door_joins_its_corridor_and_the_footpath():
    graph, notes, _ = compile_graph(
        [building("MC", 0, 0, 100, 50)],
        doors=[door("MC-door", "MC", 30, 50)],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    assert notes["noWayIn"] == [] and notes["noWayOut"] == []
    node = graph["doors"]["MC-door"]
    [stub] = edges_of(graph, "door")
    assert stub["b"] == node and level_of(graph, node) is None and not stub.get("oneWay")
    assert any(node in (e["a"], e["b"]) for e in edges_of(graph, "outdoor"))
    # The corridor and the footpath were each split where the door joins them.
    assert len(edges_of(graph, "corridor")) == 3  # door, and the building's own arrival point
    assert len(edges_of(graph, "outdoor")) == 3


@pytest.mark.parametrize("kind", ["exit", "stairwell"])
def test_a_door_to_leave_by_lets_people_out_but_not_in(kind):
    graph, _, _ = compile_graph(
        [building("MC", 0, 0, 100, 50)],
        doors=[door("MC-door", "MC", 30, 50, kind=kind)],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    [stub] = edges_of(graph, "door")
    assert stub["oneWay"] is True and stub["b"] == graph["doors"]["MC-door"]


@pytest.mark.parametrize(("kind", "top", "joined"), [("exit", 45, True), ("exit", 30, False), ("entrance", 30, True)])
def test_nobody_is_sent_through_rooms_to_a_door_to_leave_by(kind, top, joined):
    """The hall stops `top` meters up a building whose door is at 50, so an exit far from it leaves from a room."""
    plans = traced({("MC", "1"): [[(10, 25), (90, 25)]]})
    plans.floors["MC", "1"].hall = [[[at(x, y) for x, y in ((0, 20), (100, 20), (100, top), (0, top), (0, 20))]]]
    graph, notes, _ = compile_graph(
        [building("MC", 0, 0, 100, 50)],
        plans=plans,
        doors=[door("MC-door", "MC", 30, 50, kind=kind)],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    assert bool(edges_of(graph, "door")) == joined
    assert notes["noWayIn"] == ([] if joined else ["MC-door"])
    assert "MC-door" in graph["doors"]  # still somewhere to go, by the footpath


def test_a_door_opens_on_the_floor_nearest_the_ground_unless_someone_checked():
    """Floor 2's hall runs closer to the door, but floor 1 is the one at street level."""

    def floor(verified, drawn=None):
        plans = traced({("MC", "1"): [[(10, 25), (40, 25)]], ("MC", "2"): [[(10, 28), (40, 28), (48, 25), (90, 25)]]}, [("MC", "1", "2", (40, 25), (48, 25))])
        plans.doors = {"MC-door": drawn} if drawn else {}
        own = door("MC-door", "MC", 30, 50, level="2", verified=verified)
        graph, _, _ = compile_graph([building("MC", 0, 0, 100, 50)], plans=plans, doors=[own], footpaths=[footpath((0, 70), (100, 70))])
        [stub] = edges_of(graph, "door")
        assert own["floor"] == level_of(graph, stub["a"])[1]
        return own["floor"]

    assert floor(verified=False) == "1"
    assert floor(verified=True) == "2"
    # Or the floor plans show it, unless someone who was there says otherwise.
    assert floor(verified=False, drawn="2") == "2"
    assert floor(verified=True, drawn="1") == "2"


def test_a_door_wont_join_a_footpath_through_a_building():
    graph, notes, _ = compile_graph(
        [building("A", 0, 0, 100, 50), building("B", 0, 55, 100, 90)],
        doors=[door("A-door", "A", 30, 50), door("B-door", "B", 30, 90)],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 100), (100, 100))],
    )
    assert notes["noWayOut"] == ["A-door"]


def test_a_door_that_moves_onto_its_wall_is_reached_from_where_it_was_mapped():
    # Its wall was made plainer, so it stands 2 m further in than where the footpath comes to.
    moved = {**door("A-door", "A", 30, 48), "porch": at(30, 50)}
    graph, notes, _ = compile_graph(
        [building("A", 0, 0, 100, 48), building("B", 0, 48, 28, 60), building("C", 32, 48, 100, 60)],
        doors=[moved], corridors=[[(10, 25), (90, 25)]], footpaths=[footpath((0, 70), (100, 70))],
    )
    assert notes["noWayOut"] == [] and "porch" not in moved


def test_a_door_with_no_other_way_joins_the_nearest_footpath_regardless():
    graph, notes, _ = compile_graph(
        [building("A", 0, 0, 100, 50), building("B", 0, 55, 100, 90)],
        doors=[door("A-door", "A", 30, 50), door("B-door", "B", 30, 90)],
        footpaths=[footpath((0, 100), (100, 100))],
    )
    assert notes["noWayOut"] == ["A-door"]
    assert notes["cutOff"] == []
    assert set(graph["doors"]) == {"A-door", "B-door"}


def test_a_stub_stays_inside_its_building():
    # An L: the door is on the far arm, and a straight line to the corridor would cross the notch.
    outline = [at(0, 0), at(100, 0), at(100, 20), at(20, 20), at(20, 100), at(0, 100), at(0, 0)]
    shape = {"code": "L", "parts": [{"outline": outline, "holes": []}], "shown": "1"}
    _, notes, _ = compile_graph(
        [shape],
        doors=[door("L-door", "L", 20, 90)],
        corridors=[[(90, 10), (60, 10)]],
        footpaths=[footpath((30, 90), (30, 110))],
    )
    assert notes["noWayIn"] == ["L-door"]


def test_a_building_with_lines_has_one_arrival_point_on_them():
    graph, _, _ = compile_graph(
        [building("MC", 0, 0, 100, 50, label=at(50, 40))],
        doors=[door("MC-door", "MC", 30, 50)],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    entry = graph["buildings"]["MC"]
    assert entry["hasLines"] is True and len(entry["anchors"]) == 1
    lon, lat = graph["nodes"][entry["anchors"][0]][:2]
    assert abs(FRAME.to_meters([lon, lat])[0] - 50) < 0.01


def test_a_building_without_lines_is_reached_at_its_doors():
    graph, notes, _ = compile_graph(
        [building("DP", 0, 0, 100, 50)],
        doors=[door("DP-a", "DP", 30, 50), door("DP-b", "DP", 70, 50)],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    assert notes["noLines"] == ["DP"]
    entry = graph["buildings"]["DP"]
    assert entry["hasLines"] is False
    assert sorted(entry["anchors"]) == sorted(graph["doors"].values())


def test_a_line_reaching_a_building_with_none_of_its_own_arrives_there():
    graph, _, _ = compile_graph(
        [building("SLC", 0, 0, 50, 50), building("PAC", 50, 0, 100, 50)],
        doors=[door("SLC-door", "SLC", 30, 50), door("PAC-door", "PAC", 70, 50)],
        corridors=[[(10, 25), (49.8, 25)]],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    assert len(graph["buildings"]["PAC"]["anchors"]) == 2


def test_a_building_with_no_doors_or_lines_is_reached_by_the_nearest_footpath():
    graph, _, _ = compile_graph([building("LHI", 0, 0, 100, 50)], footpaths=[footpath((0, 70), (100, 70))])
    assert len(graph["buildings"]["LHI"]["anchors"]) == 1


def test_closed_connections_arent_routed():
    bridge = connection("c", "bridge", {"A": ["1"], "B": ["1"]}, paths=[{"points": [at(50, 25), at(60, 25)], "from": 0, "to": 1, "width": 2.5}], closed=True)
    graph, _, _ = compile_graph(
        [building("A", 0, 0, 50, 50), building("B", 60, 0, 100, 50)],
        connections=[bridge],
        doors=[door("A-door", "A", 30, 50)],
        corridors=[[(10, 25), (50, 25)], [(60, 25), (90, 25)]],
        footpaths=[footpath((0, 70), (100, 70))],
    )
    assert edges_of(graph, "bridge") == []


def test_a_tunnel_cut_by_a_junction_keeps_the_floors_of_its_ends():
    tunnel = connection(
        "t", "tunnel", {"A": ["1"], "B": ["B"], "C": ["2"]},
        paths=[
            {"points": [at(50, 25), at(75, 25), at(100, 25)], "from": 0, "to": 2, "width": 2.5},
            {"points": [at(75, 25), at(75, 60)], "from": None, "to": 1, "width": 2.5},
        ],
    )
    graph, _, _ = compile_graph(
        [building("A", 0, 0, 50, 50), building("B", 50, 60, 100, 100), building("C", 100, 0, 150, 50)],
        connections=[tunnel],
        doors=[door("A-door", "A", 30, 50)],
        corridors=[[(10, 25), (50, 25)], [(75, 60), (75, 90)], [(100, 25), (140, 25)]],
        footpaths=[footpath((0, 110), (150, 110))],
    )
    # The junction itself is on no floor of any building.
    assert joins(graph, "tunnel") == between((("A", "1"), None), (("B", "B"), None), (("C", "2"), None))


def test_islands_of_footpath_are_dropped():
    graph, _, _ = compile_graph(
        [building("MC", 0, 0, 100, 50)],
        doors=[door("MC-door", "MC", 30, 50)],
        footpaths=[footpath((0, 70), (100, 70), (200, 70)), footpath((500, 500), (510, 500))],
    )
    assert max(FRAME.to_meters(n)[0] for n in graph["nodes"]) < 300


def test_node_numbers_are_valid_after_renumbering():
    graph, _, _ = compile_graph(
        [building("MC", 0, 0, 100, 50)],
        doors=[door("MC-door", "MC", 30, 50)],
        corridors=[[(10, 25), (90, 25)]],
        footpaths=[footpath((0, 70), (100, 70)), footpath((500, 500), (510, 500))],
    )
    count = len(graph["nodes"])
    assert all(0 <= e["a"] < count and 0 <= e["b"] < count for e in graph["edges"])
    assert all(0 <= n < count for n in graph["doors"].values())
    assert not math.isnan(sum(e["length"] for e in graph["edges"]))
