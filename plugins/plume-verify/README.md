# Plume Verify

An agent edits a shared heading and finishes its turn. Before you open
the diff, you want to know whether the site still checks and which pages
the draft changed. Plume Verify gives Claude Code and Codex a skill for
that review and an optional Stop hook that runs the local Plume CLI.

## Install the plugin

Use macOS or Linux with `python3` 3.9 or later for the hook. Plume itself
requires Python 3.14 or later. Make sure the client can find `plume`
0.3.2 or later on its PATH. The hook leaves your environment alone,
including any dependencies you manage with uv.

To try it in Claude Code, point the client at a local Plume checkout.

```sh
claude --plugin-dir /absolute/path/to/plume/plugins/plume-verify
```

For a persistent installation, run `/plugin marketplace add /absolute/path/to/plume`
and `/plugin install plume-verify@plume`. Reload plugins or restart the client.

For Codex, add the checkout as a marketplace and install the plugin.

```sh
codex plugin marketplace add /absolute/path/to/plume
codex plugin add plume-verify@plume
```

Start Codex in your project and review the hook in `/hooks` before trusting
it. Follow your client's permission prompts and your organization's policy.

## Choose a project to check

In a project where `site` is a Plume route tree, save this as
`.plume-verify.json` at the workspace root.

```json
{"target": "site"}
```

You can also target a single `.plume` file. In the Plume repository itself,
use `site/fieldnotes` for the journal example. The enclosing `site` folder
also contains the documentation publisher.

Inside Git, the hook looks for the nearest config from the working directory
up to the current worktree root. Outside Git it checks only the current
directory. Without a config, the hook stays idle.

## Include a draft

Create a `drafts` directory outside the route tree. Run
`plume assemble site drafts/current.plume-edit` and update the config.

```json
{"target": "site", "draft": "drafts/current.plume-edit"}
```

The hook runs `plume check --strict` without importing application loaders.
For a draft it also runs `plume review` in preview mode. Review lists the
owners and views. You decide whether to stage the change. For drafts with
extra assets, use the CLI directly.

Remove the `draft` key when you finish. A missing configured draft fails
the check. Drafts can contain private data, so keep them out of version
control.

## What happens on failure?

The hook gives the agent one chance to correct the problem, then reports
any remaining failure. Each command has a 20-second timeout. To reproduce
a result locally or fail a CI job on any error, including missing setup, run

```sh
python3 -I /absolute/path/to/plume/plugins/plume-verify/hooks/verify.py --root "$PWD"
```

The hook never stages files, installs packages, calls a model or runs
project-defined commands. Browser and host checks require separate approval.
The [Pressroom experiment](https://lbliii.github.io/plume/docs/pressroom/)
uses a separate tool to check documentation claims.

Remove the project config to stop automatic checks here. To turn them off
everywhere, disable the hook or plugin in the client. See the
[Claude Code manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference)
and [Codex hook lifecycle](https://learn.chatgpt.com/docs/hooks).
