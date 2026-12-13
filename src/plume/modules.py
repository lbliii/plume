"""Optional delivery contracts for public fixed-route document sites."""

import json
import re
import xml.etree.ElementTree as ET
from hashlib import sha256
from html.parser import HTMLParser

from plume.site import PUBLIC

_SVG_TAGS = {
    "svg",
    "g",
    "defs",
    "path",
    "circle",
    "stop",
    "linearGradient",
    "radialGradient",
    "clipPath",
    "filter",
    "feTurbulence",
    "use",
}
_SVG_ATTRS = {
    "width",
    "height",
    "x2",
    "y2",
    "id",
    "viewBox",
    "role",
    "aria-label",
    "fill",
    "stroke",
    "stroke-width",
    "clip-rule",
    "clip-path",
    "d",
    "href",
    "transform",
    "r",
    "cx",
    "cy",
    "opacity",
    "filter",
    "offset",
    "stop-color",
    "stop-opacity",
    "baseFrequency",
    "numOctaves",
    "type",
    "stitchTiles",
}


def reviewed_svg(raw: bytes) -> bool:
    """Only a digest-approved, inert subset of SVG may become navigable."""
    if not raw.startswith(b"<svg ") or b"<!" in raw or b"<?" in raw or b"\0" in raw:
        return False
    try:
        root = ET.fromstring(raw.decode())
    except UnicodeError, ET.ParseError:
        return False
    prefix = "{http://www.w3.org/2000/svg}"
    if root.tag != prefix + "svg":
        return False
    ids = set()
    targets = set()
    for node in root.iter():
        if (
            not node.tag.startswith(prefix)
            or node.tag[len(prefix) :] not in _SVG_TAGS
            or node.attrib.keys() - _SVG_ATTRS
        ):
            return False
        if (node.text or "").strip() or (node.tail or "").strip():
            return False
        for key, value in node.attrib.items():
            if key == "id":
                if value in ids or not re.fullmatch(r"[\w-]+", value):
                    return False
                ids.add(value)
            elif key == "href":
                if node.tag != prefix + "use" or not re.fullmatch(r"#[\w-]+", value):
                    return False
                targets.add(value[1:])
            elif key in {"stroke", "fill", "clip-path", "filter", "stop-color"}:
                if m := re.fullmatch(r"url\(#([\w-]+)\)", value):
                    targets.add(m[1])
                elif not re.fullmatch(r"none|#[a-fA-F0-9]{3,8}", value):
                    return False
    return targets <= ids


def component_graph(tree):
    catalog = tree.catalog
    deps = {}
    if catalog:
        for c in catalog.components.values():
            # Treat calls in a multi-definition owner as a union.
            deps[c.file] = sorted(
                {catalog.components[n].file for n in catalog.referenced(catalog.sources[c.module])} - {c.file}
            )
    return deps


def route_components(tree, url, graph):
    seen = set()
    for f in tree.chain(url):
        refs = tree.catalog.referenced(tree.page(f).document.layout.source)
        seen.update(tree.catalog.components[n].file for n in refs)
    pending = list(seen)
    while pending:
        more = set(graph[pending.pop()]) - seen
        pending.extend(more)
        seen.update(more)
    return seen


def _script(site, script):
    raw = script.encode()
    url = PUBLIC + sha256(raw).hexdigest() + ".js"
    if url in site.assets and site.assets[url] != raw:
        raise ValueError("Generated script conflicts with a public file")
    site.assets[url] = raw
    return url, f'<script defer src="{url}"></script>'


class _Index(HTMLParser):
    """Locate actual template elements, excluding comments and JS literals."""

    def __init__(self, body):
        super().__init__(convert_charrefs=False)
        self.source = body
        self.offsets = [0]
        for line in body.split("\n"):
            self.offsets.append(self.offsets[-1] + len(line) + 1)
        self.start = None
        self.template = None
        self.feed(body)
        self.close()

    def _offset(self):
        row, col = self.getpos()
        return self.offsets[row - 1] + col

    def handle_starttag(self, tag, attrs):
        if dict(attrs).get("id") == "search-index":
            if self.start is not None or self.get_starttag_text() != '<template id="search-index">':
                raise ValueError("Expected one public search template")
            self.start = self._offset()

    def handle_endtag(self, tag):
        if tag == "template" and self.start is not None and self.template is None:
            self.template = self.source[self.start : self._offset() + len("</template>")]


def _search(bodies, result):
    # One explicit public projection. No arbitrary HTML, handler source or data files.
    templates = set()
    for body in bodies.values():
        template = _Index(body).template
        if not template or body.count(template) != 1:
            raise ValueError("Expected exactly one public search template per route")
        templates.add(template)
    urls = list(bodies)
    if len(templates) != 1:
        raise ValueError("Public search requires the same index on every route")
    template = templates.pop()
    if "<!" in template or "<?" in template:
        raise ValueError("Unexpected search markup")
    try:
        root = ET.fromstring(template)
    except ET.ParseError:
        raise ValueError("Expected XML-compatible search spans") from None
    fields = ("data-slug", "data-group", "data-label", "data-detail")
    rows = []
    if (root.text or "").strip() or not len(root):
        raise ValueError("Expected public search rows")
    for span in root:
        if span.tag != "span" or len(span) or (span.tail or "").strip() or set(span.attrib) != set(fields):
            raise ValueError("Only public search spans are supported")
        rows.append([*(span.attrib[k] for k in fields), span.text or ""])
    # A deferred asset before app scripts restores the original synchronous
    # consumer contract. Treat all text as data, never as markup or script.
    data = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    script = (
        """(()=>{
const t=document.getElementById("search-index");
if(!t || t.content.childNodes.length)return;
for(const [slug,group,label,detail,text] of """
        + data
        + """){
 const s=document.createElement("span");
 Object.assign(s.dataset,{slug,group,label,detail});
 s.textContent=text;
 t.content.append(s);
}
})();"""
    )
    url, loader = _script(result.site, script)
    result.site.search = (template, loader)
    result.decisions.append(
        {
            "action": "share",
            "reason": "public-search",
            "owner": "#search-index",
            "output": url,
            "uses": len(urls),
            "digest": sha256(template.encode()).hexdigest(),
            "routes": sorted(urls),
            "duplicate_bytes": len(template.encode()) * (len(urls) - 1),
        }
    )


def _intent(tree, urls, result):
    allowed = sorted(set(tree.site.delivery["prefetch"]))
    if any(
        p not in urls or not re.fullmatch(r"/(?:[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*)?", p) for p in allowed
    ):
        raise ValueError("Prefetch targets must be explicit local public routes")
    script = (
        """(()=>{
const allowed=new Set("""
        + json.dumps(allowed)
        + """);
let timer,done=false;
const stop=()=>clearTimeout(timer);
function intent(event){
 const a=event.target.closest("a[href]");
 if(!a || !event.isTrusted || done)return;
 stop();
 timer=setTimeout(()=>{
  const net=navigator.connection;
  if(done || document.hidden || net?.saveData || /2g|3g/.test(net?.effectiveType||""))return;
  if(!a.isConnected || a.target || a.hasAttribute("download") || a.relList.contains("nofollow"))return;
  const u=new URL(a.href,location.href);
  if(u.origin!==location.origin || u.username || u.password || u.search || u.hash ||
     u.pathname===location.pathname || !allowed.has(u.pathname))return;
  const hint=document.createElement("link");
  hint.rel="prefetch";hint.as="document";hint.href=u.href;
  hint.referrerPolicy="no-referrer";done=true;
  document.head.append(hint);
 },180);
}
document.addEventListener("pointerover",intent);
document.addEventListener("focusin",intent);
for(const name of ["pointerout","focusout","pointerdown"])document.addEventListener(name,stop);
})();"""
    )
    url, tag = _script(result.site, script)
    result.site.head += "\n" + tag
    result.decisions.append(
        {"action": "hint", "reason": "public-intent", "owner": "prefetch", "routes": allowed, "output": url}
    )


def apply_modules(tree, result, bodies):
    urls = list(bodies)
    policy = tree.site.delivery
    site = result.site
    if policy.get("public_search"):
        _search(bodies, result)
    if policy.get("prefetch"):
        _intent(tree, urls, result)
    if not policy.get("owners"):
        return
    graph = component_graph(tree)
    by_route = {url: route_components(tree, url, graph) for url in urls}
    heads = dict.fromkeys(urls, site.head)
    for name, owners in sorted(policy["owners"].items()):
        if set(owners) - graph.keys():
            raise ValueError("Unknown component file in delivery owners")
        path = PUBLIC + name
        active = sorted(u for u, files in by_route.items() if files.intersection(owners))
        record = {"owner": path, "components": sorted(owners), "routes": active}
        if any(name.encode() in v for k, v in tree.site.assets.items() if k != path) or any(
            name in body for body in bodies.values()
        ):
            result.decisions.append(dict(record, action="keep", reason="other-public-reference"))
            continue
        if path in result.styles:
            result.decisions.append(dict(record, action="keep", reason="shared-stylesheet"))
            continue
        css = name.endswith(".css")
        tag = f'<link rel="stylesheet" href="{path}">' if css else f'<script defer src="{path}"></script>'
        for route in heads:
            if route not in active:
                heads[route] = heads[route].replace(tag, "")
        if active:
            result.decisions.append(dict(record, action="scope", reason="component-owner"))
        else:
            del site.assets[path]
            site.head = site.head.replace(tag, "")
            site.styles = tuple(n for n in site.styles if n != name)
            site.scripts = tuple(n for n in site.scripts if n != name)
            result.decisions.append(dict(record, action="omit", reason="unused-component-asset"))
    site.route_heads = heads
