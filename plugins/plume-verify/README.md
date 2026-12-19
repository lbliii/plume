# Plume Verify

Give Claude Code or Codex a fast, local check before an agent finishes
working on a Plume project. The plugin adds a reusable skill and an opt-in
Stop hook. The hook runs the existing Plume CLI; the Python package is
unchanged.

## Install a local development copy

Prerequisites: macOS or Linux, `python3` (3.9 or newer), and Plume 0.3.2 or
newer on the agent client's PATH. Plume itself requires Python 3.14+.
The hook does not install anything or use `uv run` to sync dependencies.

**Claude Code** (from a checkout of this branch):

```sh
claude --plugin-dir /absolute/path/to/plume/plugins/plume-verify
```

For a persistent install, use `/plugin marketplace add /absolute/path/to/plume`
and `/plugin install plume-verify@plume`. Restart or reload plugins as needed.

**Codex** (from a checkout of this branch):

```sh
codex plugin marketplace add /absolute/path/to/plume
codex plugin add plume-verify@plume
```

Start Codex from your project and review the hook in `/hooks` before trusting
it. Installing the plugin is not permission to run its hooks; follow your
client's trust prompts and your organization's policy.

## Opt a project in

At the root of your workspace, add **.plume-verify.json**:

```json
{"target": "site"}
```

The target can be one .plume file or a Plume route directory, not an arbitrary
site generator's source directory. In a Git checkout, the hook uses the
nearest config from its working directory up to the current worktree root.
Outside Git it looks only in the current directory. No config means no
automatic check.

For an active draft, add a path under the same project:

```json
{"target": "site", "draft": "drafts/current.plume-edit"}
```

Create the draft with `plume assemble site drafts/current.plume-edit`
(the drafts directory must exist and be outside the Plume route tree).
A configured but missing draft is an error; remove the key when the review
is done. Keep drafts out of version control if they contain private data.

- The hook runs `plume check --strict` without importing app loaders. With
  a draft it also runs `plume review` in preview mode. A passing review
  reports owners and affected views, not approval to stage. Use manual
  `plume review` for the full report or drafts assembled with extra assets.
- A failure gives the agent one chance to correct it. If it persists, the
  hook reports the result without requesting another continuation. Each
  command has a 20-second timeout. This is not a merge or release gate.
- The hook never installs dependencies, runs project-defined commands,
  stages sources, or calls a model. The skill guides separately approved
  browser and host checks. Neither verifies Markdown claims against an app;
  Pressroom's prose-to-probe experiment is not part of this plugin.

Use the same check manually or in a CI job after installing Plume:

```sh
python3 -I /absolute/path/to/plume/plugins/plume-verify/hooks/verify.py --root "$PWD"
```

Unlike the hook, the manual command exits nonzero on every failure, including
missing setup. To disable automated verification for this project, remove
the config; to disable it everywhere, disable the plugin or its hook in your
client.

See [Claude Code plugin manifests](https://code.claude.com/docs/en/plugins/manifest-reference)
and [Codex hook trust and lifecycle](https://learn.chatgpt.com/docs/hooks).
