"""Opt-in comparison with Sunwell's installed Chirp and Kida. No requests or startup."""

import ast
import inspect
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory


def reference():
    import sunwell.app as main
    import sunwell.demo_fixture.app as demo
    from kida import Environment, FileSystemLoader

    root = Path.cwd()
    hosts = []
    routes = []
    filters = []
    includes = set()
    include_sites = []
    folders = {}
    blocks = {}
    templates = []
    for module in (main, demo):
        host = Path(module.__file__).relative_to(root).as_posix()
        app = module.app
        folder = Path(app.config.template_dir)
        folders[module is demo] = folder.relative_to(root)
        hosts.append((host, folder.relative_to(root).as_posix()))
        for entry in app._pending_routes:
            fn = inspect.unwrap(entry.handler)
            file = Path(fn.__code__.co_filename).relative_to(root).as_posix()
            for method in entry.methods or ("GET",):
                routes.append((host, method + " " + entry.path, file, fn.__qualname__))
        env = Environment(loader=FileSystemLoader(str(folder)), bytecode_cache=False)
        env.filters.update(app._template_filters)
        filters.extend((host, name) for name in app._template_filters)
        for path in sorted(folder.rglob("*.html")):
            name = path.relative_to(folder).as_posix()
            template = env.get_template(name)
            source = path.relative_to(root).as_posix()
            templates.append(source)
            blocks[source] = set(template.list_blocks())
            # The installed dependencies() walks body lists and misses alternate
            # branches. Also enumerate every authored literal include independently.
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                for dep in re.findall(
                    r"""{%[-+]?\s*include\s+['"]([^'"]+)['"]""", line
                ):
                    include_sites.append(
                        (source, (folder / dep).relative_to(root).as_posix(), number)
                    )
            for dep in template.dependencies().get("includes", ()):
                includes.add((source, (folder / dep).relative_to(root).as_posix()))
    # Check every constructor in the package independently of reachability.
    sites = []
    renders = []
    fragments = []
    for path in (root / "sunwell").rglob("*.py"):
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id in ("Template", "Fragment")
            ):
                file = path.relative_to(root).as_posix()
                sites.append((file, call.lineno))
                arg = call.args[0]
                choices = (
                    (arg.body, arg.orelse) if isinstance(arg, ast.IfExp) else (arg,)
                )
                for choice in choices:
                    target = (
                        folders[file.startswith("sunwell/demo_fixture/")]
                        / ast.literal_eval(choice)
                    ).as_posix()
                    if target not in blocks:
                        raise ValueError(f"Unknown template {target}")
                    renders.append((file, call.lineno, target))
                    if call.func.id == "Fragment":
                        block = ast.literal_eval(call.args[1])
                        if block not in blocks[target]:
                            raise ValueError(f"Unknown fragment {target}#{block}")
                        fragments.append((file, call.lineno, target, block))
    return dict(
        hosts=hosts,
        routes=routes,
        filters=filters,
        templates=templates,
        compiled_includes=sorted(includes),
        include_sites=include_sites,
        renders=renders,
        fragments=fragments,
        response_sites=sites,
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        os.environ.update(
            HOME=tmp, SUNWELL_DATA_DIR=tmp, SUNWELL_DEMO_STATE=tmp + "/state.sqlite3"
        )
        print(json.dumps(reference()))
