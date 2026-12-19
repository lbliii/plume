"""Trusted Furatena reference probes. Run only via graph_downstream --verify-furatena."""

import json
import re
import runpy
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path.cwd()
SOURCE = ROOT / "app/site_templates"


def local(path):
    return Path(path).relative_to(ROOT).as_posix()


def loader(bindings):
    from furatena.catalog.config import load_docs_config
    from furatena.catalog.template_env import _register_stub_filters_and_globals
    from furatena.catalog.theme import DocsTheme
    from furatena.catalog.theme_customization import _template_candidates
    from furatena.catalog.views import ViewRegistry
    from kida import ChoiceLoader, Environment, FileSystemLoader

    docs = load_docs_config(ROOT / "app/docs.yaml")
    with TemporaryDirectory() as tmp:
        theme = DocsTheme.from_docs_config(docs, state_root=Path(tmp))
        roots = [
            docs.templates_dir,
            *theme.template_roots,
            docs.framework_templates_dir,
        ]
        env = Environment(
            loader=ChoiceLoader([FileSystemLoader(str(r)) for r in roots])
        )
        _register_stub_filters_and_globals(env)
        registry = ViewRegistry(docs, presentation_views=dict(theme.view_templates))
        names = {
            p.relative_to(root).as_posix()
            for root in roots
            for p in root.rglob("*.html")
        }
        choices = {}
        for name in names:
            _, winner = env.loader.get_source(name)
            choices[name] = [
                local(c.path)
                for c in _template_candidates(docs, theme, name)
                if c.exists
            ]
            if local(winner) != choices[name][0]:
                raise ValueError(f"Kida disagrees with the theme resolver on {name}")
        slots = []
        pages = SOURCE / "pages"
        for path in pages.rglob("*.plume"):
            name = path.relative_to(pages).with_suffix("").as_posix()
            for slot in re.findall(r"{% block host_(\w+) %}", path.read_text()):
                if slot == "preamble":
                    continue
                target = bindings["slots"].get(slot)
                dest = (
                    choices[target][0]
                    if target
                    else local(SOURCE / "host" / (slot + ".html"))
                )
                slots.append([name, dest])
        imports = []
        for consumer, table in bindings["imports"].items():
            for name, symbols in table.items():
                definitions = env.get_template(name).list_defs()
                for symbol in map(str.strip, symbols.split(",")):
                    if symbol not in definitions:
                        raise ValueError(f"Missing definition in {name}")
                    imports.append([consumer, choices[name][0], symbol])
        return {
            "roots": list(map(local, roots)),
            "choices": choices,
            "views": registry._views,
            "overrides": docs.overrides,
            "parents": {k: choices[v][0] for k, v in bindings["parents"].items()},
            "imports": sorted(imports),
            "slots": sorted(slots),
        }


def compiler(bindings):
    # Use the project's actual linker, without running its publishing step or
    # bundling unrelated CSS, browser runtimes and license files.
    builder = runpy.run_path(str(SOURCE / "build.py"))
    pages = SOURCE / "pages"
    outputs = {}
    for path in sorted(pages.rglob("*.plume")):
        name = path.relative_to(pages).with_suffix("").as_posix()
        html = builder["hosted_layout"](path, name, bindings)
        if name in builder["SPECIAL"]:
            targets = [builder["SPECIAL"][name]]
        elif name.startswith("catalog/"):
            targets = [
                ROOT
                / "src/furatena/catalog/_templates"
                / (name.split("/", 1)[1] + ".html")
            ]
        elif name.startswith("project/"):
            targets = [ROOT / "app/templates" / (name.split("/", 1)[1] + ".html")]
        else:
            targets = [r / (name + ".html") for r in builder["THEMES"]]
        for dest in targets:
            if dest.read_bytes() != html.encode():
                raise ValueError(f"Stale generated template {local(dest)}")
            outputs[local(dest)] = local(path)
    for name, target in bindings["aliases"].items():
        for root in builder["THEMES"]:
            dest = root / (name + ".html")
            if dest.read_bytes() != f'{{% extends "{target}" %}}\n'.encode():
                raise ValueError(f"Stale generated alias {local(dest)}")
            outputs[local(dest)] = local(SOURCE / "host.toml")
    return {"outputs": outputs}


if __name__ == "__main__":
    bindings = tomllib.loads((SOURCE / "host.toml").read_text())
    print(json.dumps({"loader": loader, "compiler": compiler}[sys.argv[1]](bindings)))
