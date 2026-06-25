---
target: SWAP landing — hierarchy
total_score: 32
p0_count: 1
p1_count: 1
timestamp: 2026-06-25T17-01-57Z
slug: frontend-landing-src-app-vue
---
# Impeccable critique — SWAP landing (frontend-landing/src/App.vue)

Focus: visual hierarchy across sections; why the green Points block reads weakest.

## Design Health Score (Nielsen, landing-weighted)

| # | Heuristic | Score | Key issue |
|---|-----------|-------|-----------|
| 1 | Visibility of system status | 3 | n/a-ish; reveal + accordion give feedback |
| 2 | Match system / real world | 4 | Human copy, no jargon, banking-app analogy lands |
| 3 | User control & freedom | 3 | Accordion + smooth anchors; marquee can't pause |
| 4 | Consistency & standards | 3 | Points opts out of MarkerText, hardcodes #f1c2a3 ×4 |
| 5 | Error prevention | 3 | n/a-ish; Install preempts "is this a virus" |
| 6 | Recognition over recall | 4 | Everything visible, no memory burden |
| 7 | Flexibility & efficiency | 3 | Sticky mobile dock + multiple CTAs |
| 8 | Aesthetic & minimalist | 2 | Points dilutes the core message into a text wall; uneven page hierarchy |
| 9 | Error recovery | 3 | n/a-ish; FAQ + Xiaomi note cover realistic failure |
| 10 | Help & documentation | 4 | FAQ is genuinely good |
| **Total** | | **32/40** | **Good — one clear soft spot (Points + cross-page rhythm)** |

## Anti-Patterns Verdict

**LLM review:** Not AI-slop overall — cool-green paper (deliberately not cream), terracotta fill-only, Unbounded reserved for big statements, marquee, swipe-card tilt, marker underline = authored. EXCEPTION: the **Points block is indistinguishable from a generated default** — left intro (eyebrow→h2→lead) / right hairline-divided text list, the single most common AI section layout, and it's the product core.

**Deterministic scan:** `detect.mjs` on components + App.vue = `[]` (clean). No side-stripes, gradient text, eyebrow-on-every-section, or markup tells. The Points weakness is compositional, not a flagged markup pattern — the detector and the design review agree the issue is hierarchy/figure-ground, not a banned token.

## Overall Impression
Strong open (Hero), strong end (CTA+Footer), one structurally weak block — and it's the product core. Points is weak for a precise reason: **all ground, no figure** — it cloned Safety's rounded frame but not Safety's photo mass / floating plane / focal anchor. Biggest opportunity: give Points its own non-text figure.

## What's Working
- **Hero / CTA / Footer** carry real identity (WebGL morph + wordmark; mega uppercase; giant SWAPSWAP). Page ends on a high (good peak-end recall).
- **Safety** is the reference standard: photo mass + floating `--surface` plaque (two depth planes) + terracotta chip anchor + contained frame.
- **Copy + FAQ** speak the user's language; objections answered plainly.

## Priority Issues
- **[P0] Points has no visual anchor; the product core is the page's energy valley.** Peak-end inversion — the in-flow peak landed on Safety (a feature), not Points (the thesis). Fix: floating in-app "wallet/balance" card as the figure (rhymes with Safety's plaque), mega balance number, animated give⇄take ledger reusing tag--give/tag--take chips; invert column weights so the card is the figure on the green ground.
- **[P1] The four "rules" are an unscannable green-on-green text wall.** Hairlines at #fff 16% barely separate; inline `<b>term</b> + sentence` at uniform --step-1 = no hierarchy. Fix: convert to Safety's dt/dd (bold peach term on its own line, muted body below), strengthen dividers to ~24% white, or fold into the wallet card as captions.
- **[P2] Points opts out of the MarkerText system and hardcodes #f1c2a3 ×4.** Consistency (H4) — product-core block looks authored by a different hand. Fix: tokenize the peach (--on-deep-accent) and route emphasis through MarkerText (deep-bg variant).
- **[P3] Install's terracotta stepper risks reading as a third peak.** Four --shadow-accent circles + gradient line is a lot of accent for a "rest." Fix: shrink/desaturate so it stays clearly quieter than the two slabs.
- **[P3] Eyebrow #e9b694 on --primary-deep = 4.09:1 — minor AA miss on small text.** (Peach #f1c2a3 = 4.59:1, OK for the large number.) Fix during Points rework: bump small text toward --on-deep, reserve peach for large display.

## Emotional journey
PEAK(hero) → rise(steps) → **VALLEY(points)** → PEAK(safety) → rest(install) → rest(faq) → PEAK-END(cta) → coda(footer). The sag lands on the product core, steepened by sitting right before the most-crafted block.

Target rhythm: PEAK(hero) → rise(steps) → **CO-PEAK diptych (points + safety)** → rests(install, faq on bare paper) → PEAK-END(cta) → coda(footer).

## Persona red flags
- **Jordan (first-timer):** bounces off the green text wall before grasping "give to get"; lone `9` is decoration without an anchor. Animated wallet ledger is the fix — sees it in one glance.
- **Casey (mobile):** Points collapses to a tall low-contrast green text scroll with nothing to anchor the thumb; high abandon at the core block. Sticky dock CTA is the safety net (keep it).
- **Riley (stress):** peach/eyebrow contrast borderline (eyebrow fails AA); reduced-motion handled well elsewhere (new wallet animation must add its own guard); marquee can't pause (minor WCAG 2.2.2).

## Page hierarchy plan
Hero = PRIMARY PEAK. Steps = rising/secondary (keep lighter, no photo). Points + Safety = CO-PRIMARY diptych (upgrade Points to match). Install + FAQ = SUPPORTING rests on bare --bg (their quietness is what makes the peaks read). CTA = PEAK-END. Footer = coda.

## Minor + questions
- Steps' ghost numbers prove the team can do anchors — Points just didn't get one. tag--give/take chips are perfect raw material for a wallet ledger.
- Q: blur the copy + mute the page — which block looks most important? Today it's Safety/CTA, never Points. The most important idea must be the most important shape.
- Q: the app's central screen IS the points wallet — why is no frame of it on the landing? The fix doubles as the bridge to the app's design language.
