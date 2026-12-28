# Small-screen checks

Playwright checks of the layout below `lg` (1024px). They run against an instance
that is already up, with an administrator account and some data in it. They are separate from
the functional tests and are not part of CI.

```sh
cd frontend
export MOBILE_BASE_URL=https://localhost:8443 MOBILE_EMAIL=... MOBILE_PASSWORD=...
pnpm exec playwright install webkit chromium
pnpm exec playwright test -c playwright.mobile.config.ts
```

Projects: `iphone-15` (WebKit), `pixel-7`, `ipad-mini` and `desktop-1280`. These are emulated
devices, not real ones.

- `shell.mobile.ts`: navigation drawer, focus, dialogs, guided tour.
- `tables.mobile.ts`: list cards, row menu, creation form.

Filter with `--project pixel-7`.
