# HeroUI design-system Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace hand-rolled design-system controls with HeroUI 3.2.9 wrappers while keeping the same public APIs and passing `designSystem.test.tsx`.

**Architecture:** Bump `react-aria` to 3.54.0, add `@heroui/react` + `@heroui/styles`, import styles in `index.css`, then rewrite one wrapper at a time (Button → Dialog/ConfirmDialog → Menu → Select → Tabs → Input/Field). Screens keep importing from `design-system/*`.

**Tech Stack:** React 19, Tailwind 4, HeroUI 3.2.9, react-aria 3.54.0, react-aria-components 1.23.0, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-13-heroui-design-system.md`

## Global Constraints

- Keep `kind` / `size` / `loading` / `icon` on Button; map to HeroUI `variant` / `size` / `isPending`.
- Disabled controls stay focusable (`aria-disabled`, not native `disabled`) so tooltips still work.
- Our tokens in `tokens.css` win over HeroUI defaults for color and radius.
- Do not install HeroUI Pro. Do not commit unless the user asks.
- `make frontend` / `npx vitest run src/design-system` from `frontend/`.

## Review Focus

- Peer resolution after the bump (lockfile).
- Focus ring and steel primary still match tokens.
- Dialog Esc / scrim / submit Enter.
- Select keyboard behaviour unchanged.
- No second import of a competing UI kit in screens.

## Task 1: Install HeroUI and raise react-aria

**Files:** `frontend/package.json`, `frontend/package-lock.json` (or yarn/pnpm lock if present), `frontend/src/index.css`

- [x] In `frontend/`, install `@heroui/react@3.2.9` `@heroui/styles@3.2.9` and set `react-aria` to `3.54.0` (keep RAC `1.23.0`, `@internationalized/date` `3.12.4`).
- [x] Add `@import "@heroui/styles";` in `index.css` immediately after `@import "tailwindcss";`, before tokens.
- [x] Run `npx vitest run src/design-system/designSystem.test.tsx` — expect existing tests still green (wrappers unchanged yet).

## Task 2: Button on HeroUI

**Files:** `frontend/src/design-system/Button.tsx`, `frontend/src/design-system/designSystem.test.tsx` (only if a HeroUI behaviour forces a test tweak that still matches the spec)

- [x] Rewrite `Button` to render `@heroui/react` `Button`, mapping `kind` → `variant` (`primary|secondary|ghost|danger`), `size` md/sm → md/sm, `loading` → `isPending`.
- [x] Keep `buttonClass` for `LinkButton` (can compose HeroUI `buttonVariants` if exported, else keep token classes).
- [x] Preserve focusable inactive: `aria-disabled` + swallow click while loading/disabled.
- [x] Run Button tests in `designSystem.test.tsx`.

## Task 3: Dialog and ConfirmDialog on HeroUI

**Files:** `frontend/src/design-system/Dialog.tsx`, `frontend/src/design-system/ConfirmDialog.tsx`

- [x] Replace RAC `ModalOverlay`/`Modal`/`Dialog` with HeroUI Modal/Dialog equivalents while keeping the same props (`open`, `onClose`, `title`, `footer`, `onSubmit`, sizes sm/md/lg).
- [x] Keep ConfirmDialog’s danger primary and the product copy.
- [x] Run Dialog / ConfirmDialog tests.

## Task 4: Menu, Select, Tabs

**Files:** `frontend/src/design-system/Menu.tsx`, `Select.tsx`, `Tabs.tsx`

- [x] Ruling: keep Menu/Tabs/Select on RAC 1.23 — HeroUI Tabs needs `getAnimations` (jsdom), Dropdown lacks a separator with `role=separator`. Documented in file headers.
- [x] Run the Menu, Select, Tabs sections of `designSystem.test.tsx`.

## Task 5: Input, Field, Checkbox, Toggle, Tooltip (as HeroUI covers)

**Files:** matching files under `frontend/src/design-system/`

- [ ] Deferred to the next design-system pass after the first screen rewrite; Button/Dialog already cut the longest hand-rolled path.
- [x] Run full `npx vitest run src/design-system`.

## Task 6: Doc the foundation, then stop for screens

**Files:** `docs/v3/11-asker-big-update.md` §6 or a short note in the HeroUI spec

- [x] Record versions in use and that screens still go through `design-system`.
- [x] Do not start Hỏi/Nguồn rewrites in this plan; next plan owns screen passes.
