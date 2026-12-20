---
title: CLI and diagnostics
description: Choose a Plume command by the question you need to answer, then read the result before editing a file.
weight: 90
---

If you have a file and want to know whether it’s valid, start with `check`. If the page renders but you can’t reach it, use `journeys`. If you need to know where a field is read before changing its type, use the `graph` command.

Run the examples from the repository root. `plume --help` lists the commands available in your environment. Install `python -m pip install "plume-pages>=0.4.0"` to use all three commands with the [example files](https://github.com/lbliii/plume/tree/master/examples).

## Validate inputs

```sh
plume check --strict --json examples/hello.plume examples/routes/chat
```

The command checks both inputs. In the JSON, `results` follows the order of the arguments, so you can tell which diagnostics came from the file and which came from the directory. At the top level, `version`, `strict` and `ok` describe the report and the outcome.

An exit status of 0 means the check passed. A validation failure returns 1. Strict mode also returns 1 for warnings, but the report still labels them as warnings. In a script, branch on the diagnostic code. When fixing the source, start with the path and line, then read the message and any recovery hint.

| Code | Where to look first |
| --- | --- |
| `BNG-109` | Can this process open the path and read it as UTF-8? |
| `BNG-422` | Does the template bind an element to the local state that the action changes? |
| `BNG-520` | Can you supply a concrete URL for the dynamic route? |
| `BNG-525` | Does the edit cross a named block? Edit the block in its page. |

## Trace a field change

Suppose the run monitor is getting a new status value. You want the template that displays the status, the source of its initial value and the events that can replace it. Run these two queries.

```sh
plume graph examples/live/runs --focus Run.status --brief
plume graph examples/routes/store --focus 'field:page.plume#Product.price' --json
```

The first follows `Run.status` through the Kida `status` block to the initial data file, the live topic and `GET /runs/{run_id}`. The same page also has a terminal stream. It stays out of the answer because it doesn’t read that field.

The second query names a specific declaration in the shop index. Try shortening the focus to `Product.price`. Now you’ll see both declarations that share the name.

| Option | What you get |
| --- | --- |
| `--brief` | A small JSON report with source locations, reads, routes, bindings and open questions |
| `--json` | The graph’s nodes, directed edges and the evidence behind them |
| Neither | A text report for the terminal |
| Omit `--focus` | The whole application rather than the dependencies of one field |

A path lets Plume inspect declarations and syntax without importing application Python. To inspect a mounted Chirp application, `plume graph --trust-host app.py:app --focus Note.body --brief` **executes the Python file**. Use it only with code you trust. For a host with multiple mounts, select one with `--mount /prefix`.

If Plume recognizes a Burrow watch, the report includes column names, the tenant and partition keys and whether the shape permits row updates. To find out whether a particular viewer can see those rows, check the [host’s access policy](/docs/live/#who-can-share-a-watch).

For a worked example, [follow the status field through the application](/docs/graph/) and see how to plan two agents’ work from a draft.

## Trace a journey

```sh
plume describe examples/routes/dashboard --json
plume journeys examples/routes/dashboard --to /settings/team --max-clicks 2
plume journeys examples/routes/dashboard --html > journeys.html
```

Open `journeys.html`. The shortest route to the team page follows **Settings** and then **Team**. Rerun the middle command with `--max-clicks 1`. It fails because the destination requires two clicks. That’s a useful check if your design calls for a direct link.

For a route without enumerable values, pass a concrete URL with `--sample`. Journeys follow links in rendered markup. Use a browser to test visibility and script behavior, and a running host to test submissions and access. Keep reports with private labels or URLs out of the public build.

## Find the next command

- [Preview an edit and approve its affected routes](/docs/review/)
- [Check why a screenshot misses a changed link name](/docs/review/#why-a-screenshot-misses-an-accessible-name-change)
- [Find the owner of a stylesheet and compare builds](/docs/delivery/)
- [Serve a trusted application locally](/docs/hosting/)
