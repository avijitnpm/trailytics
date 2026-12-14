"""HTML branding injector for the Trailytics UI Gateway."""

from __future__ import annotations

import re

_TITLE_RE = re.compile(r"<title\b[^>]*>.*?</title>", re.IGNORECASE | re.DOTALL)
_FAVICON_RE = re.compile(
    r"<link\b[^>]*\brel\s*=\s*[\"'][^\"']*\bicon\b[^\"']*[\"'][^>]*>",
    re.IGNORECASE,
)
_HEAD_CLOSE_RE = re.compile(r"</head>", re.IGNORECASE)

_BRANDED_TITLE = "<title>Trailytics | AI Observability &amp; Evaluations</title>"
_BRANDED_FAVICON = (
    '<link rel="icon" type="image/svg+xml" href="/_trailytics/trailytics-logo.svg" />'
)
_BRANDED_ASSETS = (
    '<link rel="stylesheet" href="/_trailytics/trailytics-theme.css" />\n'
    '<script src="/_trailytics/trailytics-brand.js" defer></script>'
)


def inject_branding(html: str) -> str:
    """Rewrite page title/favicon and inject Trailytics CSS and DOM rebranding assets."""
    if not html:
        return html

    if _TITLE_RE.search(html):
        updated = _TITLE_RE.sub(_BRANDED_TITLE, html, count=1)
    else:
        updated = html

    favicon_injected = False
    if _FAVICON_RE.search(updated):
        updated = _FAVICON_RE.sub(_BRANDED_FAVICON, updated, count=1)
        favicon_injected = True

    head_snippet = _BRANDED_ASSETS if favicon_injected else f"{_BRANDED_FAVICON}\n{_BRANDED_ASSETS}"
    if not _TITLE_RE.search(updated):
        head_snippet = f"{_BRANDED_TITLE}\n{head_snippet}"

    if _HEAD_CLOSE_RE.search(updated):
        updated = _HEAD_CLOSE_RE.sub(f"{head_snippet}\n</head>", updated, count=1)
    else:
        updated = f"{head_snippet}\n{updated}"

    return updated
