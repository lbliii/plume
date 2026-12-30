"""Disposable, cross-theme browser checks using a project's existing page matrix."""

import tomllib
from importlib.resources import files

from plume.css import validate_value
from plume.theme import _encode, scene, write_report

_ROLES = {"font", "spacing", "corners", "accent"}
_PROFILES = ("current", "compact", "roomy")


def _roles(config):
    roles = tomllib.loads(config.read_text("utf-8"))["tool"]["plume"].get("stress")
    if not isinstance(roles, dict) or set(roles) != _ROLES:
        raise ValueError("Set font, spacing, corners and accent in [tool.plume.stress]")
    seen = set()
    for role, names in roles.items():
        if not isinstance(names, list) or not names:
            raise ValueError(f"Expected a nonempty list of tokens for {role}")
        for name in names:
            if not isinstance(name, str) or name in seen:
                raise ValueError(f"Invalid or repeated stress token in {role}")
            validate_value(name, "initial")
            seen.add(name)
    return roles


def _screen(browser, origin, spec, size, scheme, profile, roles, script):
    with scene(browser, origin, spec, size, scheme) as (page, frames, _, shot):
        frame = frames[-1]
        effects = frame.evaluate(
            script,
            dict(phase="apply", profile=profile, roles=roles, scope=spec.get("scope")),
        )
        image, outer = shot()
        result = frame.evaluate(script, {"phase": "measure"})
        overflow = max(outer, result["overflow"])
        issues = result["issues"]
        if overflow > 1:
            issues.append(
                dict(
                    kind="overflow",
                    element="document",
                    detail=f"{overflow}px horizontal overflow",
                )
            )
        # Establish keyboard modality before probing focus-visible styles.
        page.keyboard.press("Tab")
        focus = frame.evaluate(script, {"phase": "focus"})
        issues.extend(focus["issues"])
        return dict(
            result,
            **effects,
            controls=focus["checked"],
            overflow=overflow,
            failed=bool(issues),
        ), image


def audit(browser, origin, config, matrix, cells, css, output):
    from playwright.sync_api import Error as PlaywrightError

    roles = _roles(config)
    script = files("plume").joinpath("static/stress.js").read_text("utf-8")
    rows, images = [], []
    missing = {name for names in roles.values() for name in names}
    for name, width, scheme in cells:
        spec = matrix["pages"][name]
        for profile in _PROFILES:
            try:
                result, image = _screen(
                    browser,
                    origin,
                    spec,
                    (width, matrix["height"]),
                    scheme,
                    profile,
                    roles,
                    script,
                )
            except (ValueError, PlaywrightError) as exc:
                raise ValueError(
                    f"{name} at {width}px ({scheme}, {profile}): {exc}"
                ) from exc
            missing.difference_update(result["applied"])
            rows.append(
                dict(
                    name=name,
                    width=width,
                    height=matrix["height"],
                    scheme=scheme,
                    path=spec["path"],
                    profile=profile,
                    **result,
                )
            )
            images.append(_encode(image))
    ineffective = sorted(_ROLES.difference(*(row["changed"] for row in rows)))
    report = dict(
        project=matrix["project"],
        ineffective=ineffective,
        format="plume.stress/1",
        action="stress",
        screens=rows,
        missing=sorted(missing),
        sprawl=css.sprawl() if css else None,
        report=str(output / "index.html"),
        ok=not missing and not ineffective and not any(row["failed"] for row in rows),
    )
    write_report(output, report, images)
    return report
