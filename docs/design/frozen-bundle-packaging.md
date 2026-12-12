# Frozen bundle packaging

Status: built on branch plume/frozen-bundle-packaging. Not merged, no release.

## Goal

A Plume route tree ships inside a double-clickable Chirp desktop app (Perch, PyInstaller one-folder macOS bundle) and works with the network off, the same way it works from a developer's checkout. The first user is the Sunwell V2 prototype.

## What was already true

* route_app(folder) returns one Chirp app, served the same on the web and in the desktop host.
* An earlier proof froze the store sample and served every route offline, with htmx from the app and no CDN.
* Chirp's Perch reads loader.bundle_dirs() on each loader added with App.add_loader, and copies those folders into the bundle. Plume's loader now names the route tree folder (carried over from the open app-folder PR, which this branch supersedes).
* Chirp's PyInstaller hook, Kida's and Pounce's are found without flags. Plume had none.

## What was missing

1. Nothing said what a Plume app needs beyond "the folder": the in-flight branches add files of new kinds (_data/, _components/, loaders as .py, browser scripts inside the plume package, island scripts through Chirp).
2. Plume's own package data (the browser scripts forms and navigation state add) was never collected: PyInstaller does not see non-Python files, and the package-data list in pyproject only names py.typed.
3. Python files shipped as data are never analysed, so what they import is missing from the bundle.
4. An absolute path on the build machine is baked into the frozen app. It would read the developer's copy when it exists, and fail with a blank page when it does not.
5. A missing file in the bundle showed up as a 404 or an empty page, long after start-up.
6. The V2 prototype loads Alpine from a CDN. Offline, its menus and quick-open silently do nothing.

## Interface

All in plume.bundle. It imports neither Chirp nor PyInstaller.

```python
plan(root, *, dest=None) -> BundlePlan
```

Reads the app folder, writes nothing. A BundlePlan has:

| field | meaning |
|---|---|
| files | every file to carry: path (relative, forward slashes), kind, size |
| kinds | counts per kind |
| hidden_imports | modules the app's .py files import and that are installed |
| missing_modules | imported by a loader but not installed (a build error) |
| external | http(s) assets the pages load (a build error for desktop) |
| skipped / warnings | what was left out and why |
| data_files() | (source file, destination folder in the bundle) pairs, PyInstaller's datas |
| pyinstaller_args() | --collect-data plume, --collect-submodules plume, one --add-data per file, one --hidden-import per module |

File kinds, decided by path alone so new in-flight features need no code change here:

| kind | files |
|---|---|
| page | page.plume, any other .plume |
| layout | _layout.plume |
| component | .plume under a _components folder (feat/shared-components) |
| data | .json and .toml anywhere, including _data/ (plume/shared-data-folder) and picked data beside a page |
| loader | .py files (plume/python-data-loaders) |
| asset | everything else: css, js, images, fonts, svg |

Skipped: dot files and folders, __pycache__, .pyc, editor swap files, node_modules, and symlinks (reported, never followed or bundled).

```python
resolve_root(path) -> Path
```

Where the app folder is now. Not frozen: the path as given. Frozen (sys.frozen with sys._MEIPASS): a relative path is read from the bundle root; an absolute path inside the bundle is kept; an absolute path outside it (the build machine's) maps to the bundle folder with the same name, which is where Perch puts a resource that sits outside the project. The build machine's copy is never read. Nothing found: PlumeBundleError naming every place it looked.

```python
verify_tree(tree) -> None
```

Called by PlumeRoutes after the tree loads. No-op on a developer machine (plume check is their tool). In a frozen app it raises PlumeBundleError when the folder is missing, when the tree has any error, or when a data file a page names is absent, listing up to ten problems with file and line. It warns (PlumeBundleWarning) about network assets.

Also:

* plume bundle DIR prints the plan; --args prints the PyInstaller flags one per line; exit 1 for a network asset (unless --allow-external) or a loader module that is not installed.
* PlumeLoader.bundle_dirs() (Perch reads this today) and PlumeLoader.bundle_hidden_imports() (Perch does not read it yet).
* route_app defaults managed_assets to "bundle" when frozen. An explicit value wins.
* A pyinstaller40 entry point, plume._pyinstaller.get_hook_dirs, with hook-plume.py: copy-metadata, collect_data_files("plume") and collect_submodules("plume"). Everything comes from the installed package, not a list, so a script added later is carried without editing the hook.

## Runtime behavior

1. The frozen entry imports the app module, which calls route_app(HERE / "tree").
2. resolve_root picks the bundle's copy. Plume's own files come through importlib.resources, which PyInstaller serves from the same bundle (the hook put them there). Pages are read from the folder with ordinary file reads; nothing is written there, since a signed .app is read-only. User data belongs in chirp.packaging.user_data_dir.
3. verify_tree runs once. Anything it finds stops start-up, before the window announces a URL.
4. Requests are served as on the web.

## Failure modes

| situation | result |
|---|---|
| app folder not in the bundle | PlumeBundleError: names the folder, every path tried, and the fix (resources = [...]) |
| a page's data file missing | PlumeBundleError at start-up, file and page named |
| a _data file missing | start-up error from the shared data loader, naming the file and the page line |
| tree has errors | PlumeBundleError with the first ten, file and line |
| page loads a CDN asset | build: plume bundle exits 1. Run time: PlumeBundleWarning naming the first one |
| loader imports a module that is not installed | build: plume bundle exits 1 and names it |
| app path is the build machine's absolute path | the bundle's same-named folder is used; the outside copy never is |
| tree outside the project root | Perch names the resource by folder name; resolve_root maps to it |
| package script not collected | caught in the test run: every non-Python file in src/plume must match a package-data glob |

A start-up error ends the process with the message on stderr. The Perch window host does not turn that into a dialog today (Chirp work, below).

## Tests

* tests/test_bundle.py (always runs): kind classification, plans over every sample app and a synthetic tree holding every kind, destinations, loader imports, network-asset detection with line numbers and the false-positive cases (links, canonical, data URLs), the command, path resolution in a pretend frozen process (relative, inside, outside, missing), start-up checks, route_app defaults, the package-data and hook ratchets.
* tests/test_frozen_bundle.py (PLUME_FREEZE=1, macOS, one build at a time, about a minute each): builds the store sample, the Sunwell V2 prototype copy and the pre-arrows V2 snapshot into real .app bundles with Perch, starts each under a sandbox profile that denies every non-local connection, and checks:
  * the sandbox really blocks an outside request;
  * the bundle holds every file the plan listed;
  * every route and every link answers 200, an unknown route answers 404;
  * every script comes from the app (htmx and Alpine over local paths, none from a CDN);
  * a click inside the layout swaps only the slot;
  * Plume's own package data is in the bundle;
  * a real browser (Playwright, every non-local request blocked) runs htmx and Alpine, every x-data starts, and V2's quick-open filter works;
  * deleting a data file from a copy of the bundle stops start-up with the file named and no URL announced;
  * deleting the app folder stops start-up with the fix named.

The V2 prototype is copied to a scratch folder and never edited in place. Its one CDN tag is removed in the copy and the app asks Chirp for its own pinned Alpine (alpine=True). The test first asserts the plan sees that tag, so the check is real.

## Cross-check with work in flight

| branch | adds | covered by |
|---|---|---|
| plume/shared-data-folder | _data/*.json, *.toml | data kind. Verified: V2 on the current prototype (which now uses shared = ...) freezes and serves offline on top of this branch plus that branch |
| feat/shared-components | _components/*.plume | component kind (unit test) |
| plume/nested-layouts | more _layout.plume files, JSON beside nested pages | layout and data kinds |
| plume/partial-refresh-regions | regions client script, if any | package data, by the hook's data collection |
| plume/form-submissions | src/plume/runtime/plume.js (read by importlib.resources) | hook collects it; the package-data ratchet fails until its glob is listed (it already is on that branch) |
| plume/state-across-navigation | src/plume/keep.js | same |
| plume/alpine-islands | island runtime served by Chirp (chirp.ext.alpine_islands), Alpine from Chirp | Chirp's own hook collects Chirp's data and submodules; the app sets alpine=True |
| plume/python-data-loaders | .py files in the tree | loader kind and hidden imports by reading the files. Its spec was not written yet when this was built. If loaders are instead imported by package name, their package must be an installed dependency of the app; revisit when its spec lands |
| plume/live-data-subscriptions | no new file kind expected | recheck when written |

Merging this branch alone with each in-flight branch: only the forms and state branches touch the same lines (chirp_plugin.py, small), and the shared-data test file has an add-and-add overlap. All easy by hand.

## Chirp release and what Chirp still needs

Needed from Chirp, and none of it is in a release yet (the latest is 0.13.1):

1. The loader bundle_dirs support. Merged on main, in the next release. Without it Perch bundles no route tree, so the app fails with the "not in this bundle" error.
2. The native bridge (named, typed operations from pages). Merged, unreleased. Not needed to serve pages, needed for the folder picker, export and save.
3. Perch reading PlumeLoader.bundle_hidden_imports() so loader imports reach PyInstaller. Until then, import those modules in the app's entry module.
4. A native error dialog when start-up fails, so a double-clicked app that stops on a missing file says so instead of closing.

Plume side: this branch needs nothing else from Chirp. It runs today against Chirp from main.

## Sunwell pin migration plan (plan only, nothing edited)

Where Sunwell stands: chirp 0.11.1 from a fixed commit, the prototype distribution bengal-chirp-desktop from the same commit, the legacy [tool.chirp-desktop] table with its own entry (sunwell.desktop:main) and resources, Python 3.14 only, and a milo-cli constraint from a git commit.

1. Wait for the Chirp release that contains items 1 and 2 above. Do not pin another commit.
2. Work in a new clone, not the current Sunwell checkout.
3. Dependencies: bengal-chirp[ai,forms] to that release (both extras still exist), replace bengal-chirp-desktop with chirp-perch, drop both git sources, add plume-pages. Re-check the milo-cli constraint: Chirp 0.13.1 accepts Milo 0.5.
4. Kida: Plume pins kida-templates below 0.15. Chirp accepts 0.12 and later. Kida 0.15 is in release prep, so either Plume widens its range when 0.15 ships, or Sunwell holds Kida at 0.14 until it does. This is a decision.
5. Config: move [tool.chirp-desktop] to [tool.perch]. Sunwell has its own entry, which Perch does not call, so the tree folder and the existing resources stay listed by hand. If V2 becomes Sunwell's window, host it by mounting the route tree in the existing app instead.
6. Mount: app.mount("/", PlumeRoutes("sunwell/v2")) beside the existing routes, or route_app for a standalone V2 build.
7. Fix the one CDN tag in the V2 layout (remove it, set alpine=True or use the Alpine islands path).
8. Verify: plume bundle on the tree, perch build, the same sandbox checks as tests/test_frozen_bundle.py against the Sunwell build, and the Sunwell test suite on the new Chirp. The jump from 0.11 to 0.13 crosses two minor releases and is the largest unknown.

## Decisions to confirm

1. Network assets are a build error (plume bundle exits 1) and a run-time warning, not a run-time error.
2. A start-up problem in a frozen app is fatal. A developer machine is never affected.
3. The hook collects the whole plume package data and every submodule, instead of listing files.
4. route_app turns on bundled assets when frozen.
5. Package-data stays a hand-kept list in pyproject, guarded by a test. Alternative: one wildcard line, which will conflict with the forms and state branches.
6. Python files in the tree are data plus a scan of their imports, not importable packages.
7. V2 adopts either Chirp's non-CSP Alpine (what it uses today: inline expressions) or the Alpine islands path. V2 uses inline expressions in x-data and x-show.

## Not done

* Perch changes (hidden imports, error dialog). Chirp repo, not touched.
* Sunwell. Plan only.
* Signing, notarization and auto-update. Perch's release flow owns them.
* The python-data-loaders and live-data contracts, until their specs exist.
* A Linux or Windows bundle.
