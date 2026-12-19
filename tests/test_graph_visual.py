"""Visual contracts use measured data only."""

import copy
import json
import pytest
from plume.cli import main
from plume.graph import draft

SPEC = dict(version=1, routes=[dict(route="GET /", file="app.py")])
DESIGN = dict(version=1, palette={"ink": "#0a0b0c"}, pages={"GET /": "Desk"})


def example():
    frame = dict(
        route="GET /",
        viewport=[390, 844],
        width=390,
        height=900,
        landmarks={
            "title": dict(box=[-1, 0, 55, 21], style=["700", "14px"], text="Desk")
        },
    )
    return dict(
        version=1,
        box_tolerance=4,
        channel_tolerance=16,
        background=[250, 245, 229],
        style_fields=["weight", "size"],
        frames={"phone": frame},
    )


def test_box_boundary_and_drift():
    c = example()
    actual = copy.deepcopy(c["frames"])
    row = actual["phone"]["landmarks"]["title"]
    row["box"][0] += 4
    graph = draft(SPEC)
    assert graph.compare_visual(c, actual, design=DESIGN)["ok"]
    row["box"][3] += 4.1
    row["text"] = "Desk!"
    row["style"][1] = "10px"
    actual["phone"]["width"] = 401
    result = graph.compare_visual(c, actual)
    assert not result["ok"]
    frame = result["frames"]["phone"]
    assert frame["overflow"] and frame["style"] == dict(matched=1, total=2)
    assert frame["drift"] == {"title": ["style:size", "text", "box"]}


def test_missing_and_extra_both_count():
    c = example()
    other = copy.deepcopy(c["frames"])
    landmarks = other["phone"]["landmarks"]
    landmarks["other"] = landmarks.pop("title")
    frame = draft(SPEC).compare_visual(c, other)["frames"]["phone"]
    assert frame["drift"] == {"title": ["missing"], "other": ["extra"]}
    assert frame["box"] == frame["text"] == dict(matched=0, total=2)
    assert frame["style"] == dict(matched=0, total=4)


@pytest.mark.parametrize(
    "changes",
    [
        dict(version=True),
        dict(style_fields=["type", "type"]),
        dict(box_tolerance=float("inf")),
        dict(background=[False, 0, 0]),
        dict(channel_tolerance=-1),
        dict(frames={}),
        dict(script="bad"),
    ],
)
def test_invalid_contract(changes):
    with pytest.raises(ValueError):
        draft(SPEC).compare_visual(example() | changes)


@pytest.mark.parametrize(
    "changes",
    [
        dict(viewport=[391, 844]),
        dict(route="GET /missing"),
        dict(height=True),
        dict(landmarks={}),
    ],
)
def test_invalid_measurement(changes):
    c = example()
    with pytest.raises(ValueError):
        draft(SPEC).compare_visual(c, {"phone": c["frames"]["phone"] | changes})


def test_invalid_landmarks_and_coverage():
    c = example()
    graph = draft(SPEC)
    with pytest.raises(ValueError):
        graph.compare_visual(c, {"extra": c["frames"]["phone"]})
    for change in [dict(pages={"GET /missing": {}}), dict(palette={"x": "url(bad)"})]:
        with pytest.raises(ValueError):
            graph.compare_visual(c, design=DESIGN | change)
    for box in [[0, 0, -1, 2], [float("nan"), 0, 0, 0], [0, 0, 2]]:
        c["frames"]["phone"]["landmarks"]["title"]["box"] = box
        with pytest.raises(ValueError):
            graph.compare_visual(c)


def test_visual_cli(tmp_path, capsys):
    c = example()

    def file(name, obj):
        p = tmp_path / name
        p.write_text(json.dumps(obj))
        return str(p)

    args = ["graph", "--draft", file("draft", SPEC), "--design", file("design", DESIGN)]
    assert main(args) == 1
    assert "--visual" in capsys.readouterr().out
    args += ["--visual", file("visual", c)]
    assert main(args) == 0
    assert not json.loads(capsys.readouterr().out)["compared"]
    args += ["--observations", file("obs", c["frames"])]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["compared"]
    c["frames"]["phone"]["height"] = 930
    file("obs", c["frames"])
    assert main(args) == 1
    assert not json.loads(capsys.readouterr().out)["ok"]
    file("obs", None)
    assert main(args) == 1
    assert "error" in json.loads(capsys.readouterr().out)
