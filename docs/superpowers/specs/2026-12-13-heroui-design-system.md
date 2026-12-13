# HeroUI design-system (approved)

Date: 13/12/2026. Approach 1: raise React Aria, adopt HeroUI into the design-system first, then rewrite screens one by one.

## Goal

Screens call the same `frontend/src/design-system/*` exports they use today. Those exports are thin wrappers over HeroUI 3.2.9 (React Aria under it), not hand-rolled Tailwind controls. Tokens stay ours (steel, Literata, Be Vietnam Pro). Product invariants stay: trust label, permissions before generation, one answer path, disabled buttons stay focusable for tooltips.

## Versions

Checked on npm 13/12/2026: `@heroui/react` 3.2.9, `@heroui/styles` 3.2.9, peers `react-aria` ^3.54.0, `react-aria-components` ^1.23.0, `@internationalized/date` ^3.12.4. Tree today: `react-aria` 3.53.1, RAC 1.23.0, `@internationalized/date` 3.12.4. Change runs on HeroUI 3.2.9 + `react-aria` 3.54.0 + RAC 1.23.0.

## Design-system order

1. Install and wire `@heroui/styles` after Tailwind in `index.css`. Map our CSS variables into HeroUI’s theme vars where they collide.
2. Keep public APIs of `Button`, `Dialog`, `ConfirmDialog`, `Menu`, `Select`, `Tabs`, `Input`, `Drawer`, `Tooltip`, `Checkbox`, `Toggle`, `Radio`, `Pagination`. Implement with HeroUI (or RAC compound pieces HeroUI already uses). `buttonClass` stays for `LinkButton`.
3. Leave `Icon`, `StatusDot`, `KpiCard`, `Composer`, `tableView` for a second pass if HeroUI has no match, or thin them later.
4. `designSystem.test.tsx` stays the gate. Behaviour that the tests encode (aria-disabled while inactive, Tab trap in Dialog, Select keys) must pass.

## Screens after the foundation

One surface per change, Holistics layout first: Hỏi → Nguồn → Chỉ số → SQL → Khám phá. Each change deletes hand-rolled chrome that the design-system now owns. No AML/AQL, no second RAG, no HeroUI Pro.
