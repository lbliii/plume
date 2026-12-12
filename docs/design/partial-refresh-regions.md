# Partial refresh regions (gap 3 of 8)

Status: draft for Lawrence's review. Implemented on branch `plume/partial-refresh-regions` in lbliii/plume.
No Kida or Chirp change is needed.

## Problem

In a route tree only two things change without a full load: the layout's `content` slot
(on a boosted click) and its `nav` block (out of band, so the active item follows).
Everything else in a layout is frozen until the next full load, and nothing on a page can
update on its own. The Sunwell prototype shows the cost: the chat header's run status pill
(`chats/{chat}/page.plume`) and the workbench header can only change by swapping the whole
slot, which resets scroll and focus and re-renders the transcript.

A **region** is a named block that the host can re-render on its own, at any time, without
touching the rest of the page.

## Interface

### Declaring a region

A file lists its regions in the `@plume` header. Each name must be a block of that file.

```
@plume 1
title = "Chat"
regions = ["chat_status"]

@layout
<header class="bar">
  <h1>{{ c.title }}</h1>
  {% block chat_status %}<span class="pill {{ c.status }}">{{ c.status }}</span>{% end %}
</header>
```

Any file can declare regions: a page or a `_layout.plume`. A region is still an ordinary
Kida block, so `Page.render_block("chat_status")` keeps working for hand-wired hosts.

Why a header list and not a new tag: blocks are already Plume's unit of "a piece the host can
render on its own" (SPEC section 5 rule 4, and interactions' `replace`), and the list keeps the
opt-in explicit, because a region changes the HTML the block produces. Kida's own
`{% region %}` tag (a block with parameters) was considered and not used: region parameters
would have to come from the request, which is the shared-data and live-data gaps' business,
and Plume would need a Kida change to read them.

### Refreshing a region

There are four ways a region refreshes. All of them hit the URL the page lives at.

1. **On navigation, automatically.** On a boosted swap under a layout, every region of a layout
   that stays on screen is re-rendered out of band, next to its nav block. Regions of the page
   itself travel inside the new slot content. So a layout's header status follows the route.
2. **On an event.** Each region has a hidden refresher that fetches the region when the event
   `plume:refresh-<name>` reaches `<body>`. A script, an Alpine island, or another htmx
   element fires it, for example `htmx.trigger(document.body, "plume:refresh-chat_status")`.
3. **From a server reply.** Any Chirp handler (a form POST, for example) can set
   `HX-Trigger: plume:refresh-chat_status`; `plume.regions.refresh_trigger([...])` builds
   the value. htmx fires the event, it bubbles to the body, and the refresher runs.
4. **Inline in a server reply.** A handler that already knows the new state returns
   `tree.render_regions(path, ["chat_status"])`: out-of-band markup for each region, no second
   request. This is the hook the forms (gap 5) and live data (gap 6) work should use.

An author can also point any htmx element at a region directly:
`hx-get="/chats/a" hx-target="#plume-region-chat_status" hx-swap="innerHTML"`.

Polling (`every 5s`) is deliberately not part of this gap; live updates belong to gap 6.

## Compile behavior

### HTML

In a route tree, each region block renders as its element followed by its refresher:

```html
<div id="plume-region-chat_status" class="plume-region" data-plume-region="chat_status"
     style="display:contents"> ...block output... </div>
<span id="plume-refresh-chat_status" hidden
      hx-get="/chats/a" hx-trigger="plume:refresh-chat_status from:body"
      hx-target="#plume-region-chat_status" hx-swap="innerHTML"></span>
```

* `display:contents` keeps the wrapper out of layout, the same trick the nav wrapper uses.
* The refresher sits **beside** the region, not on it. htmx attributes inherit, so if the region
  element carried `hx-target`, every boosted link inside it would swap into the region instead
  of the slot. The browser check confirms a link inside a region still swaps the slot.
* `hx-get` is the concrete URL being rendered (`/chats/a`, not `/chats/{chat}`), escaped.
* On a navigation swap, a kept layout's region and refresher are both sent with
  `hx-swap-oob="true"` (outerHTML), so the refresher's `hx-get` moves to the new URL.
* Files with no regions render exactly as before.
* Standalone pages (`PlumePlugin`, `Page.render`) are unchanged: regions only get wrappers
  inside a route tree, where Plume owns the URLs.

### Server routes

No new routes. The existing route-tree handler branches on the htmx target:

| Request | Answer |
|---|---|
| no htmx | full document |
| `HX-Target: plume-slot-N` | slot content plus out-of-band nav and layout regions, or `HX-Redirect` when leaving the layout |
| `HX-Target: plume-region-<name>` | 200, the inside of that one region, for an innerHTML swap |

The region renders with the context of the file that declares it (route parameters fill its
inputs, `page.path` is the URL), the same way nav blocks do.

Python API on `RouteTree`: `render_region_at(path, name)`, `render_regions(path, names)` (out of
band), `region_owner(route, name)`. Helpers in `plume.regions`: `refresh_trigger`, `wrap`.

## Caching and Vary

One URL now answers with three different bodies depending on request headers, and the slot
answer also depends on where the user came from. Every response from the route-tree handler,
including 400, 404 and `HX-Redirect`, carries:

```
Vary: HX-Request, HX-Target, HX-Current-URL
```

merged with any existing `Vary` (Chirp's `Response.with_vary`, so a CORS `Vary: Origin` is kept).
This fixes the known bug that fragment responses had no `Vary`, for Plume route trees.
`HX-Current-URL` makes slot answers effectively uncacheable in a shared cache; that is the
correct trade until slot answers stop depending on the previous page. Region answers are
cacheable per URL and region name. Paths that match no route never reach Plume (Chirp answers
them), so they get Chirp's headers. Chirp's own `Page` already sets `Vary: HX-Request`; whether
Chirp should also vary on `HX-Target` for its own fragments is a Chirp question, out of scope.

## Failure modes

### Checked when the file loads (errors)

| Code | Rule |
|---|---|
| BNG-360 | `regions` is not a list of non-empty strings |
| BNG-361 | a listed region is not a block of the file |
| BNG-362 | `content` or `nav` listed as a region (the slot and nav already refresh) |
| BNG-363 | a region listed twice |
| BNG-364 | nested regions: a region inside another region, the slot or nav, or containing one of them |
| BNG-365 | a region inside a loop or def (it would render many times with one id, and the loop variable is not there when the region renders alone) |

A region inside an `{% if %}` or inside an ordinary block is allowed. When the condition is false
the region is not on screen, its refresher is absent, and a refresh event does nothing.

### Checked for the tree (error)

| Code | Rule |
|---|---|
| BNG-560 | two files along one route declare the same region name (the ids would collide). Pages on different routes may reuse a name. |

### At request time

| Case | Answer |
|---|---|
| Unknown region: no file in the app declares it | 400, `HX-Reswap: none` |
| Region exists in the app but not on this route (stale page, wrong URL) | 404, `HX-Reswap: none` |
| Route does not exist | 404 |
| Picked data has no entry | 404 (unchanged) |

htmx does not swap 4xx answers, and `HX-Reswap: none` makes that explicit, so a bad refresh
leaves the region as it was instead of blanking it.

## Test plan

`tests/test_regions.py`:

* Compile output: wrapper id, refresher attributes, concrete URL, refresher outside the
  region, files without regions unchanged.
* Navigation: a kept layout's regions arrive out of band with the new URL; page regions travel in
  the slot; no extra out-of-band markup without regions.
* Region rendering: only the inside comes back, for layout and page regions; unknown and
  not-on-route raise their own errors; `render_regions` and `refresh_trigger`.
* One case per rule BNG-360 to 365 and BNG-560; `if` and plain blocks allowed; block ancestry
  sees through `if` and marks loops.
* `plume check` stays clean on a tree with regions.
* Through Chirp: full load, region requests for page and layout regions, unknown (400), not on
  route (404), slot swap, and `Vary` on every Plume answer.
* Browser (run by hand with Playwright against `plume serve`): navigating updates a layout
  region and moves its refresher's URL; firing `plume:refresh-<name>` fetches only the region;
  a link inside a region still swaps the slot; no page errors.

## Not in this gap

* Polling and server push (gap 6, live data).
* Posting forms and choosing which regions a reply refreshes (gap 5, forms). It should call
  `render_regions` or set `HX-Trigger`.
* Regions with parameters, or many copies of one region in a list.
* Keeping state such as scroll or a draft inside a region across a refresh (gap 7).
