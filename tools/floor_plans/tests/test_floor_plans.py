"""The tool on a made-up floor plan, since the real ones aren't in git."""

import json
import math
from dataclasses import replace
from types import SimpleNamespace

import pytest

for needed in ("cv2", "networkx", "pymupdf", "skimage"):
    pytest.importorskip(needed, reason="needs tools/floor_plans/requirements.txt")

import numpy as np
import pymupdf
import shapely
import halls
from halls import MOST_TURNING, Choice, drawn, read, runs, shape, turning
from library import Floor, Library
from settle import FEWEST, Ground, settle, together
from shapely.affinity import rotate, translate
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union
from sheet import METERS_PER_POINT, Sheet, fit, layer_kind
from spaces import Spaces, split
from stack import stack, wall_points
from stairs import Flight, walls_inside, with_walls
from storeys import storey
from tidy import PIXELS_PER_METER, clean, wall_directions
from walls import outline

SCALE = 200
TURN = 27  # degrees the building is turned from the sheet
SHELL = [(0, 0), (40, 0), (40, 20), (12, 20), (12, 30), (0, 30)]  # an L, so only one way round fits
HALL = box(0, 9, 40, 12)
STAIRS = box(1, 13, 4.6, 14.5)


def on_page(x: float, y: float) -> pymupdf.Point:
    return pymupdf.Point(60 + x / (SCALE * METERS_PER_POINT), 500 - y / (SCALE * METERS_PER_POINT))


def on_map(shape):
    return translate(rotate(shape, TURN, origin=(0, 0)), 500, -300)


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    """A hall across an L-shaped building, a room on each side of it with a door that swings
    into the hall, and a flight of stairs on a stair layer. Drawn in meters, y up."""
    document = pymupdf.open()
    page = document.new_page(width=700, height=560)
    layers = {name: document.add_ocg(name) for name in ("A-WALL", "A-DOOR", "A-STAIR", "ROOM-NUMBERS")}
    at = on_page

    def draw(layer, *lines):
        for a, b in lines:
            page.draw_line(at(*a), at(*b), width=0.5, oc=layers[layer])

    draw("A-WALL", *zip(SHELL, SHELL[1:] + SHELL[:1]))
    draw(
        "A-WALL",
        ((0, 9), (20, 9)),
        ((21, 9), (40, 9)),
        ((20, 0), (20, 9)),
        ((12, 12), (30, 12)),
        ((31, 12), (40, 12)),
        ((12, 12), (12, 20)),
    )
    draw("A-WALL", ((0, 17), (12, 17)))
    for x, y, up in ((20, 9, 1), (30, 12, -1)):
        swing = [(x + math.cos(math.radians(a)), y + up * math.sin(math.radians(a))) for a in range(0, 91, 10)]
        draw("A-DOOR", ((x, y), (x, y + up)), *zip(swing, swing[1:]))
    x0, y0, x1, y1 = STAIRS.bounds
    draw(
        "A-STAIR",
        *(((x, y0), (x, y1)) for x in np.arange(x0, x1 + 0.01, 0.3)),
        ((x0, y0), (x1, y0)),
        ((x0, y1), (x1, y1)),
    )
    draw("ROOM-NUMBERS", ((5, 3), (15, 3)), ((5, 9), (5, 12)))
    path = tmp_path_factory.mktemp("plan") / "plan.pdf"
    document.save(path)
    return Sheet(path)


@pytest.fixture(scope="module")
def spaces(plan):
    building = on_map(Polygon(SHELL))
    return split(plan, fit(plan, building), building)


def trace(spaces, choice):
    """The floor as if every flight drawn on it turned out to be a stair."""
    found = read(spaces, choice)
    return shape(spaces, choice, found, [flight.box for flight in found.flights])


def picture_point(spaces, x, y):
    spot = on_map(Point(x, y))
    scaled = PIXELS_PER_METER * spaces.zoom
    return ((spot.x - spaces.origin[0]) * scaled, (spaces.origin[1] - spot.y) * scaled)


def test_a_sheet_is_laid_on_its_outline(plan):
    placed = fit(plan, on_map(Polygon(SHELL)))
    assert placed.scale == pytest.approx(SCALE, rel=0.01)
    assert placed.off < 0.3
    corner = placed([(60, 500)])[0]
    assert math.dist(corner, on_map(Point(0, 0)).coords[0]) < 0.4


def test_layers_with_nothing_to_walk_between_are_left_out(plan):
    assert {stroke.kind for stroke in plan.strokes} == {"wall", "door", "stair"}


def test_only_the_chosen_space_becomes_a_hall(spaces):
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)]))
    halls = unary_union(traced.halls)
    # The hall opens into the stairs' end of the L, and nothing closes that off.
    expected = on_map(unary_union([HALL, box(0, 12, 12, 17)]))
    assert halls.symmetric_difference(expected).area < 0.08 * expected.area
    for room in ((10, 4), (30, 4), (25, 16), (6, 24)):
        assert not halls.contains(on_map(Point(room)))


def test_halls_have_straight_walls(spaces):
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)]))
    assert sum(len(h.exterior.coords) for h in traced.halls) < 14
    assert min(abs(d - TURN) for d in spaces.directions) < 1


def test_a_flight_beside_a_hall_is_found(spaces):
    [flight] = read(spaces, Choice(at=[picture_point(spaces, 25, 10.5)])).flights
    assert flight.box.intersection(on_map(STAIRS)).area > 0.75 * STAIRS.area
    assert flight.box.area < 1.3 * STAIRS.area
    # It climbs across its treads, which here is along the building.
    assert abs((flight.heading - TURN + 90) % 180 - 90) < 3


def test_a_dropped_area_has_no_hall_or_stairs(spaces):
    corners = [picture_point(spaces, x, y) for x, y in ((-1, 12), (12, 12), (12, 18), (-1, 18))]
    choice = Choice(at=[picture_point(spaces, 25, 10.5)], drop=[corners])
    assert read(spaces, choice).flights == []
    assert unary_union(trace(spaces, choice).halls).intersection(on_map(box(0, 12.5, 12, 17))).area < 1


def test_lines_go_around_an_open_stairwell(spaces):
    well = [picture_point(spaces, x, y) for x, y in ((4, 9.8), (9, 9.8), (9, 14), (4, 14))]
    choice = {"at": [picture_point(spaces, 25, 10.5)]}
    walked = lambda **more: unary_union(trace(spaces, Choice(**choice, **more)).lines)
    inside = on_map(box(4.5, 10.3, 8.5, 13.5))
    assert walked().intersects(inside)
    assert not walked(around=[well]).intersects(inside)
    halls = unary_union(trace(spaces, Choice(**choice, around=[well])).halls)
    assert halls.contains(inside.centroid)  # still floor, only not walked across


def test_a_hall_off_another_sheet_is_taken_as_it_is(spaces):
    corners = [(41, 9), (50, 9), (50, 12), (41, 12)]
    traced = trace(spaces, Choice(extra=[[picture_point(spaces, x, y) for x, y in corners]]))
    assert unary_union(traced.halls).symmetric_difference(on_map(Polygon(corners))).area < 0.5


@pytest.mark.parametrize(
    ("layer", "kind"),
    [("A-WALL-FULL", "wall"), ("S-STRS", "stair"), ("S-STRS-ANNO", "other"), ("next-door|A-WALL", None)],
)
def test_layers_are_told_apart_by_name(layer, kind):
    assert layer_kind(layer) == kind


def test_a_choice_outside_the_building_is_an_error(spaces):
    with pytest.raises(ValueError, match="no space"):
        trace(spaces, Choice(at=[(3, 3)]))


def test_walking_lines_run_down_the_hall(spaces):
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)]))
    lines = unary_union(traced.lines)
    assert lines.length > 30
    assert lines.difference(unary_union(traced.halls).buffer(0.1)).length < 0.5
    assert lines.distance(on_map(Point(25, 10.5))) < 0.4


def test_doors_are_where_the_walls_have_gaps(spaces):
    doors = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)])).doors
    for x, y in ((20.5, 9), (30.5, 12)):
        spot = on_map(Point(x, y))
        assert any(door.distance(spot) < 0.4 and 0.6 < door.length < 1.6 for door in doors)
    assert all(on_map(Point(35, 9)).distance(door) > 2 for door in doors)


def test_a_storey_covers_what_its_outer_walls_go_around(spaces):
    building = on_map(Polygon(SHELL))
    assert unary_union(storey(spaces, building)).symmetric_difference(building).area < 1
    # The same drawing under a building mapped much bigger only fills its own part of it.
    bigger = on_map(box(0, 0, 40, 60))
    wide = replace(spaces, inside=np.ones_like(spaces.inside))
    drawn = unary_union(storey(wide, bigger))
    assert drawn.symmetric_difference(building).area < 0.1 * building.area
    assert unary_union(storey(wide, bigger, whole=True)).equals(bigger)


def test_a_room_whose_outer_wall_is_drawn_open_can_be_filled_in(spaces):
    building = on_map(Polygon(SHELL))
    corner = [picture_point(spaces, x, y) for x, y in ((21, -1), (41, -1), (41, 8.5), (21, 8.5))]
    left = 1 - drawn(spaces, [corner])
    leaky = replace(spaces, walls=spaces.walls * left, labels=spaces.labels * left)
    room = on_map(box(22, 1, 39, 8))
    assert unary_union(storey(leaky, building)).intersection(room).area < 0.1 * room.area
    assert unary_union(storey(leaky, building, rooms=[corner])).symmetric_difference(building).area < 0.03 * building.area


def test_a_floor_is_laid_over_the_one_below_it(plan):
    placed = fit(plan, on_map(Polygon(SHELL)))
    below = placed(wall_points(plan, 0.3 / (SCALE * METERS_PER_POINT)))
    # Told only the scale is off by half, it finds the same place again.
    again, agreement = stack(plan, below, replace(placed, scale=placed.scale * 2))
    assert agreement > 0.9
    assert again.scale == pytest.approx(placed.scale, rel=0.01)
    corners = np.array([(60, 500), (300, 400)])
    assert np.abs(again(corners) - placed(corners)).max() < 0.3


def test_a_partition_is_read_as_its_straight_walls():
    mark = np.zeros((80, 160), bool)
    mark[10:14, 5:150] = True  # 12 m of wall along
    mark[10:70, 80:84] = True  # and 5 m across it
    mark[40:46, 20:26] = True  # lettering
    walls = runs(mark, [0.0])
    assert len(walls) == 2
    lengths = sorted(np.linalg.norm(corners[1] - corners[0]) / PIXELS_PER_METER for corners in walls)
    assert lengths == pytest.approx([60 / PIXELS_PER_METER, 145 / PIXELS_PER_METER], abs=0.5)


def test_doors_ajar_turn_more_than_a_curved_wall():
    around = np.linspace(0, math.pi, 12)
    curve = np.concatenate([np.stack([np.cos(around), np.sin(around)], 1) * r for r in (10, 9.7)])
    curve[12:] = curve[12:][::-1]
    zigzag = np.array([(x, x % 2) for x in range(14)] + [(x, x % 2 + 0.2) for x in range(13, -1, -1)], float)
    assert turning(curve) < MOST_TURNING < turning(zigzag)


def test_a_door_swing_is_filled_and_a_doorway_cut_off():
    mask = np.zeros((20 * 12, 30 * 12), np.uint8)
    mask[5 * 12 : 8 * 12, 24:-24] = 1  # a 3 m hall
    mask[8 * 12 : 9 * 12, 120:132] = 1  # a 1 m doorway off its side
    mask[5 * 12 : 6 * 12, 200:201] = 0  # an open door, drawn as a line
    cleaned = clean(mask, [0.0], np.ones_like(mask))
    assert cleaned[8 * 12 + 4, 125] == 0
    assert cleaned[5 * 12 + 4, 200] == 1


def test_small_jogs_in_a_wall_are_ironed_out():
    ragged = Polygon([(0, 0), (10, 0.1), (10, 0.3), (20, 0.2), (20, 3), (12, 3.1), (12, 2.9), (0, 3)])
    tidied = outline(ragged, [0.0])
    assert len(tidied.exterior.coords) == 5
    assert tidied.symmetric_difference(ragged).area < 5


def test_wall_directions_come_longest_first():
    walls = np.array([[(0, 0), (30, 0)], [(0, 0), (0, 20)], [(0, 0), (10 * math.cos(0.7), 10 * math.sin(0.7))]])
    first, second = wall_directions(walls)
    assert min(first, 90 - first) < 1
    assert second == pytest.approx(math.degrees(0.7), abs=1)


def blank(width, height, *walls, lettering=()):
    """A floor in meters, y up, with nothing drawn on it but `walls`, and marks that aren't."""
    size = (height * PIXELS_PER_METER, width * PIXELS_PER_METER)

    def picture(shapes):
        image = np.zeros(size, np.uint8)
        for left, low, right, top in shapes:
            image[round((height - top) * PIXELS_PER_METER) : round((height - low) * PIXELS_PER_METER), round(left * PIXELS_PER_METER) : round(right * PIXELS_PER_METER)] = 1
        return image

    nothing, everywhere = np.zeros(size, np.uint8), np.ones(size, np.uint8)
    return Spaces(nothing.astype(int), np.zeros(1), picture([*walls, *lettering]) * 255, nothing, [], everywhere, picture(walls), (0.0, float(height)), [0.0], 0.0)


def test_an_opening_over_the_floor_below_is_no_hall(spaces):
    corners = [(24, 9.3), (28, 9.3), (28, 11.7), (24, 11.7)]
    traced = trace(spaces, Choice(at=[picture_point(spaces, 34, 10.5)], void=[[picture_point(spaces, *c) for c in corners]]))
    assert unary_union(traced.voids).symmetric_difference(on_map(Polygon(corners))).area < 0.5
    assert unary_union(traced.halls).intersection(on_map(box(25, 10, 27, 11))).area < 0.1


def test_what_only_looks_like_steps_makes_no_stair(spaces):
    x0, y0, x1, y1 = STAIRS.buffer(0.3).bounds
    benches = [picture_point(spaces, x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    assert read(spaces, Choice(at=[picture_point(spaces, 25, 10.5)], flat=[benches])).flights == []


def test_what_stands_on_the_roof_beside_a_storey_isnt_part_of_it(spaces):
    building = on_map(Polygon(SHELL))
    roof = [picture_point(spaces, x, y) for x, y in ((-1, 20), (13, 20), (13, 31), (-1, 31))]
    [covered] = storey(spaces, building, roof=[roof])
    assert covered.symmetric_difference(on_map(box(0, 0, 40, 20))).area < 0.05 * building.area


HALL_WALLS = [(1.8, 5.9, 12.2, 6.1), (1.8, 1.9, 12.2, 2.1), (1.9, 2, 2.1, 6), (11.9, 2, 12.1, 6)]


def without(wall, *gap):
    """A wall along the picture with a gap in it."""
    (left, low, right, top), (start, end) = wall, gap
    return [(left, low, start, top), (end, low, right, top)]


def test_a_gap_in_a_wall_is_a_door_and_a_wide_one_around_a_corner_is_no_wall():
    top, *rest = HALL_WALLS
    doors, bare = halls.along_edge(box(2, 2, 12, 6), blank(14, 8, *without(top, 5, 6), *rest))
    assert len(doors) == 1 and doors[0].centroid.distance(Point(5.5, 6)) < 0.2 and bare == []
    bottom, left, right = rest
    # 1.7 m along one wall and 1.7 m down the next: too wide for a door between them.
    corner = [(1.8, 5.9, 10.3, 6.1), bottom, left, (11.9, 2, 12.1, 4.3)]
    doors, bare = halls.along_edge(box(2, 2, 12, 6), blank(14, 8, *corner))
    assert doors == [] and len(bare) == 2 and all(edge.distance(Point(12, 6)) < 0.3 for edge in bare)


def test_a_word_in_a_hall_is_no_partition():
    where = (6, 3.8, 8.6, 4.1)
    find = lambda floor: halls.standing(box(2, 2, 12, 6), floor, [], np.zeros_like(floor.walls))
    [wall] = find(blank(14, 8, *HALL_WALLS, where))
    assert wall.symmetric_difference(box(*where)).area < 0.3
    assert find(blank(14, 8, *HALL_WALLS, lettering=[where])) == []


def test_the_edge_of_an_opening_overhead_is_no_wall():
    void, hairline, wall = box(4, 4, 8, 8), box(4, 3.97, 8, 4.03), box(4, 7.85, 8, 8.15)
    assert halls.not_overhead([hairline, wall], [void]) == [wall]
    assert halls.not_overhead([hairline, wall], []) == [hairline, wall]


def test_floor_shut_in_under_a_landing_is_no_hall():
    hall, blocked, before = (np.zeros((10 * 12, 30 * 12), np.uint8) for _ in range(3))
    hall[:, :] = 1
    blocked[: 4 * 12, 25 * 12 : 26 * 12] = blocked[3 * 12 : 4 * 12, 25 * 12 :] = 1  # around 12 square meters in a corner
    before[:, :12] = 1  # people come from the west
    shut = halls.shut_in(hall, blocked, before)
    assert shut[12, 28 * 12] == 1 and shut[12, 5 * 12] == 0
    before[12, 28 * 12] = 1  # unless a stair starts from in there
    assert halls.shut_in(hall, blocked, before)[12, 28 * 12] == 0


def test_a_stairwells_walls_are_found_past_its_treads():
    # Treads from 4 to 8, in a well whose walls are 0.3 m to each side and 1.5 m past the far end.
    walls = [(3.8, 2.6, 9.7, 2.7), (3.8, 5.3, 9.7, 5.4), (9.5, 2.6, 9.7, 5.4)]
    flight = Flight(0.0, 4.0, 8.0, 3.0, 5.0)
    past_low, past_high, left, right = with_walls(flight, blank(14, 8, *walls)).walls
    assert past_low == math.inf and past_high == pytest.approx(1.5, abs=0.15)
    assert left == pytest.approx(0.3, abs=0.15) and right == pytest.approx(0.3, abs=0.15)


def test_only_walls_well_inside_a_box_count_against_it():
    floor = blank(14, 8, (4, 2, 10, 2.15), (7, 2, 7.15, 6))
    assert walls_inside(floor, box(4, 2, 10, 6)) == pytest.approx(3.4, abs=0.4)
    assert walls_inside(floor, box(7.1, 2, 10, 6)) == 0


def test_a_floor_a_little_out_of_place_settles_on_the_one_below(plan):
    building = on_map(Polygon(SHELL))
    right = fit(plan, building)
    ground = Ground(building)
    below = ground.walls(plan, right)
    settled, _ = settle(plan, replace(right, shift=right.shift + [2.5, -1.8]), below, ground)
    corners = np.array([(60, 500), (300, 400)])
    assert np.abs(settled(corners) - right(corners)).max() < 0.25
    # Where nothing of it matches, it stays where it was put.
    alone, _ = settle(plan, right, np.zeros_like(below), ground)
    assert alone is right


def test_a_floor_moves_the_way_most_of_its_pieces_agree_on():
    at = np.array([(x, y) for x in range(0, 60, 12) for y in range(0, 40, 12)], float)
    turn = 1.02 * np.array([[math.cos(0.01), -math.sin(0.01)], [math.sin(0.01), math.cos(0.01)]])
    moves = np.hstack([at, at @ turn.T + [0.6, -0.4] - at])
    moves[::5, 2:] = 1.9  # some matched the room next door
    grown, shift = together(moves)
    assert abs(grown) == pytest.approx(1.02, abs=1e-6) and np.angle(grown) == pytest.approx(0.01, abs=1e-6)
    assert shift == pytest.approx([0.6, -0.4], abs=1e-6)
    assert together(moves[: FEWEST - 1]) is None


def draw_walls(path, corners):
    """A sheet with nothing on it but a building's outer walls."""
    page = pymupdf.open().new_page(width=700, height=560)
    layer = page.parent.add_ocg("A-WALL")
    for a, b in zip(corners, corners[1:] + corners[:1]):
        page.draw_line(on_page(*a), on_page(*b), width=0.5, oc=layer)
    page.parent.save(path)


def test_a_plan_can_be_stretched_to_a_building_thats_mapped_out_of_shape(tmp_path):
    """The building is mapped a tenth too long and a tenth too narrow."""
    draw_walls(tmp_path / "plan.pdf", SHELL)
    mapped = on_map(Polygon([(x * 1.1, y * 0.9) for x, y in SHELL]))

    def off(**own):
        floors = {"1": {"sheet": "plan", **own}}
        (tmp_path / "halls.json").write_text(json.dumps({"together": [], "buildings": {"AA": {"main": "1", "floors": floors}}}))
        return Library(tmp_path, tmp_path / "cache", {"AA": mapped}).fit_main(Floor("AA", "1"))[0].off

    assert off() > 0.6
    assert off(stretch=[1.1, 0.9]) < 0.35


def test_a_floor_shorter_than_its_building_is_laid_over_the_one_thats_mapped(tmp_path):
    """The floor shown first stops 6 m short at one end, so it could go anywhere along the building."""
    upper = [(6, 0), (40, 0), (40, 20), (6, 20)]
    draw_walls(tmp_path / "lower.pdf", SHELL)
    draw_walls(tmp_path / "upper.pdf", upper)
    floors = {"1": {"sheet": "lower"}, "2": {"sheet": "upper"}}
    building = on_map(Polygon(SHELL))

    def misplaced(**own):
        """How far the upper floor's walls are from where they should be, at most."""
        (tmp_path / "halls.json").write_text(json.dumps({"together": [], "buildings": {"AA": {"main": "2", "floors": floors, **own}}}))
        found = Library(tmp_path, tmp_path / "cache", {"AA": building}).load(SimpleNamespace(map=map), [Floor("AA", "2")])[Floor("AA", "2")]
        rows, columns = np.nonzero(found.walls)
        walls = np.column_stack([columns, -rows]) / PIXELS_PER_METER + found.origin
        return shapely.distance(on_map(Polygon(upper)).exterior, shapely.points(walls)).max()

    assert misplaced() > 2
    assert misplaced(fitted="1") < 0.7  # the fit allows the outline 0.3 m, and walls have a thickness


@pytest.mark.parametrize("front", (1.2, 2.0))
@pytest.mark.parametrize("wall", (0.3, 0.45, 0.6))
def test_nobody_walks_between_a_stair_and_the_wall_its_drawn_along(front, wall):
    """A stair along the far side of a hall, 15 cm short of a thick wall."""
    stair = box(5, 1 + front, 9, 2.4 + front)
    far = 2.55 + front + wall
    floor = blank(14, 8, (0, 0, 14, 1), (0, far, 14, 8), (0, 0, 0.1, 8), (13.9, 0, 14, 8), (4.9, 2.55 + front, 9.1, 8))
    floor = replace(floor, labels=(floor.walls == 0).astype(int), area=np.array([0.0, 14 * 8]))
    corner = PIXELS_PER_METER * floor.zoom
    choice = Choice(at=[(2 * corner, (8 - 1.6) * corner)])
    lines = unary_union(shape(floor, choice, read(floor, choice), [stair]).lines)
    assert lines.intersects(box(6, 1, 8, 1 + front))
    assert not lines.intersects(box(5.2, 2.4 + front, 8.8, 8))
