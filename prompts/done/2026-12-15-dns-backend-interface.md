---
name: 2026-12-15-dns-backend-interface
status: completed
created: 2026-12-15
model: sonnet
completed: 2026-12-15
result: dns_backends.py + TechnitiumBackend; 202 tests, ruff and compose green; not committed
---

# Task: Turn DNS into a list of pluggable backends; move Technitium onto it (no behaviour change)

Prompt 1 of 3 for notifier **0.9.0** (Pi-hole support). Prompts 2 (`DNS_OVERWRITE`)
and 3 (Pi-hole backend) build on what this one creates, so get the interface right.

The goal is that one notifier can drive **several DNS servers at once** (Technitium and
Pi-hole mirroring the same records) instead of running a second notifier container,
which double-reports to STD. This prompt only adds the structure and the new
Technitium env vars. **Every existing install must behave exactly as today.**

## Before you start

- Read `CLAUDE.md` (Definition of Done, Notifier Module Conventions, commit rules),
  `notifiers/technitium_dns.py`, `notifiers/_template.py`, `main.py`
  (`NOTIFIER_TRIGGERS`, `handle_container_event` DNS branch ~line 254, `main()` boot scan
  and `_handle_sigterm`), `health.py` (`sanitize_error`, the `notifiers.dns` snapshot
  block, `record_success`/`record_error`), `tests/test_dns_and_logs.py`,
  `tests/test_dispatch.py`.
- **The user asked for local work only: do not commit, do not push, do not stage.**

## Working tree check

Run `git status --porcelain` and cross-reference the files you'll touch. If any have
uncommitted changes, list them and stop. This file and other `prompts/2026-12-15-*`
files are exempt.

## Design (agreed with the operator)

### Env vars and backend resolution

| Backend | New vars | Active when |
|---|---|---|
| technitium | `TECHNITIUM_URL`, `TECHNITIUM_API_TOKEN` | both set |
| pihole (prompt 3) | `PIHOLE_URL`, `PIHOLE_PASSWORD` | both set |

Legacy `DNS_SERVER_URL` + `DNS_SERVER_API_TOKEN` keep working: they feed the backend
named by `DNS_SERVER_TYPE`:
- unset, or starts with `technitium` (case-insensitive; the compose examples set
  `Technitium`) → technitium;
- `pihole` / `pi-hole` → pihole. Until prompt 3 lands there is no pihole backend: log a
  warning and leave DNS unconfigured for that pair (prompt 3 replaces this).
- anything else → technitium, with a startup warning (today the var is "informational
  only", so free text must not break anyone).

If a backend gets values from both its new vars and the legacy pair, the new vars win
and a startup warning says so. One backend per type (no two Technitiums).

Log the resolved backends once at startup (names + base URL, **never** the token).

### URL handling for Technitium

`TECHNITIUM_URL` takes the **base** URL (`http://dns:5380`). Also accept the old full
form: strip a trailing `/`, then a trailing `/api/zones/records/add` if present. Build
`/api/zones/records/add` and `/api/zones/records/get` from the base. The legacy
`DNS_SERVER_URL` goes through the same normalisation, so the unchanged-record lookup
always works (today it is skipped with a debug line when the URL shape is unexpected —
that branch and `_warned_url` go away). Any other path the operator includes (a reverse
proxy prefix like `http://proxy/technitium`) must be preserved.

### Backend interface

Put the resolution in a new top-level module (e.g. `dns_backends.py`). Each backend is
an object with:
- `name` (`"technitium"`, `"pihole"`),
- `register(*, container_fqdn, zone, value, docker_domain, **base_kwargs)` — same
  contract as today's `technitium_dns.register`, plus `docker_domain` (prompt 2/3 need
  it to decide record ownership on Pi-hole). Never raises; records its own outcome.
- `begin_boot()` / `end_boot()` — called around the boot scan. No-ops for Technitium.
  (Pi-hole will batch its writes there.)
- `shutdown()` — called from the SIGTERM path and normal exit. No-op for Technitium.

Credentials are passed in when the backend is built, not read from env inside
`register`. Keep the Technitium wire behaviour byte-for-byte (params, comment text,
TTL 300, `overwrite=true`, `status != "ok"` handling, retry, sanitised errors).

### main.py

- Build the active backend list once at startup. `"dns"` in `dockernotifier.notifiers`
  sends the record to **every** active backend (routing labels are out of scope).
- One backend failing or raising must not stop the others or STD.
- Wrap the boot scan: `begin_boot()` on every backend before, `end_boot()` after (in a
  `finally`). `_handle_sigterm` calls `shutdown()` on each backend (guarded so one
  failure doesn't block exit) before `sys.exit(0)`.
- DNS labels, triggers (`boot`, `start`) and the "Missing DNS label info" path are
  unchanged.

### Health

- Track outcomes per backend (`record_success("dns.technitium")` or a backend argument —
  your call, keep it simple).
- `/healthz` `notifiers.dns` keeps its current keys as a roll-up (`configured` = any
  backend active; counts summed; last success/error = latest across backends) and adds
  `backends: {"technitium": {configured, last_success_at, ..., error_count}}`. A DNS
  failure still never makes the notifier unhealthy.
- `sanitize_error` also masks `TECHNITIUM_API_TOKEN` (and `PIHOLE_PASSWORD`, so prompt 3
  doesn't have to remember).

## What to do

1. Implement the above. Keep `notifiers/technitium_dns.py` as the Technitium module
   (adapt it to the interface; a small class or a module with the functions is fine).
2. Tests (`pytest`): update the existing DNS and dispatch tests to the new shape, and
   add tests for: legacy env only (unchanged behaviour), new env only, both (new wins +
   warning), `DNS_SERVER_TYPE` unset / `Technitium` / free text / `pihole`, URL
   normalisation (base, full add URL, trailing slash, proxy prefix), dispatch to every
   backend with one raising, `begin_boot`/`end_boot` ordering around the boot scan,
   `shutdown` on SIGTERM, `/healthz` roll-up + `backends`, token masking for the new var.
3. Run: `uvx ruff@0.15.17 check .`,
   `uv run --python 3.11 --with-requirements requirements-dev.txt pytest -q`,
   `docker compose config --quiet`, `docker compose -f docker-compose-example.yml config --quiet`.
   All green.

## Conventions to honor

- CHANGELOG `[Unreleased]`: **Added** `TECHNITIUM_URL`/`TECHNITIUM_API_TOKEN` (base URL
  accepted; old full URL still works) and the `/healthz` `dns.backends` section;
  **Changed** `DNS_SERVER_TYPE` now selects which backend the `DNS_SERVER_*` pair
  configures. Operator language.
- README: env tables (new Technitium vars; legacy pair documented as still supported;
  `DNS_SERVER_TYPE` no longer "informational only"), `/healthz` example. Compose
  examples may keep the legacy vars — don't churn them; a comment pointing at the new
  names is fine.
- PRD: architecture (§3, §3.1, §3.3 contract — DNS backends implement the interface),
  §4 config, §4.2 health; add a revision-history row ("Unreleased (targets v0.9.0)").
- `docs/decisions.md` (newest at top): per-backend env vars with legacy alias instead of
  a second notifier instance (that double-reports to STD); base-URL normalisation.
- No STD wire-contract change.

## When done

1. Update this file's frontmatter (`status`, `completed`, `result`).
2. Move this file to `prompts/done/` (or `prompts/failed/`) with plain `mv` — it is
   untracked, and the user wants nothing staged.
3. Record non-obvious decisions in `docs/decisions.md`.
4. **Do not commit, stage or push.** Report back: files changed, test count, lint/compose
   results, anything you deviated from and why, and a proposed commit message
   (`feat: ...`). The orchestrator commits later with the user.
