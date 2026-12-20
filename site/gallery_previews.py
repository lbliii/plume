"""Add share cards to Plume's public gallery screens at Pages staging time."""

import hashlib
import json
import re
import sys
from html import escape, unescape
from pathlib import Path
from xml.etree import ElementTree as ET

from furatena.catalog.config import load_docs_config
from furatena.catalog.seo_cards import SocialCard, render_images
from furatena.catalog.seo_theme import social_theme
from furatena.catalog.theme import DocsTheme

BASE = "https://lbliii.github.io/plume/"
SCREENS = {
    "index.html": None,
    "gallery.html": "Explore working Plume examples, inspect their source and follow each change across routes.",
    "motion.html": "Play with Plume Motion. Shape a bloom, reverse a panel, reorder a list and move artwork between pages.",
    "how.html": "Follow a Plume edit from a single file back to the templates and styles that own it.",
    "docs.html": "Make two edits to a sample site and review which pages change before you publish.",
}


def publish(root: Path) -> None:
    config = load_docs_config(Path(__file__).with_name("docs.yaml"))
    theme = social_theme(config, DocsTheme.from_docs_config(config))
    sitemap_path = root / "sitemaps/plume.xml"
    sitemap = ET.parse(sitemap_path)
    ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", ns)
    for name, summary in SCREENS.items():
        path = root / name
        head, end, body = path.read_text().partition("</head>")
        title = re.search(r"<title>([^<]+)</title>", head)
        description = re.search(r'<meta name="description" content="([^"]*)">', head)
        if not title or not description or not end:
            raise ValueError(f"Missing gallery title or description in {path}")
        label = unescape(title[1]).removesuffix(" · Plume")
        text = summary or unescape(description[1])
        url = BASE if name == "index.html" else BASE + name
        if url != BASE:
            entry = ET.SubElement(sitemap.getroot(), f"{{{ns}}}url")
            ET.SubElement(entry, f"{{{ns}}}loc").text = url
        card = SocialCard(path.stem, config.site.name, label, theme)
        images = render_images(card)
        stem = (
            f"og/gallery-{path.stem}-{hashlib.sha256(images['png']).hexdigest()[:16]}"
        )
        for ext, data in images.items():
            (root / f"{stem}.{ext}").write_bytes(data)
        fields = {
            "og:url": url,
            "og:type": "website",
            "og:site_name": card.brand,
            "og:image": BASE + stem + ".png",
            "og:image:type": "image/png",
            "og:image:width": "1200",
            "og:image:height": "630",
            "twitter:card": "summary_large_image",
            "twitter:image": BASE + stem + ".jpg",
        }
        for key in ("og", "twitter"):
            fields[key + ":title"] = unescape(title[1])
            fields[key + ":description"] = text
            fields[key + ":image:alt"] = card.alt
        tags = [f'<link rel="canonical" href="{url}">']
        schema = json.dumps({
            "@context": "https://schema.org",
            "@type": "WebSite" if url == BASE else "WebPage",
            "name": unescape(title[1]),
            "description": text,
            "url": url,
        }).replace("<", "\\u003c")
        tags.append(f'<script type="application/ld+json">{schema}</script>')
        for key, value in fields.items():
            attr = "name" if key.startswith("twitter:") else "property"
            tags.append(f'<meta {attr}="{key}" content="{escape(value)}">')
        head = head[: description.start(1)] + escape(text) + head[description.end(1) :]
        path.write_text(head + "\n".join(tags) + "\n" + end + body)
    sitemap.write(sitemap_path, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    publish(Path(sys.argv[1]))
