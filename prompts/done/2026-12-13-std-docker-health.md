---
name: 2026-12-13-std-docker-health
status: completed
created: 2026-12-13
model: sonnet
completed: 2026-12-13
result: docker_health sent to STD v0.14.0+ behind the meta gate; health_status events normalized (per-transition, no dedupe); 170 tests, lint and compose green
---

# Task: Send the container's Docker healthcheck status to STD (`docker_health`)

Target release: **notifier 0.8.0**. It's a minor, because it adds a feature.

**Don't start until STD has released API revision 9.** That's the STD release that
advertises the feature **`docker_health`** in `GET /api/v1/meta`. STD's validator rejects
unknown keys, so the notifier must not lead (ordering rule, CLAUDE.md → Cross-Repo
Coordination). Tracking issue: STD GitHub #102.

STD's Container check today is ok when a container is `running` and the report is fresh. A
running container whose Docker `HEALTHCHECK` says `unhealthy` still shows Up. That's a
blind spot for sidecars with no reachable port: Postgres, Redis, Gotenberg, Tika. STD now
fails the Container check on `unhealthy`. This task makes the notifier report it.

## The wire shape (owned by STD; see its `docs/register-api.md`)

- `docker_health`: one of `"starting"`, `"healthy"`, `"unhealthy"`, `"none"`.
- `"none"` means the image or container has no healthcheck (`State.Health` is absent).
  Send `"none"` explicitly. **Don't** send null for it: STD treats absent or null as "not
  reported" and keeps its previous value.
- Send the field only when STD advertises `docker_health`. With an older STD, omit the key
  entirely.

Status as of 2026-12-13: built in STD on `dev` (commit `7656fe2`), **not yet released**.
STD accepts exactly the four values above. Anything else is a 400. A register that changes
`docker_health` re-runs the Container check within about 5 s.

Before coding, confirm this against STD's current `docs/register-api.md` and `schemas.py`
(`~/projects/service-tracker-dashboard`). STD owns the contract. If they differ, follow STD,
and note it in the report.

## Before you start

- Read `CLAUDE.md`: the Definition of Done, the Cross-Repo Coordination rules and the
  Notifier Module Conventions.
- Read the precedent, `prompts/done/2026-11-22-std-network-details-and-label-hardening.md`:
  the per-feature `/api/v1/meta` gate, `FEATURES`, `_UNSUPPORTED_HINT` and the
  `*_supported` state.
- Code:
  - `main.py`: `WATCHED_DOCKER_ACTIONS`, `NOTIFIER_TRIGGERS`, the event loop around line
    377, and the `base_kwargs` around line 205;
  - `notifiers/service_tracker_dashboard.py`: the feature gate and the payload build.

## Working tree check

Run `git status --porcelain` and cross-reference the files you'll touch. If any have
uncommitted changes, list them and stop. This file is exempt.

## What to do

1. **Read the status:**
   - `container.attrs["State"].get("Health", {}).get("Status")` → `starting`, `healthy` or
     `unhealthy`.
   - No `Health` key → `"none"`.
   - Any other value → treat as `"none"` and log once at debug.
   - Pass it through `base_kwargs`, the same way as `docker_status`.
2. **Gate it:**
   - Add `docker_health` to `FEATURES`, with an `_UNSUPPORTED_HINT` naming the STD release
     (fill in the real version once STD ships).
   - Add the `docker_health_supported` state.
   - The existing re-check logic applies: the revision header change, and a 400 that
     rejects the feature.
   - The STD notifier adds the key only when the feature is supported.
3. **React to health transitions immediately:**
   - Docker emits container events with an Action like `health_status: unhealthy` (the
     status is after the colon, and some versions include a space). Today the event loop
     drops them, because they aren't in `WATCHED_DOCKER_ACTIONS`.
   - Normalize the action: when it starts with `health_status`, treat it as a watched
     action `health_status` for the STD notifier only. Add `health_status` to the STD
     triggers, not to DNS.
   - Confirm from Docker's docs or source whether `health_status` fires only on a
     transition or on every probe. If it fires on every probe, dedupe so the notifier only
     registers when the status changes from the last one it sent for that container. Keep
     that state small and drop it when a container is destroyed.
   - **Don't** start watching `exec_start`/`exec_die`. Healthchecks generate those
     constantly.
   - The 60 s refresh loop stays the safety net.
4. **Socket proxy:** events and container inspect are already allowed. Confirm no new
   permission is needed, and say so in the README's socket-proxy section if it lists them.
5. **Tests:**
   - the status extraction (healthy, unhealthy, starting, absent → `none`);
   - the gate: sent only when the feature is supported, the key absent otherwise;
   - the event normalization (`health_status: unhealthy` → triggers STD, not DNS);
   - the dedupe, if you added one;
   - the existing tests stay green.
6. **Docs (Definition of Done):**
   - `CHANGELOG.md` `[Unreleased]` → **Added**;
   - the README (what's sent to STD, and the feature-gate table/list);
   - CLAUDE.md's version pairing history: notifier 0.8.0 sends `docker_health`, gated on
     STD's `docker_health` feature (API revision 9);
   - `docs/decisions.md` for the dedupe and the event-normalization choices.
7. **Verify:** run the repo's lint and test commands (see CLAUDE.md / CI), all green.

## Conventions to honor

- Conventional-commit message: `feat: ...`. Put `Refs crzykidd/service-tracker-dashboard#102`
  and `Closes #35` in the body. No `Co-authored-by:` trailer.
- Doc updates go in the same commit as the code.

## When done

1. Update the frontmatter: set `status`, `completed` and `result`.
2. `mv` (not `git mv`) this file into `prompts/done/` or `prompts/failed/`.
3. Record decisions in `docs/decisions.md`.
4. If you're a spawned agent, don't commit. Report:
   - the file list;
   - the proposed commit message;
   - the lint and test results.
   Otherwise, ask the user for y/n. Never `git add -A`, never push.
