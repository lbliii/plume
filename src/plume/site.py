"""Optional document navigation and explicitly included public text assets."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SITE = ".plume-site.json"
PUBLIC = "/_site/"
MIME = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".svg": "image/svg+xml",
    ".html": "text/html",
    ".json": "application/json",
}


def read(root: Path, name: str) -> bytes:
    if not name or "\\" in name or any(part in ("", ".", "..") for part in name.split("/")):
        raise ValueError(f"Expected a relative path inside the project: {name}")
    path = root
    for part in name.split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Symlink not allowed: {name}")
    raw = path.read_bytes()
    raw.decode()
    return raw


def asset_name(name: str):
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name)
        or Path(name).suffix not in MIME
    ):
        raise ValueError(f"Expected a public asset filename, got {name!r}")
    return name


@dataclass
class Site:
    assets: dict[str, bytes] = field(default_factory=dict)
    head: str = ""
    document: bool = False
    routes: dict[str, str] = field(default_factory=dict)
    styles: tuple[str, ...] = ()
    scripts: tuple[str, ...] = ()

    @classmethod
    def load(cls, root: Path):
        if not (root / SITE).exists():
            return cls()
        config = json.loads(read(root, SITE))
        if (
            not isinstance(config, dict)
            or config.get("version") != 1
            or set(config) != {"version", "files", "styles", "scripts", "routes"}
            or not isinstance(config.get("routes"), dict)
            or not all(isinstance(v, str) for v in config["routes"].values())
            or any(not isinstance(config[k], list) for k in ("files", "styles", "scripts"))
        ):
            raise ValueError("Invalid site manifest")
        assets = {}
        for name in config["files"]:
            path = PUBLIC + asset_name(name)
            if path in assets:
                raise ValueError(f"Duplicate asset {path}")
            assets[path] = read(root, ".public/" + name)
        tags = []
        for name in config["styles"]:
            if PUBLIC + asset_name(name) not in assets or not name.endswith(".css"):
                raise ValueError(f"Unknown stylesheet {name}")
            tags.append(f'<link rel="stylesheet" href="{PUBLIC}{name}">')
        for name in config["scripts"]:
            if PUBLIC + asset_name(name) not in assets or not name.endswith(".js"):
                raise ValueError(f"Unknown script {name}")
            tags.append(f'<script defer src="{PUBLIC}{name}"></script>')
        return cls(assets, "\n".join(tags), True, config["routes"], tuple(config["styles"]), tuple(config["scripts"]))

    def build(self, out: Path):
        if self.assets:
            directory = out / PUBLIC.strip("/")
            if directory.is_symlink():
                raise ValueError("Refusing public output symlink")
            directory.mkdir(parents=True, exist_ok=True)
            for path, raw in self.assets.items():
                dest = directory / Path(path).name
                if dest.is_symlink():
                    raise ValueError("Refusing public file symlink")
                dest.write_bytes(raw)
