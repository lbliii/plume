---
title: Delivery and builds
description: Trace the journal’s elevation chart to its stylesheet and check whether the home page still downloads it.
weight: 50
---

The [journal you built by hand](/docs/routes/#build-and-open-the-site) has two pages. The full Field notes example adds a chart to the entry. It also adds two kinds of CSS. The paper background belongs on both pages, but the chart styles are useful only on `/field`.

Run these examples from the root of a Plume checkout. Use fresh output directories so you can compare the results side by side.

## Find the owner

```sh
plume owners site/fieldnotes --html > owners.html
plume owners site/fieldnotes --out suggested
plume analyze suggested --html > delivery.html
```

Open `owners.html` and find the elevation selector. Plume traced it to `_components/elevation.plume`, which only the entry calls. The paper styles stay shared.

The second command writes editable sources and a proposed asset manifest into `suggested/`. Open `delivery.html` to see what that proposal would mean for each route. Check selectors that match several components and classes that JavaScript adds after load. If you can’t tell which pages need a file, keep it shared. To review scripts too, request `--include-scripts` explicitly.

## Compare two builds

```sh
plume build suggested plain
plume build suggested optimized --optimize
python -m http.server 8000 --bind 127.0.0.1 --directory optimized
```

Visit `http://127.0.0.1:8000/` with the browser’s network panel open. Reload with caching disabled and look for the chart stylesheet. You should find it on `/field/` and be able to open the elevation profile there. The home page should still show the paper background without requesting the chart styles.

Follow the links in both directions. If the chart looks different, stop the server with Ctrl+C and repeat the server command with `--directory plain`. That gives you a comparison with the same sources and the optimization turned off.

## Measure delivery

Save a report before your next edit. After making the edit, run the second command with the same Plume environment.

```sh
plume analyze suggested --json > before.json
plume analyze suggested --compare before.json --json
```

A larger build and a slower page are different observations. Build bytes count files on disk. Encoded totals estimate their compressed sizes. A returning visitor may already have the largest file in the browser cache. Use the network panel to check that visit and [delivery budgets](https://github.com/lbliii/plume/blob/master/docs/analysis.md) to catch growth in the files you generate.

## Check the homepage on wide screens

With the [browser tools](https://github.com/lbliii/plume/blob/master/docs/browser.md) installed, run this on a trusted local project.

```sh
plume analyze suggested --browser --route /
```

After measuring the current and optimized builds, Plume widens the browser from 1440 to 5120 CSS pixels. If a heading splits a word, leaves punctuation on a line by itself or gains lines, the report names the affected build and width. Check the padding on both columns if the report says one got narrower. The command exits with a failure status and keeps the timing results.
