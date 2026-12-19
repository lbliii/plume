---
title: Running pages
description: Choose which behavior runs in the browser and which needs a Python host.
weight: 45
---

A rendered page is HTML. Links and native controls can work without a framework. Plume can add browser behavior to that page; a separate host is needed when a request has to read fresh data, write state, or check access.

## In the browser

- [Local interactions](/docs/interactions/): bind a toggle or panel without starting a host. Browser-local state is not server persistence.
- [Motion Studio](/docs/motion/): try a reversible transition, inspect the markup, and check reduced motion.

## With a host

- [Chirp hosting](/docs/hosting/): connect forms and Python handlers or package a desktop app. The host owns permissions, writes, and persistent state.
- [Python loaders and islands](/docs/preview/): supply fresh typed values and try a hosted island. Use only trusted application code.
- [Live updates](/docs/live/): exercise delivery and reconnect behavior, then decide whether one worker or SQLite replay fits.

Start with the [gallery](https://lbliii.github.io/plume/gallery.html) to see the difference between static output, a browser simulation, and a host-backed workflow. Check the actual behavior with the intended runtime; a gallery preview or a successful render is not that check.
