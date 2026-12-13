"""Plan delivery from a public Site snapshot. Never rewrite editable files."""

import base64
import binascii
import gzip
import re
import struct
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import tinycss2

from plume import enhance, validate
from plume.modules import apply_modules, reviewed_svg
from plume.roundtrip import separate_output, snapshot
from plume.routes import RouteTree
from plume.site import PUBLIC, Site

LIMIT = 8 * 1024 * 1024


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def encoded(url: str, raw: bytes) -> int:
    return len(raw) if url.endswith(".woff2") else len(gzip.compress(raw, compresslevel=6, mtime=0))


@dataclass(frozen=True)
class Reference:
    value: str
    line: int
    column: int
    span: tuple[int, int] | None


def _url(token):
    if token.type == "url":
        return token.value
    if token.type == "function" and token.lower_name == "url":
        args = [a for a in token.arguments if a.type != "whitespace"]
        if len(args) == 1 and args[0].type == "string":
            return args[0].value
    return None


def _refs(text: str) -> list[Reference]:
    """Use the parser for identity and location. Only patch a verified literal span."""
    if len(text) > LIMIT:
        raise ValueError("stylesheet-too-large")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    lines = [0, *(m.end() for m in re.finditer("\n", text))]
    rules = tinycss2.parse_stylesheet(text, skip_comments=True, skip_whitespace=True)
    eligible = set()
    stack = list(rules)
    for rule in rules:
        if rule.type == "at-rule" and rule.lower_at_keyword == "font-face" and rule.content is not None:
            for dec in tinycss2.parse_declaration_list(
                rule.content, skip_comments=True, skip_whitespace=True
            ):
                if dec.type == "error":
                    raise ValueError("invalid-font-face")
                if dec.type == "declaration" and dec.lower_name == "src":
                    eligible.update((t.source_line, t.source_column) for t in dec.value if _url(t))
    refs = []
    while stack:
        token = stack.pop()
        if token.type == "error":
            raise ValueError("invalid-css")
        value = _url(token)
        if value is not None:
            line, col = token.source_line, token.source_column
            span = None
            if ((line, col) in eligible and value.startswith("data:font/woff2;base64,")) or value.startswith(
                "data:image/svg+xml;base64,"
            ):
                offset = lines[line - 1] + col - 1
                match = re.compile(
                    r"""url\(\s*(["']?)(data:(?:font/woff2|image/svg\+xml);base64,[A-Za-z0-9+/=]+)\1\s*\)""",
                    re.IGNORECASE,
                ).match(text, offset)
                if match and match[2] == value:
                    span = match.span(2)
            refs.append(Reference(value, line, col, span))
        else:
            for attr in ("prelude", "content", "arguments"):
                stack.extend(getattr(token, attr, None) or ())
    return sorted(refs, key=lambda ref: (ref.line, ref.column))


def _font(raw: bytes) -> bool:
    # Envelope checks only. No decompression or re-encoding of the actual font.
    if len(raw) < 48:
        return False
    magic, flavor, size, tables, reserved, sfnt, compressed = struct.unpack_from(">4s4sIHHII", raw)
    return (
        magic == b"wOF2"
        and flavor in (b"OTTO", b"\x00\x01\x00\x00")
        and size == len(raw)
        and 0 < tables <= 4095
        and not reserved
        and 12 + 16 * tables <= sfnt <= 64 * 1024 * 1024
        and 0 < compressed <= size - 48
    )


@dataclass
class Plan:
    site: Site
    decisions: list[dict]
    styles: dict[str, str]
    references: dict[str, list[str]]


def plan(site: Site) -> Plan:
    """Charge the complete recompressed sheet and all new bodies before accepting a change."""
    urls = sorted(PUBLIC + n for n in set(site.styles))
    refs = {}
    groups = defaultdict(list)
    records = []
    for url in urls:
        try:
            refs[url] = _refs(site.assets[url].decode())
        except ValueError, RecursionError:
            records.append({"action": "keep", "reason": "opaque-css", "owner": url})
            continue
        for ref in refs[url]:
            if not ref.value.startswith("data:"):
                continue
            prefix, sep, payload = ref.value.partition(";base64,")
            if not sep or prefix not in ("data:font/woff2", "data:image/svg+xml"):
                continue
            try:
                raw = base64.b64decode(payload, validate=True)
            except ValueError, binascii.Error:
                records.append({"action": "keep", "reason": "invalid-base64", "owner": url, "line": ref.line})
                continue
            groups[url, prefix[5:], digest(raw)].append(ref)

    assets = site.assets.copy()
    styles = {}
    head = site.head
    for url in urls:
        changes = []
        additions = {}
        candidates = []
        for (owner, mime, key), occurrences in sorted(groups.items()):
            if owner != url or len(occurrences) < 2:
                continue
            raw = base64.b64decode(occurrences[0].value.partition(";base64,")[2], validate=True)
            entry = {
                "owner": url,
                "mime": mime,
                "digest": key,
                "uses": len(occurrences),
                "positions": [[r.line, r.column] for r in occurrences],
                "duplicate_bytes": sum(len(r.value) for r in occurrences[1:]),
                "action": "keep",
            }
            records.append(entry)
            svg = mime == "image/svg+xml"
            target = PUBLIC + key + (".svg" if svg else ".woff2")
            if svg and key not in site.delivery.get("reviewed_svg", []):
                entry["reason"] = "svg-delivery-review"
            elif svg and not reviewed_svg(raw):
                entry["reason"] = "unsupported-svg"
            elif target in site.assets and site.assets[target] != raw:
                entry["reason"] = "public-name-conflict"
            elif b"sourceMappingURL" in assets[url] or Path(url).name.encode() in assets[url]:
                entry["reason"] = "stylesheet-reference"
            elif not svg and not _font(raw):
                entry["reason"] = "invalid-woff2"
            elif any(r.span is None for r in occurrences) or b"\r" in assets[url] or b"\f" in assets[url]:
                entry["reason"] = "unsupported-svg-context" if svg else "unsupported-font-context"
            elif any(Path(url).name.encode() in b for u, b in site.assets.items() if u != url):
                entry["reason"] = "other-public-reference"
            else:
                entry["reason"] = "no-encoded-gain"
                candidates.append((entry, target))
                additions[target] = raw
                for ref in occurrences:
                    a, b = ref.span
                    changes.append((a, b, target.removeprefix(PUBLIC)))
        if not changes:
            continue
        original = assets[url]
        text = original.decode()
        parts = []
        pos = 0
        for a, b, value in sorted(changes):
            parts.extend([text[pos:a], value])
            pos = b
        updated = ("".join(parts) + text[pos:]).encode()
        target_css = PUBLIC + digest(updated) + ".css"
        cost = encoded(target_css, updated) + sum(
            encoded(u, data) for u, data in additions.items() if u not in assets
        )
        if cost >= encoded(url, original):
            continue
        if target_css in site.assets:
            for entry, _ in candidates:
                entry["reason"] = "public-name-conflict"
            continue
        for entry, target in candidates:
            entry.update(
                action="share",
                reason="reviewed-svg" if target.endswith(".svg") else "identical-woff2",
                output=target,
            )
        assets.update(additions)
        assets[target_css] = updated
        del assets[url]
        head = head.replace(f'href="{url}"', f'href="{target_css}"')
        styles[url] = target_css
    # Do not expose arbitrary CSS URLs, fragments, queries or data in a report.
    links = {
        u: sorted(
            {PUBLIC + r.value for r in items if PUBLIC + r.value in site.assets}
            | {r.value for r in items if r.value in site.assets}
        )
        for u, items in refs.items()
    }
    return Plan(
        replace(
            site,
            assets=assets,
            head=head,
            styles=tuple(styles.get(PUBLIC + s, PUBLIC + s)[len(PUBLIC) :] for s in site.styles),
        ),
        records,
        styles,
        links,
    )


def optimized(tree: RouteTree) -> RouteTree:
    if not tree.site.document:
        raise ValueError("Optimization requires a migrated document app at the site root")
    issues = tree.check()
    if any(i.severity == "error" for i in issues):
        raise ValueError("Resolve plume check errors before optimizing")
    return replace(tree, site=plan_tree(tree).site)


def plan_tree(tree: RouteTree) -> Plan:
    result = plan(tree.site)
    if not result.styles and not tree.site.delivery:
        return result

    def retain(reason: str) -> Plan:
        for decision in result.decisions:
            if decision["action"] != "keep":
                decision.update(action="keep", reason=reason)
                decision.pop("output", None)
        return Plan(tree.site, result.decisions, {}, result.references)

    urls, issues = tree.urls()
    if issues:
        raise ValueError("Cannot safely enumerate this app")
    # Charge longer hash URLs in every document. A per-sheet win can still
    # become a regression on apps with many small pages.
    bodies = {url: tree.render(url, document=False) for url in urls}
    if tree.site.delivery:
        if not tree.site.document or tree.has_posts or tree.has_live or any(r.params for r in tree.routes):
            raise ValueError("Delivery modules require a public document app with fixed routes")
        apply_modules(tree, result, bodies)
    candidate = replace(tree, site=result.site)
    delta = sum(encoded(k, v) for k, v in result.site.assets.items() if k not in tree.site.assets)
    delta -= sum(encoded(k, v) for k, v in tree.site.assets.items() if k not in result.site.assets)
    head = enhance.script_tag() + "\n" if tree.has_posts else ""
    for url, body in bodies.items():
        if any(Path(path).name in body for path in tree.site.assets.keys() - result.site.assets.keys()):
            return retain("markup-reference")
        if re.search(r"<base\b|content-security-policy", body, re.IGNORECASE):
            return retain("document-policy")
        delta += encoded(url, candidate.render(url, head=head).encode())
        delta -= encoded(url, tree.render(url, head=head).encode())
    # Prefetch is a separately requested latency tradeoff. Do not use it to
    # justify a losing payload rewrite.
    if delta >= 0 and not result.styles and not result.site.search and tree.site.delivery.get("prefetch"):
        return result
    return result if delta < 0 else retain("no-build-gain")


@validate.json_snapshot()
def build_optimized(tree: RouteTree, out: Path) -> list[str]:
    separate_output(tree.root, out)
    if out.exists() or out.is_symlink():
        raise ValueError("Optimization requires a fresh output directory")
    before = snapshot(tree.root)
    prepared = optimized(tree)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "site"
        urls = prepared.build(stage)
        if snapshot(tree.root) != before:
            raise ValueError("Sources changed during optimization. Retry with a stable snapshot.")
        stage.rename(out)
    return urls
