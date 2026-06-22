"""Tests for the FastAPI + Jinja2 port of the Claude Squad marketing site.

These tests assert that the ported FastAPI app (``web/app.py`` + ``web/templates``)
faithfully reproduces the original Next.js page at
``web/src/app/page.tsx`` (and ``layout.tsx``):

* ``GET /`` returns 200 with HTML.
* All marketing copy / titles from the original page survive the port.
* The install commands appear verbatim.
* The theme-toggle and copy-button interactive elements (ported from the
  ``ThemeToggle`` / ``CopyButton`` React components to vanilla JS) are present.
* Every static CSS/JS/asset route resolves with 200.
"""

import re

import pytest
from fastapi.testclient import TestClient

from web.app import app

client = TestClient(app)


@pytest.fixture(scope="module")
def home_html() -> str:
    """The rendered HTML of the home page (GET /)."""
    response = client.get("/")
    assert response.status_code == 200
    return response.text


# ---------------------------------------------------------------------------
# Basic response
# ---------------------------------------------------------------------------

def test_home_returns_200_html():
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert response.text.strip().lower().startswith("<!doctype html>")


# ---------------------------------------------------------------------------
# Marketing copy / titles (compared against page.tsx + layout.tsx)
# ---------------------------------------------------------------------------

# The exact human-readable strings rendered by the original React page/layout.
# If any of these go missing, marketing copy was dropped in the port.
MARKETING_COPY = [
    # Page title from layout.tsx metadata.title
    "Claude Squad - Manage Multiple AI Code Assistants",
    # Header
    "claude squad",
    "GitHub",
    "Docs",
    # Tagline (page.tsx)
    "Manage multiple AI agents like",
    "Claude Code",
    "Codex",
    "Aider",
    "10x",
    "your productivity",
    # Installation section
    "Installation",
    "Via Homebrew",
    "Via Shell Script",
    "Prerequisites: tmux, gh (GitHub CLI)",
    # Features section
    "Why use Claude Squad?",
    "Supervise multiple agents in one UI",
    "Isolate tasks in git workspaces",
    "Review work before shipping",
    # Footer
    "Claude Squad",
    "GNU AGPL v3.0",
]


@pytest.mark.parametrize("copy", MARKETING_COPY)
def test_marketing_copy_present(home_html, copy):
    assert copy in home_html, f"Missing marketing copy from original page: {copy!r}"


def test_page_title_present(home_html):
    match = re.search(r"<title>(.*?)</title>", home_html, re.DOTALL)
    assert match, "No <title> element rendered"
    assert match.group(1).strip() == "Claude Squad - Manage Multiple AI Code Assistants"


def test_install_commands_present(home_html):
    # Verbatim install command text from page.tsx (CopyButton textToCopy + <code>).
    assert "brew install claude-squad" in home_html
    assert (
        "curl -fsSL https://raw.githubusercontent.com/smtg-ai/claude-squad/main/install.sh | bash"
        in home_html
    )


def test_footer_year_rendered(home_html):
    # layout/page.tsx renders `new Date().getFullYear()`; the port injects current_year.
    # The footer should contain a 4-digit year, not the literal Jinja placeholder.
    assert "{{ current_year }}" not in home_html
    assert re.search(r"&copy;\s*\d{4}\s*Claude Squad", home_html), (
        "Footer copyright with rendered year not found"
    )


def test_no_marketing_copy_dropped_against_original():
    """Cross-check: every literal string-quoted text node in page.tsx that is
    user-visible marketing copy is present in the rendered HTML."""
    # These are the visible text nodes authored in page.tsx. Kept explicit so the
    # test fails loudly if the React source and the port drift apart.
    original_text_nodes = [
        "claude squad",
        "GitHub",
        "Docs",
        "Manage multiple AI agents like",
        "Claude Code",
        "Codex",
        "Aider",
        "10x",
        "your productivity",
        "Installation",
        "Via Homebrew",
        "brew install claude-squad",
        "Via Shell Script",
        "Prerequisites: tmux, gh (GitHub CLI)",
        "Why use Claude Squad?",
        "Supervise multiple agents in one UI",
        "Isolate tasks in git workspaces",
        "Review work before shipping",
        "Claude Squad. Licensed under",
        "GNU AGPL v3.0",
    ]
    response = client.get("/")
    html = response.text
    missing = [t for t in original_text_nodes if t not in html]
    assert not missing, f"Marketing copy dropped in port: {missing}"


def test_outbound_links_preserved(home_html):
    for href in [
        "https://github.com/smtg-ai/claude-squad",
        "https://github.com/smtg-ai/claude-squad#readme",
        "https://github.com/smtg-ai/claude-squad/blob/main/LICENSE.md",
    ]:
        assert href in home_html, f"Missing link from original page: {href}"


def test_demo_video_preserved(home_html):
    # The demo video <video src> from page.tsx must survive the port.
    assert (
        "https://github.com/user-attachments/assets/aef18253-e58f-4525-9032-f5a3d66c975a"
        in home_html
    )
    assert "<video" in home_html


# ---------------------------------------------------------------------------
# Interactive elements: theme toggle + copy buttons
# ---------------------------------------------------------------------------

def test_theme_toggle_element_present(home_html):
    # Ported from ThemeToggle.tsx -> a <button id="theme-toggle">.
    assert 'id="theme-toggle"' in home_html
    assert 'class="themeToggle"' in home_html
    # Accessibility markup preserved from the React component.
    assert 'aria-label="Switch to dark mode"' in home_html
    # The behavior is wired up via the ported vanilla JS.
    assert "js/theme-toggle.js" in home_html


def test_copy_button_elements_present(home_html):
    # Ported from CopyButton.tsx -> <button class="copyButton" data-copy-text=...>.
    assert 'class="copyButton"' in home_html
    assert 'aria-label="Copy to clipboard"' in home_html
    # Both copy buttons carry the exact command they copy.
    assert 'data-copy-text="brew install claude-squad"' in home_html
    assert (
        'data-copy-text="curl -fsSL '
        "https://raw.githubusercontent.com/smtg-ai/claude-squad/main/install.sh | bash\""
        in home_html
    )
    # There must be one copy button per install command (two total).
    assert home_html.count('class="copyButton"') == 2
    assert "js/copy-button.js" in home_html


# ---------------------------------------------------------------------------
# Static asset routes
# ---------------------------------------------------------------------------

STATIC_ROUTES = [
    "/static/css/globals.css",
    "/static/css/page.css",
    "/static/js/theme-toggle.js",
    "/static/js/copy-button.js",
    "/static/favicon.ico",
    "/static/file.svg",
    "/static/globe.svg",
    "/static/window.svg",
    "/static/vercel.svg",
]


@pytest.mark.parametrize("route", STATIC_ROUTES)
def test_static_routes_resolve(route):
    response = client.get(route)
    assert response.status_code == 200, f"Static route did not resolve: {route}"
    assert len(response.content) > 0, f"Static asset is empty: {route}"


def test_referenced_static_assets_resolve(home_html):
    """Every CSS/JS/icon the page references should be a live 200 route.

    ``url_for`` renders absolute URLs (e.g. ``http://testserver/static/...``),
    so match the ``/static/...`` path portion regardless of any scheme/host.
    """
    referenced = re.findall(r'(?:href|src)="(?:https?://[^/"]+)?(/static/[^"]+)"', home_html)
    assert referenced, "Expected the page to reference at least one /static asset"
    for asset in sorted(set(referenced)):
        assert client.get(asset).status_code == 200, f"Broken static reference: {asset}"


def test_css_and_js_content_types():
    css = client.get("/static/css/page.css")
    assert "css" in css.headers["content-type"]
    js = client.get("/static/js/theme-toggle.js")
    assert "javascript" in js.headers["content-type"]
