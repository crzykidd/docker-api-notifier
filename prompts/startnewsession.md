# Start a new session — where things are (as of 2026-12-13)

Read this first, then `CLAUDE.md` and `standards.md`. Trust the code and
`CHANGELOG.md` over this file if they disagree; update this file when
the state below changes.

## Current state

- **Shipped:** v0.8.0 (tagged 2026-12-13 from `main`, release
  https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.8.0).
  Images: `ghcr.io/crzykidd/docker-api-notifier:latest`, `:0.8.0`, `:0`
  (release build green).
- **0.9.0 work (DNS backends, `DNS_OVERWRITE`, Pi-hole v6) is in
  `[Unreleased]`, uncommitted on `dev`.**
- **`dev` == `main` content-wise** (main has only the PR #36 merge commit
  on top). `[Unreleased]` in CHANGELOG is empty. No open PRs. Issues #35
  (docker_health) and #12 (ports — shipped long ago in v0.4.0) closed.
- **Tests:** 170 passing. Image: `python:3.11-alpine`, no pip/setuptools/
  wheel.
- **STD wire contract:** last extended in v0.8.0 with `docker_health`
  (`starting`/`healthy`/`unhealthy`/`none`), sent only when STD v0.14.0+
  (API revision 9) advertises `docker_health` in `/api/v1/meta`. Docker
  `health_status` events trigger an immediate STD register (not DNS).
  No pending cross-repo work.
- **Changelog archive deferred:** v0.8.0 skipped the 0.7.x archive by the
  operator's choice, so the active `CHANGELOG.md` still holds 0.7.x (and
  older) in full. The next minor's `/release-prep` archives every closed
  series in one pass, unless told otherwise again.

## Recent releases (detail in CHANGELOG.md)

- **0.8.0** — `docker_health` (Docker healthcheck result) to STD v0.14.0+,
  gated on the meta feature; immediate register on healthcheck
  transitions (Docker emits `health_status` only on change, per moby
  `daemon/health.go`, so no dedupe).
- **0.7.1** — SIGTERM handler (as PID 1 Python ignored SIGTERM, so
  `docker stop` waited the grace period and SIGKILLed); CI actions on
  current majors; pytest 9.2.0; Dependabot grouped weekly.
- **0.7.0** — Alpine image; `HEALTH_ALLOWED_IPS` allowlist for `/healthz`;
  `docker-compose-example.yml` (socket-proxy, hardening, published
  `/healthz`); DNS skips `records/add` when the CNAME already matches;
  Technitium `status != ok` treated as failure; quieter logs; no
  re-register burst right after the boot scan.

## Things to verify early in the next session

1. **Dependabot grouping.** Config (`.github/dependabot.yml`,
   `multi-ecosystem-groups` → one PR into `dev` on Mondays) reached
   `main` 2026-11-23. As of 2026-12-13 no grouped PR has opened, but
   Dependabot's pip / github_actions / docker update runs all succeed —
   most likely nothing to bump yet. When the first grouped PR appears,
   confirm it's a single PR into `dev` and that CI + `build` ran on it.
   Security-update PRs (which target `main`) are deliberately off; alerts
   are on.
2. **em-dockha01** runs `:dev` behind a tecnativa socket-proxy. Compose:
   `/var/docker/komodo-periphery/repos/gitea-docker/emmett/host-utils/docker-api-notifier/em-dockha01/compose.yml`
   (in the homelab gitea repo — never push there unless asked). Check its
   logs look quiet, and that `docker_health` reaches STD (STD must be
   v0.14.0+): a container whose healthcheck goes `unhealthy` should fail
   its STD Container check within seconds.

## Backlog (offered, not yet requested — ask before starting)

From the 2026-11-22 security review, ranked:

1. Tokens over plaintext HTTP — `STD_URL` / `DNS_SERVER_URL` on
   em-dockha01 are bare-IP HTTP. Operator-side fix (HTTPS); docs already
   recommend it.
2. **Labels can overwrite any DNS record** in the zone. *Addressed in
   0.9.0 by `DNS_OVERWRITE=owned`.* Original proposed fix: only
   overwrite a record whose Technitium comment is "Added by
   docker-api-notifier" (needs a handoff prompt; touches
   `notifiers/technitium_dns.py`, tests, README, PRD, CHANGELOG).
3. `CONTAINERS=1` on the socket-proxy lets the notifier read every
   container's env (secrets). Inherent to inspect; document/accept.
4. **Container runs as root.** Proposed: non-root user in the Dockerfile.
   Watch `/config` ownership on upgrade (existing host dirs are owned by
   whoever created them) and the hostname mount.
5. Supply chain — actions not SHA-pinned, image not signed (cosign),
   floating tags. Possible: pin actions by SHA (Dependabot keeps them
   current), add cosign signing + SBOM/provenance in `docker-publish.yml`.
6. `/healthz` has no auth — mitigated by `HEALTH_ALLOWED_IPS` (0.7.0).
7. Runtime deps in `requirements.txt` are **unpinned** (`docker`,
   `requests`, `tenacity`, `PyYAML`), so every image build pulls whatever
   is latest. Proposed: pin with `==` and let the weekly Dependabot PR
   bump them.

Ops follow-ups on em-dockha01 (homelab, operator's call):

- Move to the hardened `docker-compose-example.yml` shape. `cap_drop: ALL`
  needs `/var/docker/api-notifier` chowned to root first (currently owned
  by manderse).
- Set `HEALTH_ALLOWED_IPS=10.100.18.10` (the STD host).

Known doc drift to fix with the next real change (needs a CHANGELOG
entry + PRD revision row when touched):

- `docs/PRD.md` §5.2/§5.3 headings still reference v0.2.3/v0.3.0 issues
  (historical; consider folding into history).

## How work gets done here (quick reference)

- Branch `dev`; never push to `main`; PR `dev` → `main` only for releases.
- Small change (1–2 files, few lines) in-session; anything bigger → a
  handoff prompt from `prompts/TEMPLATE.md`, run by a subagent (Sonnet
  for coding, Opus for research). The agent doesn't commit; the
  orchestrator proposes ONE commit, asks y/n, stages explicit paths.
- Every change: CHANGELOG `[Unreleased]` entry + PRD check + README if
  operator-facing, in the same commit. Non-obvious decisions →
  `docs/decisions.md` (newest at top).
- No `Co-authored-by` trailers (CLAUDE.md overrides the harness default).
  Never `git add -A`. Never print secrets (Technitium token is in the
  query string — logs go through `health.sanitize_error`).
- Commands:
  - Lint: `uvx ruff@0.15.17 check .`
  - Tests: `uv run --python 3.11 --with-requirements requirements-dev.txt pytest -q`
  - Compose: `docker compose config --quiet` and
    `docker compose -f docker-compose-example.yml config --quiet`
- Release: `/release-prep <ver>` on `dev` → human merges PR → wait for
  `main` CI + `:latest` build → `/release-cut <ver>`. Patch releases
  skip the CHANGELOG archive; a minor archives closed series to
  `docs/CHANGELOG-<minor>.x.md`.
