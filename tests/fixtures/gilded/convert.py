"""Adapter for the Gilded artwork and browser behavior. The route compiler is generic."""

import argparse
import base64
import hashlib
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from plume.migrate import migrate
from plume.site import read

HERE = Path(__file__).parent


def css(root):
    assets = root / "assets"

    def uri(source, mime="image/svg+xml"):
        return f"data:{mime};base64," + base64.b64encode(source).decode()

    text = "\n".join(
        read(root, name).decode()
        for name in ("assets/valley.css", "site.css", "kit/motion/valley.css", "atmosphere.css", "gilded.css")
    )
    for name in ("day", "night"):
        text = re.sub(r"--valley-" + name + r': url\("[^"]+"\)', f'--valley-{name}: url("{name}.svg")', text)
    for name in set(re.findall(r"assets/([a-z0-9-]+\.(?:svg|woff2))", text)):
        text = text.replace(
            "assets/" + name,
            uri((assets / name).read_bytes(), "font/woff2" if name.endswith(".woff2") else "image/svg+xml"),
        )
    mark = (assets / "mark.svg").read_text().replace("#f8d57a", "#ad741b").replace("#60e9ba", "#057557")
    return text + ':root{--day-mark:url("' + uri(mark.encode()) + '")}\n.plume-slot{display:contents}\n'


def split_reader(work, policy):
    # These source spans belong only to this reviewed adapter revision. Refuse
    # any other input instead of slicing at stale offsets or approving new art.
    for name, expected, lines in (
        (
            "navigation.js",
            "8ace2b3a32e9933522c1ef6bb02a71be58f3c2c1e2694dc3d766fe9eea9530c8",
            set(range(197, 213)) | set(range(388, 405)),
        ),
        (
            "theme.css",
            "5ee7e236ac862e8440592654a5c34208454d0f5ce5ece5e47fab8245695e0d38",
            set(range(247, 260)) | set(range(263, 266)) | {267, 268, 270, 271, 272, 273, 274},
        ),
    ):
        source = work / name
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"Review Gilded module boundaries before splitting {name}")
        parts = raw.splitlines(keepends=True)
        (work / ("reader" + source.suffix)).write_bytes(
            b"".join(b for i, b in enumerate(parts, 1) if i in lines)
        )
        source.write_bytes(b"".join(b for i, b in enumerate(parts, 1) if i not in lines))
    policy["files"] += ["reader.css", "reader.js"]
    policy["styles"].insert(0, "reader.css")
    policy["scripts"].append("reader.js")


def convert(root: Path, out: Path, *, delivery=False):
    policy = json.loads((HERE / "policy.json").read_text())
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("website.plume", "guides.json", "pages.json"):
            (work / name).write_bytes(read(root, name))
        for name in ("day", "dusk", "night"):
            (work / (name + ".svg")).write_bytes(read(root, f"kit/scenes/panorama/valley-{name}.svg"))
        brand = read(root, "Valley.html").replace(b'href="Furatena.html"', b'href="/"')
        (work / "Valley.html").write_bytes(brand)
        (work / "motion.js").write_bytes(read(root, "kit/motion/valley.js"))
        (work / "theme.css").write_text(css(root))
        (work / "navigation.js").write_bytes(read(HERE, "navigation.js"))
        source = work / "website.plume"
        # The original client indexed hidden pages. Bind the new index to the same typed data.
        markup = source.read_text()
        if markup.count("@interactions") != 1:
            raise ValueError("Expected one interactions section")
        source.write_text(
            markup.replace("@interactions", (HERE / "search.kida").read_text() + "\n@interactions")
        )
        if delivery:
            split_reader(work, policy)
        report = migrate(source, out, policy)
        if delivery:
            manifest = out / ".plume-site.json"
            config = json.loads(manifest.read_text())
            config["delivery"] = json.loads((HERE / "delivery.json").read_text())
            manifest.write_text(json.dumps(config, indent=2) + "\n")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="trusted Gilded source folder with its original assets")
    parser.add_argument("out", type=Path, help="fresh Plume route tree")
    parser.add_argument(
        "--delivery", action="store_true", help="prepare reviewed component modules and public asset policy"
    )
    args = parser.parse_args()
    print(json.dumps(convert(args.source, args.out, delivery=args.delivery), indent=2))
