import math

import pytest
from scene_mesh import MapFrame
from scene_train import joined, tracks
from shapely.geometry import LineString, box

ORIGIN = {"longitude": -80.544, "latitude": 43.472}
FRAME = MapFrame(ORIGIN)


def lonlat(x, y):
    """Close enough to where the map frame has a point this near the origin."""
    return [ORIGIN["longitude"] + math.degrees(x / FRAME.scale), ORIGIN["latitude"] + (y / FRAME.point([ORIGIN["longitude"], ORIGIN["latitude"] + 1e-3])[1]) * 1e-3]


def rail(way, *points):
    return {"properties": {"kind": "rail", "osmId": way},
            "geometry": {"type": "LineString", "coordinates": [lonlat(*p) for p in points]}}


RAILS = [rail("way/1", (0, -300), (0, 0)), rail("way/2", (0, 300), (0, 0)), rail("way/3", (9, 0), (9, 300))]
PATCH = box(-100, -200, 100, 200)


def spec(*ways, stop=(3, 40)):
    return {"name": "north", "stop": lonlat(*stop), "ways": list(ways)}


def test_ways_join_whichever_way_round_they_were_drawn():
    line = joined("north", [LineString([(0, 5), (0, 0)]), LineString([(0, 9), (0, 5)])])
    assert list(line.coords) == [(0, 0), (0, 5), (0, 9)]
    with pytest.raises(ValueError, match="gap"):
        joined("north", [LineString([(0, 0), (0, 5)]), LineString([(3, 5), (3, 9)])])


def test_a_track_runs_a_little_past_the_map_the_way_its_ways_are_listed():
    [north] = tracks([spec("way/1", "way/2")], RAILS, PATCH, FRAME)
    assert north["points"][0] == pytest.approx([0, -245], abs=0.1)
    assert north["points"][-1] == pytest.approx([0, 245], abs=0.1)
    assert [north["enter"], north["leave"], north["stop"]] == pytest.approx([45, 445, 285], abs=0.1)
    [south] = tracks([spec("way/2", "way/1")], RAILS, PATCH, FRAME)
    assert south["points"][0] == pytest.approx([0, 245], abs=0.1)
    assert south["stop"] == pytest.approx(205, abs=0.1)


@pytest.mark.parametrize("wrong, reason", [
    (spec("way/1", "way/9"), "no rails"),
    (spec("way/1", "way/3"), "gap"),
    (spec("way/1", "way/2", stop=(0, 230)), "off the map"),
])
def test_a_track_that_cannot_be_run_is_an_error(wrong, reason):
    with pytest.raises(ValueError, match=reason):
        tracks([wrong], RAILS, PATCH, FRAME)
