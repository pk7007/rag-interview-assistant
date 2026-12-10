---
name: Interview Beacon
description: Calm interview screens for candidates, auditable evidence review for the panel.
colors:
  canvas: "#FAFAF9"
  surface: "#FFFFFF"
  ink: "#0F172A"
  ink-muted: "#475569"
  border: "#E2E8F0"
  border-input: "#64748B"
  focus: "#0F172A"
  accepted: "#047857"
  accepted-tint: "#ECFDF5"
  review: "#B45309"
  review-tint: "#FFFBEB"
  error: "#B91C1C"
  error-tint: "#FEF2F2"
typography:
  display:
    fontFamily: "Plus Jakarta Sans, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.01em"
  question:
    fontFamily: "Plus Jakarta Sans, system-ui, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 500
    lineHeight: 1.45
  body:
    fontFamily: "Plus Jakarta Sans, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.6
  label:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: "0.08em"
  data:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  sm: "4px"
  md: "6px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "40px"
  2xl: "64px"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.surface}"
    rounded: "{rounded.sm}"
    padding: "12px 20px"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "12px 20px"
  badge-accepted:
    backgroundColor: "{colors.accepted-tint}"
    textColor: "{colors.accepted}"
    rounded: "{rounded.sm}"
  badge-review:
    backgroundColor: "{colors.review-tint}"
    textColor: "{colors.review}"
    rounded: "{rounded.sm}"
  card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.md}"
    padding: "24px"
---

# Design System: Interview Beacon

## Overview
This is a document-grade evaluation tool, built from two style skills: **editorial-minimal** (paper, ink, hairlines, generous reading measure) and **corporate-trust** (status colours that mean exactly one thing, no decoration). It should feel like a well-set exam paper and a clear audit file, never like a flashy "AI SaaS".

The app has two visual modes, and they never mix.

| Mode | Screens | Width | Feel |
|---|---|---|---|
| **Candidate** | Open positions, Position details, Your details, Prepare, Interview, Thank-you | 720px max | Calm, one thing at a time, no evaluative colour at all |
| **Panel** | Sign-in, Sessions, Report | 1120px max | Dense, auditable, a two-column answer/rubric split |

## Colors
### Neutral
- **Canvas `#FAFAF9`** (warm stone): the page background.
- **Surface `#FFFFFF`**: cards and inputs.
- **Ink `#0F172A`**: text, primary buttons and focus rings. Contrast against the canvas is 17.1:1.
- **Muted ink `#475569`**: secondary text (7.3:1).
- **Border `#E2E8F0`**: hairlines and card edges. **Input border `#64748B`**: input and button outlines (4.8:1 against the surface; WCAG 1.4.11 needs 3:1).

### Semantic colours (Panel mode only)
- **Emerald `#047857` on `#ECFDF5`**: `accepted` (grounded score).
- **Amber `#B45309` on `#FFFBEB`**: `needs_human_review` and every flagged grounding status.
- **Crimson `#B91C1C` on `#FEF2F2`**: HTTP and network errors only. It never marks a candidate.

### Named Rules
- **Candidate mode uses no semantic colour.** Its errors use ink plus an icon and text.
- **One meaning per colour.** Emerald never decorates, and amber never means "warning, bad candidate".
- **Never colour alone.** Every badge shows its text status as well (for example `accepted`, `quote not found`).

## Typography
- **Plus Jakarta Sans** (400, 500, 600) for the UI and questions.
- **JetBrains Mono** (400, 500) for `rubric_id`, `session_id`, scores, the `<PERSON_1>`-style masking placeholders, and uppercase labels.
- Both are self-hosted with `@fontsource`, so the app makes no Google Fonts request.

### Hierarchy
- **Display:** 2rem/600, used only on candidate page headings and the Report title.
- **Question:** 1.375rem/500, line-height 1.45, at most about 65 characters per line.
- **Body:** 1rem, line-height 1.6.
- **Label:** 0.75rem mono, uppercase, letter-spacing 0.08em. Examples: `QUESTION 2 OF 5`, `RUBRIC`, `AI SCORE`.

## Layout
- **Candidate mode** is a single centred column, 720px wide, with plenty of vertical space (64px between header and question).
- **Panel mode** is 1120px wide. Each question card splits 7/5: the masked answer (reading measure) on the left, the rubric items on the right. Below 900px the split stacks into one column, with the answer first.
- Spacing uses a 4/8 grid: 4, 8, 16, 24, 40, 64.

## Elevation & Depth
- Depth comes from tonal surfaces and 1px hairlines, not shadows. Cards get a single `0 1px 2px rgba(15,23,42,0.04)` at most.
- No glass, no blur, no glow, no gradients.

## Shapes
- Corners are 4px on controls and badges, and 6px on cards. Never `rounded-2xl`, never pill-shaped buttons.
- Nested cards are not allowed: rubric items are rows separated by hairlines, not cards inside cards.

## Components
### Buttons
- **Primary:** an ink fill with white text, one per screen ("Start technical round", "Submit answer").
- **Secondary:** a white fill with the input border.
- **Disabled while a request is in flight:** the label changes to "Submitting…".

### Inputs / Fields
- Every field has a visible label above it, and hint text is linked with `aria-describedby`.
- The answer textarea has a live character count ("1,240 / 5,000"). The count turns to ink-bold near the limit, never red.

### Cards / Containers
- A white surface, a 1px border and a 6px radius. Each card holds one question: the question text, the masked answer, and the rubric rows.

### Status badges (Panel)
- Mono text, uppercase and small, with the semantic tint as background and the semantic colour as text.
- Statuses: `accepted`, `unknown rubric id`, `quote not found`, `no evidence`, `duplicate`, `missing`.

### Evidence highlight (Panel signature component)
- In the masked answer, quotes from **accepted** items are wrapped in `<mark>` with an emerald tint and an underline.
- Hovering or focusing a rubric row highlights its own quotes.
- Quotes from flagged items are listed under their row and never highlighted, because they may not exist in the answer.

### human_score input
- A number input (0–5) on every rubric row, labelled "Your score".
- Tab order runs through the rows of a card from top to bottom.
- Saving happens on blur and shows a "Saved" text status, not just a colour.

## Do's and Don'ts
### Do:
- Show the evidence before the number.
- Keep the candidate screens free of scores, rubric ids, timers and progress colours.
- Use real labels and plain sentences ("Your answer was saved.").
- Show masking placeholders such as `<PERSON_1>` in mono, so they read as redactions.

### Don't:
- Use purple or cyan gradients, neon, glassmorphism, emoji icons, or "AI sparkle" iconography.
- Use red for anything about the candidate. Crimson is only for system errors.
- Use cards inside cards, three equal feature cards, or a hero section.
- Put a score anywhere in Candidate mode.
