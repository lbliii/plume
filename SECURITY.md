# Security Policy

Plume has no separate security guide in docs/. This file records a short threat model for contributors and coding agents, based on observed behavior and the existing tests. It does not change any security contract.

## Reporting a vulnerability

Do not open a public GitHub issue for a suspected vulnerability. Contact the maintainers privately through the repository owner, and allow time for a fix before public disclosure. TODO(lawrence): confirm the preferred private reporting channel for Plume.

## Threat model for contributors and agent autonomy boundaries

### Assets

- The integrity and safety of HTML that Plume renders, especially when page data comes from users.
- Private data in live pages served through Chirp; docs/mission.md says "The host still decides which visitor may read a private entry."
- Availability of builds and renders (CPU use).
- Release artifacts published to PyPI as plume-pages.

### Trust boundaries and attacker capabilities

- **Untrusted data in pages.** Values placed in titles, data fields, text, and attributes must not inject markup. Observed on 7ab79d43: script tags, image tags with event handlers, and an attribute breakout value were escaped in text and attribute contexts. tests/test_limits_fuzz.py covers escaping in script and URL contexts.
- **Trusted loaders.** plume build --trust-loaders imports and runs the app's Python loaders; only trusted apps should use it.
- **Pathological inputs.** Observed locally on 7ab79d43: deeply nested elements, thousands of expressions, a 300 KB text node, unclosed braces, and 500 data fields each rendered or failed with a diagnostic in under 1 s.
- **Review and staging.** Review stages accepted edits in a fresh directory and stops on a stale draft (docs/mission.md).
- **Supply chain.** Releases publish from GitHub releases (python-publish.yml). Treat dependency and workflow changes as security-relevant.

### What coding agents may do freely

- Read repository files; run the test suite and make verify-personas.
- Create isolated worktrees and branches, and commit locally.
- Create detached temporary worktrees of downstream checkouts for the downstream persona.

### What requires explicit owner approval

- Pushing to master, force-pushing, merging, tagging, publishing to PyPI, or changing repository or ruleset settings.
- Changing escaping, loader trust, review staging, or a public security contract.
- Deleting or modifying backup branches, including backup/2026-12-24-plume-elbysodic-checkpoints-wip.
- Sending external messages, issues, or PRs, including vulnerability reports.
