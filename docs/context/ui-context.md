# UI Context

## Theme

Light only. A minimal, professional product page: white background, one soft grey band for alternating sections, a single teal accent for actions and highlights. The page explains the product to a non-technical visitor (what it does, how, how well) and offers one small upload demo. No architecture or backend detail on the page; that lives in the README and `/docs`.

## Colors

All colors are CSS custom properties in `:root` of `app/static/index.html`. Use the tokens, not new hex values. (Inline SVG icons repeat `#0e7c6b` as their stroke because they sit outside CSS; keep them equal to `--accent`.)

| Role            | CSS Variable    | Value     |
| --------------- | --------------- | --------- |
| Page background | `--bg`          | `#ffffff` |
| Surface (band, table head) | `--bg-soft` | `#f6f8f9` |
| Primary text    | `--ink`         | `#0f1f24` |
| Secondary text  | `--ink-2`       | `#4a5b61` |
| Muted text      | `--ink-3`       | `#7b8a8f` |
| Primary accent  | `--accent`      | `#0e7c6b` |
| Accent tint     | `--accent-soft` | `#e6f3f0` |
| Text on accent  | `--accent-ink`  | `#ffffff` |
| Border          | `--line`        | `#e3e8ea` |
| Error           | `--danger`      | `#b42318` |

## Typography

| Role      | Font | Variable |
| --------- | ---- | -------- |
| UI text   | System stack: `-apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif`; no web fonts | set on `body` |
| Code/mono | `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` | `--mono` |

Numbers in tables and stats use `font-variant-numeric: tabular-nums`. Amounts are formatted `en-IN` with 2 decimals.

## Border Radius

| Context           | Value |
| ----------------- | ----- |
| Buttons           | 10px |
| Cards / panels / drop zone | 12px (`--radius`) |
| Pills, step numbers | fully round |

## Component Library

Plain HTML, CSS and vanilla JavaScript in one self-contained file, `app/static/index.html`, served by `GET /` in `app/main.py`. No build step, framework or CDN. Reusable classes: `.btn` (`.btn-primary`, `.btn-ghost`), `.card`, `.pill`, `.eyebrow`, `table` with `.num` cells, `.status` (`.err`) with `.spinner`. The demo posts to `/extract-from-file` and renders `FinalResponse` as one table per page, plus raw JSON in a `<details>`. All model output is escaped before insertion. The review page (M5) will use Jinja2 + HTMX with these same tokens.

## Layout Patterns

- Navbar: sticky top bar, 64px, bottom border, translucent white.
- Hero: two columns (text + before/after illustration of a bill becoming a table); one column under 860px.
- Sections: 80px vertical padding, max width 1080px, alternating white and `--bg-soft` bands.
- Grids: 3 step cards, 2×2 features, 4 stat cards (2 columns on mobile).
- Demo: dashed drop zone, primary button with a timing note, status line, result card (summary row, per-page tables, raw JSON).
- Footer: one line, API docs and GitHub links.

## Icons

Inline SVG, stroke-based (Feather style), stroke width 1.8–2.4, accent colored, 16–28px. Feature icons sit in a 36px rounded square on `--accent-soft`.
