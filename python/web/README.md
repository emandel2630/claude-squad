# Claude Squad Web (FastAPI + Jinja2)

A Python port of the Claude Squad marketing site, originally built with Next.js 15 / React 19.
It serves a single static-style home page through FastAPI, rendering a Jinja2 template and
mounting the CSS/JS/SVG assets under `/static`.

## Layout

```
web/
├── app.py                 # FastAPI app: mounts /static, serves the home page
├── requirements.txt       # fastapi, uvicorn[standard], jinja2
├── templates/
│   ├── base.html          # <head>/metadata/fonts (from layout.tsx)
│   └── index.html         # home page markup (from page.tsx)
└── static/
    ├── css/
    │   ├── globals.css     # ported globals.css
    │   └── page.css        # page.module.css + ThemeToggle/CopyButton module CSS
    ├── js/
    │   ├── theme-toggle.js # vanilla-JS port of ThemeToggle.tsx
    │   └── copy-button.js  # vanilla-JS port of CopyButton.tsx
    ├── favicon.ico
    ├── file.svg
    ├── globe.svg
    ├── vercel.svg
    └── window.svg
```

## Install

From the `python/` directory:

```bash
pip install -r web/requirements.txt
```

## Run

From the `python/` directory (so the `web` package is importable):

```bash
uvicorn web.app:app
```

Then open http://127.0.0.1:8000/ in your browser.

Add `--reload` during development:

```bash
uvicorn web.app:app --reload
```

## Interactive behaviors

- **Theme toggle** (`theme-toggle.js`): light/dark toggle. On load it reads `localStorage["theme"]`,
  validates it is `"light"` or `"dark"`, applies `data-theme` to `<html>`, and defaults to `"light"`
  otherwise — matching the original React `useEffect`. Clicking flips the theme, persists it to
  `localStorage`, and swaps the moon/sun icon plus the aria-label/title.
- **Copy button** (`copy-button.js`): copies the snippet via `navigator.clipboard.writeText`, shows a
  checkmark for 2000ms, then reverts to the copy icon. Errors are logged via `console.error`.

## Notes

- Fonts: the original used `next/font/google` (Geist, Geist Mono). This port loads the same families
  from Google Fonts and exposes them via the `--font-geist-sans` / `--font-geist-mono` CSS variables.
- The Next.js CSS-module class-name hashing is replaced with plain class names; the rendered
  appearance is identical.
- `navigator.clipboard` requires a secure context (HTTPS or `localhost`/`127.0.0.1`).
```
