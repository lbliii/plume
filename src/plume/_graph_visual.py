"""Validate a draft's visual expectations and compare inert browser measurements.

No page navigation, host imports, selector execution or image processing here.
"""

from sys import float_info
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def mapping(data, name):
    require(
        isinstance(data, dict)
        and data
        and all(isinstance(k, str) and k.strip() for k in data),
        f"Expected nonempty {name} object",
    )
    return data


def dimension(n):
    return type(n) is int and n > 0


def scalar(n):
    return type(n) in (int, float) and -float_info.max <= n <= float_info.max


def vector(v, length, check):
    return isinstance(v, list) and len(v) == length and all(check(c) for c in v)


def validate_frame(graph, name, frame, fields):
    mapping(frame, name)
    require(
        frame.keys() == {"route", "viewport", "width", "height", "landmarks"},
        f"Invalid frame fields in {name}",
    )
    route = frame["route"]
    require(
        isinstance(route, str)
        and route.startswith("GET ")
        and "route:" + route in graph.nodes,
        f"Expected a draft GET route in {name}",
    )
    require(
        vector(frame["viewport"], 2, dimension)
        and dimension(frame["width"])
        and dimension(frame["height"]),
        f"Invalid dimensions in {name}",
    )
    for key, item in mapping(frame["landmarks"], "landmarks").items():
        label = f"{name} / {key}"
        require(
            isinstance(item, dict) and item.keys() == {"box", "style", "text"},
            f"Invalid landmark in {label}",
        )
        box = item["box"]
        require(vector(box, 4, scalar) and min(box[2:]) >= 0, f"Invalid box in {label}")
        require(
            vector(item["style"], len(fields), lambda v: isinstance(v, str))
            and isinstance(item["text"], str),
            f"Invalid style or text in {label}",
        )


def compare_frame(target, actual, fields, tolerance):
    left, right = target["landmarks"], actual["landmarks"]
    names = left.keys() | right.keys()
    drift = {}
    boxes = texts = styles = 0
    for name in sorted(names):
        if name not in left or name not in right:
            drift[name] = ["extra" if name in right else "missing"]
            continue
        a, b = left[name], right[name]
        bad = [
            field
            for field, v, w in zip(fields, a["style"], b["style"], strict=True)
            if v != w
        ]
        styles += len(fields) - len(bad)
        issues = ["style:" + f for f in bad]
        if a["text"] == b["text"]:
            texts += 1
        else:
            issues.append("text")
        if all(
            abs(x - y) <= tolerance for x, y in zip(a["box"], b["box"], strict=True)
        ):
            boxes += 1
        else:
            issues.append("box")
        if issues:
            drift[name] = issues
    size = [actual["width"], actual["height"]]
    expected = [target["width"], target["height"]]
    return dict(
        ok=not drift and size == expected,
        size=size,
        expected_size=expected,
        overflow=actual["width"] > actual["viewport"][0],
        box=dict(matched=boxes, total=len(names)),
        text=dict(matched=texts, total=len(names)),
        style=dict(matched=styles, total=len(names) * len(fields)),
        drift=drift,
    )


def compare_visual(graph, contract, observations=None, *, design=None):
    mapping(contract, "visual contract")
    require(
        contract.keys()
        == {
            "version",
            "box_tolerance",
            "background",
            "channel_tolerance",
            "style_fields",
            "frames",
        }
        and type(contract["version"]) is int
        and contract["version"] == 1,
        "Invalid visual contract v1",
    )
    fields = contract["style_fields"]
    require(
        isinstance(fields, list)
        and fields
        and all(isinstance(f, str) and f.strip() for f in fields)
        and len(set(fields)) == len(fields),
        "Expected distinct style fields",
    )
    tolerance = contract["box_tolerance"]
    require(scalar(tolerance) and tolerance >= 0, "Invalid box tolerance")

    def channel(v):
        return type(v) is int and 0 <= v <= 255

    require(
        channel(contract["channel_tolerance"])
        and vector(contract["background"], 3, channel),
        "Invalid RGB policy",
    )
    frames = mapping(contract["frames"], "frames")
    for key, frame in frames.items():
        validate_frame(graph, key, frame, fields)
    routes = sorted({f["route"] for f in frames.values()})
    if design is not None:
        mapping(design, "design")
        require(
            type(design.get("version")) is int and design["version"] == 1,
            "Invalid design version",
        )
        palette = mapping(design.get("palette"), "palette")
        require(
            all(
                isinstance(v, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", v)
                for v in palette.values()
            ),
            "Expected #RRGGBB palette values",
        )
        require(
            set(mapping(design.get("pages"), "pages")) == set(routes),
            "Design pages must match visual routes",
        )
    result = dict(
        version=1,
        ok=True,
        routes=routes,
        frame_count=len(frames),
        compared=observations is not None,
    )
    if observations is not None:
        require(
            mapping(observations, "observations").keys() == frames.keys(),
            "Observation frame names must match the contract",
        )
        scores = {}
        for key, target in frames.items():
            actual = observations[key]
            validate_frame(graph, key, actual, fields)
            require(
                actual["viewport"] == target["viewport"]
                and actual["route"] == target["route"],
                f"Wrong viewport or route for {key}",
            )
            scores[key] = compare_frame(target, actual, fields, tolerance)
        result.update(frames=scores, ok=all(row["ok"] for row in scores.values()))
    return result
