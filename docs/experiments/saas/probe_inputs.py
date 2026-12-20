"""Synthetic password requests shared by the two reconstruction studies."""


def examples():
    original = "a" * 8
    replacement = "b" * 8
    valid = dict(
        currentPassword=original, newPassword=replacement, confirmPassword=replacement
    )
    for key in valid:
        yield key + "-missing", {k: v for k, v in valid.items() if k != key}
        for n in (0, 7, 101):
            yield f"{key}-{n}", valid | {key: "a" * n}
    for length in (8, 9, 99, 100):
        yield (
            f"all-{length}",
            dict(
                currentPassword="a" * length,
                newPassword="b" * length,
                confirmPassword="b" * length,
            ),
        )
    for name, new in (
        ("astral-min", "🌿" * 4),
        ("astral-under", "🌿" * 3 + "a"),
        ("astral-max", "🌿" * 50),
        ("astral-over", "🌿" * 50 + "a"),
        ("whitespace", "  space "),
        ("accent", "é" * 8),
    ):
        yield name, valid | dict(newPassword=new, confirmPassword=new)
    yield (
        "normalization",
        valid | dict(newPassword="é" * 8, confirmPassword="e\u0301" * 8),
    )
    yield "reuse", dict.fromkeys(valid, original)
    yield "mismatch", valid | dict(confirmPassword="different")
    yield "reuse-and-mismatch", valid | dict(newPassword=original)
    yield "unexpected-viewer", valid | dict(user_id="99")
    yield "unexpected-other", valid | dict(extra="ignored")


def grid():
    return [
        dict(name=name, mode=mode, fields=fields)
        for name, fields in examples()
        for mode in ("member", "no-team", "wrong-password", "anonymous")
    ]
