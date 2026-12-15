---
name: 2026-12-15-pihole-backend
status: completed        # pending | completed | failed
created: 2026-12-15
model: sonnet
completed: 2026-12-15
result: notifiers/pihole_dns.py + tests/test_pihole.py (312 tests pass), docs/compose updated, live-tested against pihole/pihole:latest (container removed). Uncommitted.
---

# Task: Add a Pi-hole v6 DNS backend (local CNAME records), batched at boot

Prompt 3 of 3 for notifier **0.9.0**. Runs after
`prompts/done/2026-12-15-dns-backend-interface.md` and
`prompts/done/2026-12-15-dns-overwrite-modes.md`; read both and the code they produced.
Pi-hole implements the same backend interface and the same `DNS_OVERWRITE` decision
logic as Technitium.

## Before you start

- Read `CLAUDE.md`, `docs/decisions.md` (top entries), the DNS backend interface module,
  `notifiers/technitium_dns.py` (as the sibling to mirror), `retry.py`, `health.py`,
  `logging_setup.py` (`/config` is the notifier's data dir).
- **Local work only: do not commit, stage or push.**

## Working tree check

Prompts 1 and 2 left uncommitted changes on purpose. Run `git status --porcelain`; if
anything outside their reported files is dirty in files you need, list it and stop.
`prompts/2026-12-15-*` files are exempt.

## Pi-hole v6 facts (verified 2026-12-15 against docs.pi-hole.net and the pi-hole/FTL
source: `src/api/docs/content/specs/config.yaml`, `action.yaml`, `src/config/config.c`,
`src/api/config.c`, `src/signals.c`, `src/main.c`)

- **v6 only.** The v5 `admin/api.php` API is not supported; Pi-hole Docker images have
  been v6 since 2024.07.
- **Auth:** `POST /api/auth` with JSON `{"password": "<pw>"}` → 200
  `{"session": {"valid": true, "sid": "...", "csrf": "...", "validity": 1800}}`. Send
  `X-FTL-SID: <sid>` on later requests (header, not query string — keeps it out of URLs
  and logs; no CSRF header needed with the header form). Use extends the session;
  idle timeout default 1800 s (`webserver.session.timeout`). Sessions are restored
  across FTL restarts (`webserver.session.restore`, default true). Max concurrent
  sessions default 16 (`webserver.api.max_sessions`) — reuse one session, log out with
  `DELETE /api/auth` (204) on shutdown. Login is rate-limited (429).
- **App password:** one per Pi-hole, made in Settings → Web interface/API; usable with
  2FA on. **App-password sessions cannot change config unless
  `webserver.api.app_sudo=true`** (default false). Expect a 403 on config writes
  otherwise; log a clear hint naming `webserver.api.app_sudo`.
- **CNAMEs:** config key `dns.cnameRecords`, array of strings `"<cname>,<target>[,<TTL>]"`.
  - List: `GET /api/config/dns/cnameRecords` (response is the filtered config object:
    `{"config": {"dns": {"cnameRecords": [...]}}}` — verify the exact shape live).
  - Add: `PUT /api/config/dns/cnameRecords/<url-encoded entry>` → 201; a duplicate →
    400 `"Item already present"`.
  - Delete: `DELETE /api/config/dns/cnameRecords/<url-encoded entry>` → 204; missing → 404.
  - No in-place update: replace = DELETE old entry, PUT new one.
  - `?restart=false` on PUT/DELETE saves without applying. Default `true`.
- **Local A records:** `dns.hosts`, entries `"<IP> <hostname> [aliases...]"`
  (`GET /api/config/dns/hosts`). Use it to detect "other record at this name".
- **Every `cnameRecords` change restarts FTL** (`FLAG_RESTART_FTL`). A restart is a full
  re-exec of `pihole-FTL` (`restart_ftl()` → SIGTERM self → `execvp`): **DNS, the API
  and the web UI are all down until it comes back.** Expect connection errors right
  after a restarting write.
- **Apply pending changes:** `POST /api/action/restartdns` → 200; gated by
  `webserver.api.allow_destructive` (default true; 403 otherwise — log a hint). It
  triggers the kill before replying, so a connection reset/closed response is
  normal — treat it as "probably sent" and confirm by polling.
- **No comment/description field** on CNAME entries.
- **dnsmasq limitation:** a local CNAME's target must be a name Pi-hole itself knows
  (its local DNS records/hosts or DHCP), not one resolved upstream. So
  `<host>.<dockerdomain>` needs a Local DNS A record in Pi-hole. Document; don't try to
  manage A records.

## Design (agreed with the operator)

- **Config:** `PIHOLE_URL` + `PIHOLE_PASSWORD` (app password with `app_sudo`, or the
  admin password). Legacy `DNS_SERVER_URL`/`DNS_SERVER_API_TOKEN` with
  `DNS_SERVER_TYPE=pihole`/`pi-hole` configure Pi-hole (replace prompt 1's "not yet
  supported" warning). URL normalisation: base URL; strip a trailing `/`, `/admin`,
  `/api`. Can run alongside Technitium (mirror).
- **Entry written:** `"<fqdn>,<target>,300"`. Compare case-insensitively, ignoring a
  trailing dot. "Unchanged" = same target and TTL 300 (an entry without TTL counts as
  changed, rewritten once).
- **Ownership (for `DNS_OVERWRITE=owned`):** an existing CNAME entry for the name is
  "ours" when its target ends in `.<docker_domain>` (the label value passed via the
  interface). A matching `dns.hosts` hostname/alias is "not ours" (non-CNAME). In `all`
  with a local A record at the name: proceed as `all` does, but log a warning (dnsmasq
  will serve the CNAME and A side by side; note the result of your live test).
- **Replace:** DELETE old entry(ies) for the name with `restart=false`, then PUT the new
  one. 404 on DELETE and 400 "Item already present" on PUT count as success (retries /
  races). These are not idempotent the way Technitium's `overwrite=true` is: wrap each
  single request in `with_retry` (5xx/connection only), never the whole sequence.
- **Lookup is mandatory** (need the old entry to delete). Lookup failure → no write,
  record error — in every mode.
- **Boot = one transaction:** between `begin_boot()` and `end_boot()` every write uses
  `restart=false`. Before the first such write, create the marker
  `/config/pihole-restart-pending`. `end_boot()`: if the marker exists (from this run
  *or a previous run that died before restarting*) → `POST /api/action/restartdns`
  (tolerate the reset), then poll the API (e.g. `GET /api/auth` with the session, every
  1 s, up to 60 s) until it answers; on success delete the marker and record success;
  on timeout record an error and **keep** the marker. No changes and no marker → no
  restart.
- **Live events (after boot):** DELETE (if replacing) with `restart=false`, PUT with
  `restart=true`. Do **not** block polling for the restart — the event loop is
  single-threaded and STD dispatch waits on it. If the PUT fails after a
  `restart=false` DELETE, create the marker so the next boot applies it.
- **`shutdown()`** (SIGTERM): if the marker exists, attempt one `restartdns` (short
  timeout, no long poll), then `DELETE /api/auth`. Never let it hang shutdown beyond a
  few seconds; Docker's stop grace period is 10 s by default.
- **Session:** log in lazily on first use, reuse, re-login once on 401, then give up for
  this call (record error).
- **Secrets:** never log the password or SID; the password is in a POST body only.
  `PIHOLE_PASSWORD` is masked by `sanitize_error` (prompt 1 added it — verify).
- **Health:** backend name `pihole` in `dns.backends`, same counters as Technitium,
  plus whatever prompt 2 added (`skipped_conflicts`).

## What to do

1. Implement `notifiers/pihole_dns.py` (from `_template.py`) and register it in the
   backend resolver.
2. Unit tests with faked HTTP: auth + reuse + 401 re-login + logout; unchanged → no
   write; create; replace (DELETE restart=false then PUT); duplicate-400 and
   delete-404 tolerated; every `DNS_OVERWRITE` mode incl. `dns.hosts` conflict and
   ownership by suffix; boot transaction (all writes restart=false, one restartdns,
   poll, marker created/removed; leftover marker from a previous run forces a restart;
   no changes + no marker → no restart; poll timeout keeps marker); live event uses
   restart=true and does not poll; SIGTERM path; 403 hints for `app_sudo` and
   `allow_destructive`; URL normalisation; legacy `DNS_SERVER_TYPE=pihole`; secrets
   never in logs; both backends active together.
3. **Live check against a throwaway Pi-hole** (Docker works on this VM):
   run `pihole/pihole:latest` detached with a unique name, **no host port 53**, the web
   port published on a free high port bound to 127.0.0.1, and `FTLCONF_webserver_api_password`
   set. Exercise login, list, PUT, duplicate PUT, DELETE, `restart=false` then
   `restartdns`, measure how long the API is unreachable after a restart, check the
   `cnameRecords` GET response shape, and what happens with a CNAME and a `dns.hosts`
   entry for the same name. Also check whether an app password with `app_sudo=false`
   really gets 403. **Remove the container (and any volume) when done**, even on
   failure. Put the findings (with the measured restart downtime) in your report and in
   `docs/decisions.md`; fix the code/docs if any fact above turns out wrong.
4. Run ruff, pytest, both compose configs. All green.

## Conventions to honor

- CHANGELOG `[Unreleased]` **Added**: Pi-hole v6 backend (local CNAMEs), can run
  alongside Technitium; boot changes applied with a single Pi-hole restart.
- README: Pi-hole section — env vars, app password + `webserver.api.app_sudo=true` (or
  admin password), v6 only, the CNAME-target-must-be-local requirement (add a Local DNS
  A record for each docker host), every change briefly restarts Pi-hole's DNS (boot
  batches into one), the marker file in `/config` (mount `/config` to keep it across
  container recreation), ownership rule for `DNS_OVERWRITE=owned`, plain `http://`
  recommended unless the Pi-hole cert is trusted (TLS verification is on). Add a
  commented Pi-hole block to `docker-compose-example.yml` (keep it valid for
  `compose config`).
- PRD: supported targets / architecture / config / revision row.
- `docs/decisions.md`: v6 only; boot transaction + marker; live events don't poll;
  ownership by target suffix (no comment field); live-test findings.
- Update `prompts/startnewsession.md` "Current state" only if it's a one-line note that
  0.9.0 work (DNS backends, overwrite modes, Pi-hole) is in `[Unreleased]`,
  uncommitted.

## When done

1. Update this file's frontmatter (`status`, `completed`, `result`).
2. `mv` (plain) this file to `prompts/done/` or `prompts/failed/`.
3. Record non-obvious decisions in `docs/decisions.md`.
4. **Do not commit, stage or push.** Report: files changed, tests, lint/compose
   results, live-test findings, deviations, proposed commit message (`feat: ...`).
