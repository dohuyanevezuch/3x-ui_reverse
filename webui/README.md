# WebUI

Russian administrator console built with React, TypeScript, Vite and official shadcn/ui registry components. Manrope fonts are self-hosted, including Cyrillic. No external font or CDN requests are required at runtime.

```sh
npm ci
npm test
npm run build
```

The deployment consumes the checked-in `dist/` directory; Node is required only for development. Vite uses `base: './'` and API requests use the current runtime path, so the installer can select a random path without rebuilding the bundle.

The API supplies all production data. Cookie authentication and the CSRF token from `api/auth/session` protect mutations. Every existing manager operation is available through the shared native-dialog transport. Closing an operation stops its session; “Назад” answers the current dialog with return code 1.

`npm run test:browser` serves the production bundle under a temporary random path with an isolated fixture API. It verifies login, CSRF, policy scopes, custom services, confirmations, dialog round trips and responsive layouts. Screenshots are written to ignored `.qa/`. It uses the installed Microsoft Edge on Windows; set `PLAYWRIGHT_EXECUTABLE_PATH` to use another Chromium executable.

The official shadcn MCP registry was queried through `scripts/shadcn-mcp.mjs`; no machine MCP settings are changed by this project.
