"""Adapter for the Gilded artwork and browser behavior. The route compiler is generic."""

import argparse
import base64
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


def convert(root: Path, out: Path):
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
        return migrate(source, out, policy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="trusted Gilded source folder with its original assets")
    parser.add_argument("out", type=Path, help="fresh Plume route tree")
    args = parser.parse_args()
    print(json.dumps(convert(args.source, args.out), indent=2))
