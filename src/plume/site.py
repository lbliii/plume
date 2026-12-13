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

    delivery: dict = field(default_factory=dict)
    route_heads: dict[str, str] = field(default_factory=dict)
    search: tuple[str, str] | None = None

    def document_parts(self, url: str, body: str) -> tuple[str, str]:
        head = self.route_heads.get(url, self.head)
        if self.search:
            template, loader = self.search
            if body.count(template) == 1:
                body = body.replace(template, '<template id="search-index"></template>')
                head = loader + "\n" + head
        return head, body

    @classmethod
    def load(cls, root: Path):
        if not (root / SITE).exists():
            return cls()
        config = json.loads(read(root, SITE))
        if (
            not isinstance(config, dict)
            or config.get("version") != 1
            or set(config) - {"delivery"} != {"version", "files", "styles", "scripts", "routes"}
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
        policy = config.get("delivery", {})
        if not isinstance(policy, dict) or set(policy) - {
            "reviewed_svg",
            "public_search",
            "owners",
            "prefetch",
        }:
            raise ValueError("Invalid delivery policy")
        for key in ("reviewed_svg", "prefetch"):
            values = policy.get(key, [])
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ValueError("Expected a list of delivery identifiers")
        if not all(re.fullmatch("[0-9a-f]{64}", v) for v in policy.get("reviewed_svg", [])):
            raise ValueError("Use reviewed SVG SHA-256 digests")
        if type(policy.get("public_search", False)) is not bool:
            raise ValueError("public_search requires a boolean")
        owners = policy.get("owners", {})
        if type(owners) is not dict:
            raise ValueError("Invalid component owners")
        for name, files in owners.items():
            if (
                name not in config["styles"] + config["scripts"]
                or not isinstance(files, list)
                or not files
                or not all(isinstance(f, str) for f in files)
            ):
                raise ValueError("Expected a declared stylesheet or script and its component files")
        return cls(
            assets,
            "\n".join(tags),
            True,
            config["routes"],
            tuple(config["styles"]),
            tuple(config["scripts"]),
            policy,
        )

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
