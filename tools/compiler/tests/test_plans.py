import plans


def feature(kind, **properties):
    return {"type": "Feature", "properties": {"kind": kind, **properties}, "geometry": None}


def test_corridors_come_from_the_plans_and_bridges_stay():
    lines = [feature("corridor", old=True), feature("bridge"), feature("tunnel")]
    replaced = plans.replace_corridors(lines, [feature("corridor", new=True), feature("hall", code="MC")])
    assert [f["properties"]["kind"] for f in replaced] == ["bridge", "tunnel", "corridor"]
    assert replaced[-1]["properties"]["new"]


def test_shapes_leave_the_walking_lines_out():
    issues = []
    assert plans.shapes([feature("corridor"), feature("hall", code="MC")], {"MC"}, issues) == [feature("hall", code="MC")]
    assert issues == []


def test_unknown_kinds_and_buildings_are_errors():
    issues = []
    plans.shapes([feature("moat", code="MC"), feature("hall", code="XX")], {"MC"}, issues)
    assert [i.severity for i in issues] == ["error", "error"]
    assert "moat" in issues[0].message and "XX" in issues[1].message
