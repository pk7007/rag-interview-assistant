# Interview Beacon web app

React + Vite + TypeScript + Tailwind v4 + shadcn/ui. Design rules live in `../DESIGN.md`, product rules in `../PRODUCT.md`.

| Route | Who | What |
|---|---|---|
| `/` | candidate | pick role and question count, start a session |
| `/interview/:sessionId` | candidate | answer one question at a time; never shows scores |
| `/panel` | panel (token) | list of sessions |
| `/panel/:sessionId` | panel (token) | report: masked answer, highlighted evidence, rubric verdicts, human score inputs |

The dev server proxies `/api/*` to the FastAPI backend on `127.0.0.1:8000` (the `/api` prefix is stripped).
The panel token is the backend's `BEACON_PANEL_TOKEN`; the app keeps it in memory only.

From the repo root (or `make <target>`):

```
python tasks.py ui-install   # npm ci
python tasks.py run          # backend, in one terminal
python tasks.py ui-dev       # http://127.0.0.1:5173, in another
python tasks.py ui-test      # vitest
python tasks.py ui-build     # tsc --noEmit + vite build
python tasks.py ui-check     # impeccable detect + copy-lint on every rendered screen
```
