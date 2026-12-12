# Nested layouts that keep their page transitions

Status: draft, gap 4 of 8. Branch `plume/nested-layouts`.

A section such as Settings gets its own layout (a settings sub-nav) inside the app
shell. Moving between settings pages swaps only the settings content. Leaving or
entering the section swaps the shell's content. Transitions animate the region that
changed, and nothing from the previous screen is left behind.

## 1. Interface

Nothing new to write. Layouts already nest by folder:

    workspace/
      _layout.plume                    depth 0: app shell, slot plume-slot-0
      page.plume                       /
      settings/_layout.plume           depth 1: settings sub-nav, slot plume-slot-1
      settings/page.plume              /settings
      settings/team/page.plume         /settings/team
      projects/{project}/_layout.plume depth 1: project header and tabs, reads {project}
      projects/{project}/page.plume    /projects/{project}
      projects/{project}/runs/page.plume

* Every `_layout.plume` wraps every route at or below its folder, outermost first. Its
  depth is its index in the chain (folders without a layout add no depth).
* A layout has one `content` block (the slot) and may have one `nav` block.
* A layout reads route parameters as inputs of the same name, like any file. A layout
  under `{project}` is one file but renders differently per project.
* Layout files stay self-contained. No `extends`, no `include`: the host composes.

Each layout's output is wrapped in a boosted region whose target is its own slot:

    <div class="plume-layout" hx-boost="true" hx-target="#plume-slot-D" hx-swap="innerHTML transition:true show:window:top">
      ...layout... <div id="plume-nav-D">nav</div> ... <div id="plume-slot-D" class="plume-slot" data-plume-depth="D">child</div>
    </div>

A link inherits the target of the innermost layout it sits in. A sub-nav link targets
the settings slot. A shell link targets the shell slot.

Example: `examples/nested/workspace`.

## 2. Compile and swap behavior

**Which layouts stay.** Going from screen A to URL B, layout depth d stays on screen
when, for every depth 0..d, A and B have the same layout file at that depth and that
layout gets the same inputs from both routes. `RouteTree.swap_depth(B, A)` returns
the deepest such d, or None.

Comparing inputs, not just files, fixes the cross-tenant leak found on
`samples/tenancy-dynamic`: `shared_depth` compared layout files only, so a click from
`/f/lampwork/...` to `/f/synths/...` kept the lampwork forum chrome on screen.

**Which slot is swapped.** The browser asks for slot T (the slot of the layout the
link sat in) and sends its current URL. The server:

| Case | Reply |
|---|---|
| shared depth S is None (no common layout, unknown current URL, unknown route) | `HX-Redirect`, full load |
| history restore request (`HX-History-Restore-Request`) | full document |
| T <= S | slot T's content, no retarget |
| T > S (the link's layout is leaving) | slot S's content, `HX-Retarget: #plume-slot-S`, `HX-Reswap` same swap |

| From → to (workspace sample) | Link in | Swapped |
|---|---|---|
| /settings → /settings/team | sub-nav | settings slot (1) |
| /settings/team → / | sub-nav | shell slot (0), retargeted |
| / → /settings/team | shell | shell slot (0) |
| /settings/team → /settings/billing | shell | shell slot (0), settings layout re-sent |
| /projects/aurora/runs → /projects/ember/runs | project tabs | shell slot (0), retargeted: other project |
| /settings → /projects/aurora | shell | shell slot (0) |

The swap never goes deeper than T. Swapping deeper would keep the sub-nav when a shell
link points inside the current section, but it changes what the clicked region does
and breaks callers that rely on T. Open decision 2.

**What the reply holds.** `render(B, from_slot=d)`: the page title, everything inside
slot d (inner layouts composed in full), and an out-of-band refresh of the `nav`
block of every layout at depth 0..d so active items follow the route.

**Transitions.** Each slot gets its own view-transition name, `plume-slot-D`, set in the
document head for depths 0..MAX_LAYOUT_DEPTH-1. Before this, every slot shared one
name, `plume-slot`. With two nested slots on screen the browser finds a duplicate name
and skips the transition, so nested sections never animated. With one name per depth,
a sibling swap animates only the settings content. The shell slot is captured too,
but its snapshot does not include the nested slot and is unchanged, so it shows no
motion. Full loads keep cross-document transitions (`@view-transition`).

## 3. Failure modes

| Problem | What happens | Code |
|---|---|---|
| Layout cycle | Impossible by construction: the chain is the folder path, symlinked folders are not followed, and `extends`/`include` are not allowed | BNG-502 (symlink warning) |
| Section layout with no `content` block | error | BNG-519 |
| Slot inside an `if` that is false for some route | render error, caught by `plume check` for every listed URL | PlumeRenderError / BNG-522 |
| More than MAX_LAYOUT_DEPTH (8) layouts in one chain | error on the first layout past the limit | BNG-540 |
| A file writes an id starting `plume-slot-` or `plume-nav-` | error, it would hijack a swap target | BNG-541 |
| The same written id in two files of one chain | warning: nested layouts share one document | BNG-542 |
| Layout reads a parameter that changes between screens | layout is re-sent (shared depth stops above it) | none, by design |
| Current URL missing or unknown | full load | none |
| Layout regions other than `nav` read `page.path` | they keep the old value until that layout is swapped. Known limit; partial refresh (gap 3) owns more refresh regions | none yet |

The codes are BNG-540 to 542, kept clear of BNG-524 onward in case parallel gaps take those.

## 4. Test plan

`tests/test_nested_layouts.py`, plus the updated `tests/test_routes_chirp.py`:

* swap depth table across the workspace sample: siblings, leaving, entering, section
  to section, same layout file with another parameter, unknown screen, unknown route
* no shared layout gives a full load. `shared_depth` needs every level above to stay.
* the docs sample's parameter layouts are re-sent when the section changes
* a sibling reply leaves out the shell and settings chrome and refreshes both navs out of band
* a cross-section reply carries the new section layout whole and only the shell nav out of band
* one transition name per depth, never the shared name
* failure modes: too deep (BNG-540), exactly at the limit is fine, reserved ids (BNG-541),
  shared ids warn once (BNG-542), section layout without slot (BNG-519), symlink loop
* through Chirp: sibling swap, sub-nav link out of the section retargets, shell link stays
  on its own slot, other parameter retargets with no leak, no current URL redirects,
  history restore gets a full document
* `samples/tenancy-dynamic`: with this branch its strict xfail cross-tenant swap test
  passes and the leak harness reports no chrome left from the previous tenant. Drop the
  xfail marker when the branches meet.

Not covered: a real browser run of the transitions (needs a browser smoke on the
Sunwell or Furatena prototype).

## 5. Open decisions

1. Shared depth compares a layout's inputs as well as its file.
2. The swap goes no deeper than the slot the link sat in.
3. A missing current URL means a full load, not a swap.
4. The nesting limit is 8 layouts.
5. Only the `nav` block refreshes in layouts that stay. Other regions wait for gap 3.
