# Control Plane Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Independent subsystems are delegated using superpowers:dispatching-parallel-agents.

**Goal:** Add routing presets, per-user/group policies, a complete WebUI and Telegram management.

**Architecture:** Separate loopback Python API reuses the existing Bash manager through a JSON dialog bridge. A subscription gateway personalizes existing subscription URLs. React/shadcn serves the browser and the Telegram bot uses the same authenticated API.

**Tech Stack:** Python 3.10+, FastAPI, uvicorn, SQLite, PyYAML, React, TypeScript, Vite, shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-11-28-control-plane-design.md`

## Global Constraints

- Preserve existing Docker changes, saved subscription URLs and TUI operations.
- Service uses a separate random URL path on the existing domain and loopback listener.
- iOS supports destination rules. Android app bypass uses documented client capabilities.
- all-vpn requires two confirmations enforced by the service.
- Telegram commands restricted to configured private-chat user IDs.

## Review Focus

- Old installations lacking service config keep working.
- Subscription routing never drops proxy nodes, metadata or private-network bypass.
- Concurrent writes and retry of a dialog answer preserve coherent state.
- Unauthenticated, cross-origin and traversal requests cannot execute operations.
- Child-process failures and cancelled sessions release the operation lock.

## Task 1 — Python API and subscription policies

Files `controlplane/xrserver`, `controlplane/requirements.txt`, `tests/test_controlplane.py`.

- [x] Write and run failing tests for inheritance, bypass adapters and authentication.
- [x] Implement policy/catalog persistence, auth, session processes, subscription transforms and API.
- [x] Run backend tests.

API is relative to the configured secret base path. `GET api/catalog`, `GET api/overview`, `GET api/entities`; `GET/PUT api/policies?scope=global|group|user&target=...`; `POST api/auth/login {password}`, `GET api/auth/session`, `POST api/auth/logout`. Login/session returns `{csrf}`. Cookie requests send `X-CSRF-Token`. Local bot uses `Authorization: Bearer <machine_token>`.

Sessions `POST api/sessions {section}`, `GET api/sessions/{id}`, `POST api/sessions/{id}/answer {dialog_id,rc,value}`, `DELETE api/sessions/{id}`. Response `{id,state,dialog,output}`. Dialog `{id,cmd,title,text,items,...}` matches existing ui_call JSON. `items` uses flat menu pairs or check/radio triples. The manager writes request.json atomically, bridge waits for response.json matching dialog id. Noninteractive progress dialogs never wait. Allowed sections include manager, users, groups, inbounds, routing, web, nodes, settings, service, version, remove, diag, pdf, info, status, docker, bbr. One mutating session at a time.

Policy `{preset,services:[],direct_services:[],...}`. Catalog describes presets, services and clients. PUT all-vpn additionally requires `{confirm_all:true,confirm_phrase:"ВЕСЬ ТРАФИК"}`.

## Task 2 — React/shadcn WebUI

Files `webui/` only.

- [x] Scaffold and obtain real shadcn components through its registry/MCP.
- [x] Implement login, overview, routing inheritance/presets/constructor, entity selection, and every dialog kind.
- [x] Build and inspect responsive layouts and actual API interactions.

Use relative API URLs under browser base path, so runtime random paths need no build. Session errors and completion must be shown. Render markup as styled text without HTML injection. Sidebar sections open matching sessions. Settings include bot configuration via server-local installer.

## Task 3 — Telegram controller

Files `telegrambot/` only, with focused tests.

- [x] Test admin/chat restrictions, stale callbacks and dialog response mapping.
- [x] Implement long polling using stdlib, API client with Bearer machine token, section selection and all dialogs.
- [x] Document env setup and run tests.

Environment `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_IDS`, `XR_CONTROL_URL`, `XR_CONTROL_TOKEN`. No bot connections during development. Config paths protected by installer.

## Task 4 — Existing Bash integration and deployment

Files `3x-ui_reverse_install.sh`, `controlplane/xrserver/bridge.py`, deployment script and README.

- [x] Exercise bridge round-trip and cancellation before integration.
- [x] Add remote UI transport, session entry points and file-edit dialogs.
- [x] Add controlplane install/update/status and Telegram setup menu, service units, state persistence and rollback of reverse-proxy changes.
- [x] Proxy existing subscription paths through gateway when installed, preserving paths and raw upstream access on loopback.
- [x] Install complete source/build assets from local checkout or pinned repository archive for curl entry point.
- [x] Verify syntax, backend/bot tests, frontend build and clean diff.

## Execution decisions

User explicitly requested implementation of the proposed architecture. Continue implementation within that authorization, without another planning approval. Independent components use the dispatching-parallel-agents skill. Keep changes in this supplied workspace, preserving its existing uncommitted Docker work.

## Verification record

- Python behavioral suite passed with 75 tests and 3 subtests. One warning comes from the upstream Starlette/httpx test adapter deprecation.
- Frontend TypeScript/Vite production build passed and 7 utility tests passed.
- Production-bundle browser scenarios passed for random paths, auth/CSRF, scopes, confirmations, native dialogs, progress, cancellation, PDF delivery and widths 1440/768/390.
- Production WebUI was also exercised against the real FastAPI service with an isolated panel snapshot. Login, CSRF and group policy persistence passed.
- Bash syntax, embedded Python compilation, both proxy generators and filesystem rollback passed.
- New work remains local. Deployment on a real Ubuntu/Debian VPS and device-level verification on iOS/Android require the corresponding environments. Telegram was tested offline and requires the user's bot token at setup.