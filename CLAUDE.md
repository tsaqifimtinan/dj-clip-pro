# DJ Clip Pro

## Restyle rules (front-end only)
- NEVER modify: server/API routes, download/clip/ffmpeg/yt-dlp logic, hooks/stores/state, event handlers, fetch calls, props/types, i18n KEYS, routing, build config, dependencies.
- ALLOWED: CSS/SCSS/Tailwind classes, className/style props, stylesheet files, font loading, and purely presentational markup (wrapper div/span) that doesn't change element order, ids, names, refs, data-*/aria-* hooks, or test ids that logic uses.
- Before touching any element, grep for how logic finds it (querySelector, getElementById, classList, closest, refs, test ids). Never rename/remove those.
- If a visual goal needs an engine change: STOP and list it.
- Branch: restyle/studio-utility. One commit per prompt.
- No Ableton name/logo/imagery. Keep the footer credit text unchanged.