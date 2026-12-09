# Third-party design skills

These were installed on 2026-12-09 for Phase 2b. Every file was read before it was installed. Nothing here overrides CLAUDE.md.

| Skill folder(s) | Source | Commit | License | What was installed |
|---|---|---|---|---|
| `impeccable/` and `../agents/impeccable-*.md` | github.com/pbakaus/impeccable (npm `impeccable@4.13.1`) | b74e394 | Apache-2.0 | Installed with `npx impeccable@4.13.1 install --project --providers=claude --yes`. Its hooks are in `.claude/settings.local.json`, which is not committed. The `detect` engine is a checksum-verified binary in `~/.impeccable/bin/`. |
| `design-taste/`, `editorial-minimal/`, `corporate-trust/`, `taste-accessibility/`, `taste-ux-copy/`, `taste-typography/`, `taste-color/`, `taste-design-review/` | github.com/madebymustafa/design-taste | c4a6bff | MIT | The `SKILL.md` files, unchanged. |
| `taste-skill/` | github.com/Leonxlnx/taste-skill | 952435f | MIT | `SKILL.md` (frontmatter Stop hook removed and a scope note added), `references/copy*.md` and `scripts/copy-lint.mjs`. |

**Not installed from taste-skill:** `gate.mjs`, `consistency.mjs` and the asset kit. They are built for marketing landing pages, register a blocking Stop hook, and drive headless Chrome.

Our own design decisions live in `DESIGN.md` and `PRODUCT.md` in the repo root. Where a skill disagrees with them, those files win.
