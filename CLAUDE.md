# DJ Clip Pro

## Restyle rules (front-end only)
- NEVER modify: server/API routes, download/clip/ffmpeg/yt-dlp logic, hooks/stores/state, event handlers, fetch calls, props/types, i18n KEYS, routing, build config, dependencies.
- ALLOWED: CSS/SCSS/Tailwind classes, className/style props, stylesheet files, font loading, and purely presentational markup (wrapper div/span) that doesn't change element order, ids, names, refs, data-*/aria-* hooks, or test ids that logic uses.
- Before touching any element, grep for how logic finds it (querySelector, getElementById, classList, closest, refs, test ids). Never rename/remove those.
- If a visual goal needs an engine change: STOP and list it.
- Branch: restyle/studio-utility. One commit per prompt.
- No Ableton name/logo/imagery. Keep the footer credit text unchanged.

## Demo site rules (branch demo-site only)
Goal: a static, no-backend portfolio demo that replays recorded analyses. On this branch, these additions are allowed on top of the restyle rules, and nothing else:
- src/main.tsx: one import of src/demo/, active only when VITE_DEMO is set. The normal app must behave the same without it.
- src/demo/: new folder (mockApi.ts, set picker, RequestDemoButton). All demo code lives here; don't edit any other file in src/.
- scripts/record-analysis.ts and the recordings it writes to public/demo/<set-id>/analysis.json.
- tests/demoMockApi.test.ts: unit tests for the mock layer.
- Engine stays untouched: backend/, src/services/clientRenderer.ts, src/services/webcodecsRenderer.ts.
- The demo must work with zero backend and keep the Studio Utility look (use the tokens in src/styles/tokens.css).
