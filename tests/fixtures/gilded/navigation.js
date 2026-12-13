// Gilded document navigation. Each load has one active article.
const html = document.documentElement;
html.classList.add("fura-root");
html.dataset.theme = "dark";
html.dataset.finish = "Gilded";
try {
  html.dataset.theme = localStorage.getItem("gilded-study") || "dark";
  html.dataset.finish = localStorage.getItem("gilded-finish") || "Gilded";
} catch {}
const current = document.querySelector("[data-page]");
document.body.dataset.current = current.dataset.page;
document.title += " · Furatena";
const $ = (s) => document.querySelector(s),
  all = (s, e = document) => [...e.querySelectorAll(s)];
const theme = $(".switch"),
  menu = $(".menu"),
  nav = $("#links");
function applyTheme(mode) {
  document.documentElement.dataset.theme = mode;
  theme.title = "Switch to " + (mode === "dark" ? "light" : "dark") + " mode";
  theme.setAttribute("aria-label", theme.title);
}
applyTheme(document.documentElement.dataset.theme);
let requested = document.documentElement.dataset.theme;
const landscape = valleyController((n) => {
  const mode = n < 0.5 ? "light" : "dark";
  if (mode !== document.documentElement.dataset.theme) applyTheme(mode);
});
landscape.jump(requested === "dark" ? 1 : 0);
theme.onclick = () => {
  requested = requested === "dark" ? "light" : "dark";
  const next = requested === "dark" ? 1 : 0;
  const art = document.querySelector("article:not([hidden]) .art.valley");
  if (art && art.clientHeight) landscape.go(next);
  else landscape.jump(next);
  try {
    localStorage.setItem("gilded-study", requested);
  } catch {}
};
function closeNav() {
  nav.classList.remove("open");
  menu.setAttribute("aria-expanded", "false");
  all("details").forEach((d) => (d.open = false));
}
menu.onclick = () => {
  const open = nav.classList.toggle("open");
  menu.setAttribute("aria-expanded", String(open));
};
document.addEventListener("click", (e) => {
  if (e.target.closest("summary"))
    all("details").forEach((d) => {
      if (!d.contains(e.target)) d.open = false;
    });
  if (
    (!e.target.closest("nav") && !e.target.closest(".menu")) ||
    e.target.closest("a")
  )
    closeNav();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("dialog[open]")) {
    const d = $("details[open]");
    if (d) d.querySelector("summary").focus();
    else if (nav.classList.contains("open")) menu.focus();
    closeNav();
  }
});
for (const frame of all("[data-tabs]")) {
  const buttons = all(".tabs button,.qlist button", frame),
    panels = all("[data-panel]", frame);
  const show = (i) => {
    buttons.forEach((b, j) => {
      b.classList.toggle("chosen", i === j);
      b.setAttribute("aria-pressed", String(i === j));
      panels[j].hidden = i !== j;
    });
  };
  buttons.forEach((b, i) => {
    b.onclick = () => show(i);
    b.onkeydown = (e) => {
      if (!["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key))
        return;
      e.preventDefault();
      const j =
        (i +
          buttons.length +
          (["ArrowRight", "ArrowDown"].includes(e.key) ? 1 : -1)) %
        buttons.length;
      show(j);
      buttons[j].focus();
    };
  });
  show(0);
}
let toastTimer;
for (const b of all(".code button"))
  b.onclick = async () => {
    const code = b.previousElementSibling;
    try {
      await navigator.clipboard.writeText(code.innerText);
      $("#toast").textContent = "Copied to clipboard";
    } catch {
      const r = document.createRange();
      r.selectNodeContents(code);
      getSelection().removeAllRanges();
      getSelection().addRange(r);
      $("#toast").textContent = "Text selected. Use Copy.";
    }
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => ($("#toast").textContent = ""), 2200);
  };

function focusSection() {
  const target = document.getElementById(location.hash.slice(1));
  if (!target) return;
  if (target.matches("[data-route-tab]")) target.click();
  if (target.id !== "main") {
    target.tabIndex = target.matches("button") ? 0 : -1;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start" });
  }
}
for (const a of all("nav a,.side a")) {
  if (
    a.pathname === plumeRoutes[current.dataset.page] ||
    (current.classList.contains("reader") &&
      a.closest("nav") &&
      a.pathname === plumeRoutes.installation)
  ) {
    if (!a.hash) a.setAttribute("aria-current", "page");
  }
}
window.addEventListener("hashchange", focusSection);
window.addEventListener("pageshow", () => {
  closeNav();
  for (const d of all("dialog[open]")) d.close();
});
focusSection();
for (const item of all("[data-run]"))
  item.onclick = () => {
    const frame = item.closest(".frame");
    frame.classList.toggle("rechecked", item.dataset.run === "after");
    for (const opt of all("[data-run]", frame))
      opt.setAttribute("aria-pressed", String(opt === item));
  };
const root = document.documentElement,
  finder = $("#finder"),
  appearance = $("#appearance"),
  input = $("#finder input");
function syncLook() {
  const look = root.dataset.finish;
  $(".finish span").textContent = look;
  for (const el of all("[data-look]"))
    el.setAttribute("aria-pressed", el.dataset.look === look);
  for (const el of all("[data-light]"))
    el.setAttribute("aria-pressed", el.dataset.light === root.dataset.theme);
  for (const el of all("[data-token]"))
    el.textContent = getComputedStyle(root).getPropertyValue(
      "--" + el.dataset.token,
    );
}
for (const el of all("[data-look]"))
  el.onclick = () => {
    root.dataset.finish = el.dataset.look;
    try {
      localStorage.setItem("gilded-finish", el.dataset.look);
    } catch {}
    syncLook();
    if (appearance.open) appearance.close();
  };
for (const el of all("[data-light]"))
  el.onclick = () => {
    if (el.dataset.light !== requested) theme.click();
    appearance.close();
  };
syncLook();
new MutationObserver(syncLook).observe(root, {
  attributes: true,
  attributeFilter: ["data-theme"],
});
$(".finish").onclick = () => appearance.showModal();
for (const d of [finder, appearance]) {
  d.querySelector("[data-close]").onclick = () => d.close();
  d.onclick = (e) => {
    if (e.target === d) {
      const r = d.getBoundingClientRect();
      if (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      )
        d.close();
    }
  };
}
for (const el of all(".guideMenu")) {
  const side = el.closest(".reader").querySelector(".side");
  el.setAttribute("aria-expanded", "false");
  el.onclick = () =>
    el.setAttribute("aria-expanded", side.classList.toggle("expanded"));
}
function guideState() {
  for (const el of all(".guideMenu")) el.setAttribute("aria-expanded", "false");
  for (const el of all(".toc a"))
    el.classList.toggle("here", el.hash === location.hash);
}
window.addEventListener("hashchange", () => {
  collapseGuide();
  guideState();
});
guideState();
const catalog = all("[data-slug]", $("#search-index").content).map((el) => ({
  ...el.dataset,
  extra: el.textContent,
}));
function destination(slug) {
  const [key, spot] = slug.split("/");
  return plumeRoutes[key] + (spot ? "#" + spot : "");
}
let scope = "All",
  sel = 0;
function highlight(i) {
  const hits = all(".hits a");
  if (!hits.length) return;
  sel = (i + hits.length) % hits.length;
  hits.forEach((a, j) => a.classList.toggle("pointed", j === sel));
  hits[sel].scrollIntoView({ block: "nearest" });
}
function updateResults() {
  const hits = $(".hits");
  hits.replaceChildren();
  const q = input.value.trim().toLowerCase();
  const score = (item) =>
    item.label.toLowerCase().startsWith(q) && !item.slug.includes("/")
      ? -1
      : item.label.toLowerCase().startsWith(q)
        ? 0
        : item.label.toLowerCase().includes(q)
          ? 1
          : 2;
  const match = catalog
    .filter(
      (x) =>
        (scope === "All" || x.group === scope) &&
        q
          .split(/\s+/)
          .every((term) =>
            Object.values(x).join(" ").toLowerCase().includes(term),
          ),
    )
    .sort((a, b) => score(a) - score(b));
  for (const item of match) {
    const a = document.createElement("a");
    a.href = destination(item.slug);
    for (const [tag, txt] of [
      ["small", item.group],
      ["strong", item.label],
      ["span", item.detail],
    ]) {
      const e = document.createElement(tag);
      e.textContent = txt;
      a.append(e);
    }
    a.onclick = () => {
      finder.close();
      if (a.href === location.href) focusSection();
    };
    hits.append(a);
  }
  if (!match.length) {
    const msg = document.createElement("p");
    msg.textContent =
      "No matches here. Try another term or search all sections.";
    const reset = document.createElement("button");
    reset.textContent = "Clear filters";
    reset.className = "source";
    reset.onclick = () => {
      input.value = "";
      setScope("All");
    };
    msg.append(reset);
    hits.append(msg);
  }
  $(".help span").textContent =
    match.length +
    " result" +
    (match.length === 1 ? "" : "s") +
    " in this preview";
  hits.scrollTop = 0;
  highlight(0);
}
function setScope(s) {
  scope = s;
  for (const b of all("[data-scope]"))
    b.setAttribute("aria-pressed", b.dataset.scope === s);
  input.focus();
  updateResults();
}
function search() {
  if ($("dialog[open]")) return;
  closeNav();
  finder.showModal();
  input.value = "";
  setScope(
    document.body.dataset.current && $(".reader:not([hidden])")
      ? "Docs"
      : "All",
  );
}
for (const el of all("[data-search]")) el.onclick = search;
for (const b of all("[data-scope]"))
  b.onclick = () => setScope(b.dataset.scope);
input.oninput = updateResults;
input.onkeydown = (e) => {
  if (["ArrowUp", "ArrowDown"].includes(e.key)) {
    e.preventDefault();
    highlight(sel + (e.key === "ArrowUp" ? -1 : 1));
  }
  if (e.key === "Enter") all(".hits a")[sel]?.click();
};
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (finder.open) finder.close();
    else search();
  }
});
const ns = "http://www.w3.org/2000/svg";
function lines(svg, d, dy) {
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", d);
  p.setAttribute("transform", "translate(0 " + dy + ")");
  p.setAttribute("class", "thread" + (dy === 0 ? " pick" : ""));
  svg.append(p);
}
const art = $("[data-page=publishing] .figure>svg");
if (art)
  for (const end of [60, 160, 260])
    for (let j = -3; j <= 3; j++) {
      const from = 160 + (end - 160) * 0.135;
      lines(
        art,
        "M149 " + from + " C220 " + from + " 230 " + end + " 304 " + end,
        j * 2.7,
      );
    }
const list = $(".routes");
if (list) {
  const channels = document.createElementNS(ns, "svg");
  channels.setAttribute("viewBox", "0 0 200 260");
  channels.setAttribute("preserveAspectRatio", "none");
  channels.setAttribute("aria-hidden", "true");
  list.append(channels);
  for (const [i, row] of all("a", list).entries()) {
    const g = document.createElementNS(ns, "g");
    channels.append(g);
    const end = 32.5 + i * 65,
      from = 94 + i * 24;
    for (let j = -3; j <= 3; j++)
      lines(
        g,
        "M0 " + from + " C94 " + from + " 104 " + end + " 200 " + end,
        j * 2.65,
      );
    const pick = () => {
      for (const item of channels.children)
        item.classList.toggle("lit", item === g);
    };
    row.onmouseenter = pick;
    row.onfocus = pick;
    if (i === 0) pick();
  }
}
for (const button of all(".code button"))
  button.addEventListener("click", () => {
    const t = $("#toast");
    const watch = new MutationObserver(() => {
      watch.disconnect();
      if (t.textContent.startsWith("Copied")) {
        button.classList.add("copied");
        setTimeout(() => button.classList.remove("copied"), 2000);
      }
    });
    watch.observe(t, { childList: true });
  });

function collapseGuide() {
  const open = $(".side.expanded");
  if (!open) return;
  open.classList.remove("expanded");
  open.parentElement
    .querySelector(".guideMenu")
    .setAttribute("aria-expanded", "false");
}
document.addEventListener("click", (ev) => {
  if (!ev.target.closest(".side,.guideMenu")) collapseGuide();
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && $(".side.expanded") && !$("dialog[open]")) {
    $(".side.expanded").parentElement.querySelector(".guideMenu").focus();
    collapseGuide();
  }
});
finder.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    e.preventDefault();
    e.stopPropagation();
    finder.close();
  }
});
