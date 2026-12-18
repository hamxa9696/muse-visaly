# UI libraries evaluated (2026-12-18)

Three repositories were checked for improving Visaly's UI. None was
installed into the app in Bit 69. Reasons, per repo:

## Astryx — meta/astryx — not installed

Meta's open-source design system (MIT, beta 0.7.x, React 19 + StyleX,
150+ components). Installing means a second design system beside
Tailwind 4 + motion + lucide: global CSS reset and layers fighting
Visaly's styles, a theme provider, `@stylexjs/stylex` peer, ~39.8 MB
core package + ~27 MB CLI, `postinstall` scripts in core and CLI, and
a CLI `init` that rewrites `AGENTS.md`/`CLAUDE.md`. Beta churn (daily
commits, 947 open issues at check time). That replaces identity and
adds bloat for capability Visaly does not need. Token scales may be
read and hand-ported into Visaly's Tailwind theme if ever wanted;
do not import its packages for a few CSS variables.

## Hairline — lucasmarkes/hairline — safe candidate, not yet integrated

33 isometric SVG line figures (MIT, `@lucasmarkes/hairline` 0.5.1,
zero dependencies, no install scripts, tree-shakeable, one figure
budgeted by the author at ≤6.4 kB). This is the one safe install:
pin exactly `0.5.1`, import a single figure (e.g. `Plug` for pairing,
`Format` for profile), bounded container, `--hairline-plate` set to
the exact background, low `intensity`, no autoplay. Not integrated
in Bit 69 because onboarding must stay sleek with still pictures that
never change while being read; a pointer-reactive figure would add
bulk and distraction mid-setup. Revisit for a welcome/dashboard
moment, verifying bundle size in the build output first.

## Unslop — heydamir/unslop — principles borrowed, not a dependency

An agent skill (Markdown instructions, CC BY 4.0), not a UI library;
installing it adds nothing to the app bundle. Its polish-mode
principles are applied in Bit 69 and should guide future UI work:
quiet chrome with richness in one or two moments, 4px spacing grid,
one accent used rarely, hairline borders, one lucide size/stroke,
plain copy (no hype, sentence case), audit before editing, and
beautify the existing identity rather than proposing a new one.
If any of its text is ever copied or adapted into Visaly docs,
credit Damir Sokolovsky (@heydamir), link github.com/heydamir/unslop
and the CC BY 4.0 licence, and note changes.
