"""check_links fast path must never skip a dangerous destination."""

import pytest

from plume.diagnostics import PlumeInputError
from plume.output import check_links

BAD = [
    '<a href="javascript:alert(1)">x</a>',
    "<a href='JavaScript:alert(1)'>x</a>",
    "<a href=javascript:alert(1)>x</a>",
    '<a href=" \tjava\tscript:alert(1)">x</a>',
    '<a href="javascript&colon;alert(1)">x</a>',
    '<a href="&#106;avascript:alert(1)">x</a>',
    '<form action="data:text/html,x"></form>',
    '<button formaction="vbscript:x">x</button>',
    '<svg><a xlink:href="javascript:alert(1)"><text>x</text></a></svg>',
    '<a href = "javascript:alert(1)">x</a>',
    '<a href="/ok">a</a><a href="javascript:alert(1)">b</a>',
]

GOOD = [
    '<a href="/docs/intro">x</a>',
    '<a href="https://example.com/?a=1&b=2">x</a>',
    '<a href="#top">x</a>',
    '<a href="mailto:me@example.com">x</a>',
    '<a href="guide/page.html">x</a>',
    "<p>no links at all</p>",
    '<svg><use xlink:href="#icon"/></svg>',
]


@pytest.mark.parametrize("markup", BAD)
def test_dangerous_destinations_rejected(markup: str) -> None:
    with pytest.raises(PlumeInputError):
        check_links(markup)


@pytest.mark.parametrize("markup", GOOD)
def test_safe_destinations_pass_through(markup: str) -> None:
    assert check_links(markup) == markup
