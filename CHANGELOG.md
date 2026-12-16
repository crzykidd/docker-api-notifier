# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.9.0] — 2026-12-15

**Highlight: Pi-hole support.** The notifier can now keep a Pi-hole v6
server's local CNAME records in sync with your containers, either instead
of Technitium or alongside it from the same notifier. This release also
adds `DNS_OVERWRITE` to protect DNS records the notifier did not create.
No STD wire-contract change.

### Added
- Pi-hole v6 DNS backend (local CNAME records), configured with
  `PIHOLE_URL` + `PIHOLE_PASSWORD` (an app password with
  `webserver.api.app_sudo=true`, or the admin password), or the legacy
  `DNS_SERVER_*` pair with `DNS_SERVER_TYPE=pihole`. It can run alongside
  Technitium; every `DNS_OVERWRITE` mode applies (a record is "ours" when
  its target ends in `.<dockerdomain>`, since Pi-hole CNAMEs carry no
  comment). Pi-hole restarts its DNS for about a second on every CNAME
  change, so the boot scan saves its changes without restarting and applies
  them with a single restart at the end; a marker file in `/config`
  (`pihole-restart-pending`) finishes that restart on the next start if the
  notifier stopped before it. Pi-hole v6 only. The CNAME target
  (`<host>.<dockerdomain>`) must be a name Pi-hole itself serves: add a
  Local DNS A record for each Docker host.
- `DNS_OVERWRITE` (`all` | `owned` | `never`, default `all` = today's
  behavior) controls whether a `dockernotifier.dns.*` label may replace a
  DNS record that already exists. `owned` only replaces records this
  notifier created (Technitium: the record comment starts with `Added by
  docker-api-notifier`) and leaves hand-made CNAMEs and other record types
  alone, closing the "a label can overwrite any record in the zone" gap;
  `never` never replaces anything, so records also stop following a stack
  that moves hosts. A skipped record is logged as a warning (not an error)
  and counted in `/healthz` (`skipped_conflicts`, `last_skipped_at`, per
  backend and rolled up). In `owned`/`never` a failed record lookup writes
  nothing and counts as a DNS error (fail closed). An unrecognised value
  logs a warning and acts as `never`.
- `TECHNITIUM_URL` and `TECHNITIUM_API_TOKEN` configure the Technitium DNS
  server. `TECHNITIUM_URL` takes the base URL (`http://dns:5380`); the old
  full `.../api/zones/records/add` form still works, and a reverse-proxy
  path prefix is kept. The unchanged-record check (skip `records/add` when
  the CNAME already matches) now always runs, whatever shape the URL has.
- DNS is now a list of backends internally, so one notifier can drive more
  than one DNS server (Technitium and Pi-hole). A container's `dns`
  opt-in sends its record to every configured backend; one backend failing
  does not stop the others or STD.
- `/healthz` `notifiers.dns` gains a `backends` section with the same
  fields per backend (`technitium`, `pihole`). The existing `dns` keys remain, now
  rolled up across backends.
- `TECHNITIUM_API_TOKEN` and `PIHOLE_PASSWORD` are masked in
  logs and `/healthz` error text.

### Deprecated
- `DNS_SERVER_URL`, `DNS_SERVER_API_TOKEN` and `DNS_SERVER_TYPE`, in favor
  of `TECHNITIUM_URL` / `TECHNITIUM_API_TOKEN` and `PIHOLE_URL` /
  `PIHOLE_PASSWORD`. They still work unchanged; a future release will log a
  startup warning first, and only a later one removes them. The README has
  a migration table (Migrating from `DNS_SERVER_*`), and the compose
  examples now use the new names.

### Changed
- `DNS_SERVER_TYPE` now selects which backend the `DNS_SERVER_URL` /
  `DNS_SERVER_API_TOKEN` pair configures. Unset or `Technitium` keeps
  today's behavior; any other free text still means Technitium, with a
  startup warning. If `TECHNITIUM_URL`/`TECHNITIUM_API_TOKEN` and the
  legacy pair are both set, the new variables win and a warning is logged.
- The active DNS backends (names and URLs, never tokens) are logged once at
  startup. A DNS-labelled container with no backend configured now logs one
  warning per event instead of an error.

## [0.8.0] — 2026-12-13

### Added
- The notifier now sends each container's Docker healthcheck result
  (`starting`, `healthy`, `unhealthy`, or `none` when the container has no
  healthcheck) to STD, so STD's Container check can fail on an `unhealthy`
  container that is still running. Requires STD v0.14.0+; it is sent only
  when STD advertises `docker_health`, and older STD is unaffected. A
  healthcheck status change is reported to STD immediately (Docker's
  `health_status` event); no new docker-socket-proxy permission is needed.
  `/healthz` lists `docker_health` under `features_supported`.

## [0.7.1] — 2026-11-23

### Fixed
- `docker stop` (and restarts and upgrades) now stops the notifier right
  away. Running as the container's main process, it ignored SIGTERM, so
  Docker waited the full grace period and then killed it.

### Changed
- Dependabot now opens a single grouped PR each Monday (pip, base image and
  GitHub Actions together) instead of one PR per update, and CI and the
  image build run on it before it's merged.
- CI and image-build actions updated to their current major versions
  (checkout 7, setup-python 7, setup-qemu 4, setup-buildx 4, login 4,
  metadata 6, build-push 7; all now on Node 24), and the test dependency
  pytest to 9.2.0. No change to the image itself.

## [0.7.0] — 2026-11-22

### Added
- `HEALTH_ALLOWED_IPS`: optionally limit who can read `/healthz` to a list
  of IP addresses and/or CIDR networks (for example
  `10.100.18.10, 10.100.20.0/24`). Other clients get `403`. Unset (the
  default) keeps the endpoint open; loopback is always allowed so the
  image `HEALTHCHECK` keeps working. Invalid entries are warned about and
  skipped; if none are valid the endpoint allows loopback only. The
  production compose example passes it through.
- `docker-compose-example.yml`: a production example for one Docker host.
  The notifier reaches Docker only through a read-only socket-proxy sidecar
  on an internal network, runs with a read-only filesystem, no Linux
  capabilities and `no-new-privileges`, and publishes `/healthz` on a host
  port (`HEALTH_HOST_PORT`, default 8080) so STD or another monitor can
  check it. Its header lists the `.env` values to set. With the hardening,
  the `/config` directory must be owned by root.

### Security
- Test dependency `pytest` bumped to 9.0.3 (PYSEC-2026-1845). It is used
  only by CI and is not in the image, so running notifiers were never
  affected.
- The image is now based on Alpine (`python:3.11-alpine`) instead of
  Debian slim: about half the size (~120 MB vs ~250 MB) and no known CVEs
  at release time, versus ~217 OS findings on slim (none of which had a
  Debian fix). The build also applies Alpine security updates and no
  longer ships pip, setuptools or wheel, which the notifier never uses at
  runtime. Inside the container there is `sh` but no `bash`, and no `pip`.

### Changed
- Each notifier dispatch is now logged once at INFO (the `main.py` line
  next to `[MATCH]`); the duplicate line from inside the STD and DNS
  notifier modules moved to DEBUG.
- A DNS update now logs one short INFO line
  (`DNS record <fqdn> CNAME <value>: set`); Technitium's full JSON reply is
  logged at DEBUG.
- The periodic refresh loop now waits `STD_REFRESH_SECONDS` before its
  first pass instead of re-registering every container right after the
  boot scan. `/healthz` `refresh_loop.last_run_at` is `null` until that
  first refresh; this does not affect the health status.
- Dependabot now opens weekly update PRs against `dev` for pip, the
  Dockerfile base image and GitHub Actions.

### Fixed
- The DNS notifier no longer rewrites a CNAME that already points at the
  right target with the same TTL (it checks with Technitium's
  `records/get` first, best-effort), so the zone's SOA serial stops
  bumping on every update and secondaries stop getting needless zone
  transfers. A skipped record keeps its older "Added by ... at <time>"
  comment.
- A Technitium reply of HTTP 200 with `"status": "error"` is now treated as
  a DNS failure (ERROR log with the reason, `/healthz` `error_count`)
  instead of a success.

## [0.6.0] — 2026-11-22

### Added
- Sends each network's driver, IPv4, IPv6 and MAC address to Service Tracker
  Dashboard 0.13.0+, so its Ports page handles macvlan/ipvlan and
  host-network containers. Only sent when STD advertises `network_details`
  in `/api/v1/meta` (older STD keeps working and gets just name/aliases);
  opt out with `STD_SEND_NETWORK_DETAILS=false`. Values that Docker reports
  but that don't validate are left out rather than risking the register.
  `/healthz` gains `features_supported` (per STD feature, `null` until the
  first check).
- New label `dockernotifier.std.skip=true` stops reporting that container
  to STD, even with `STD_REPORT_ALL_CONTAINERS` on. DNS is unaffected. It
  doesn't remove an entry STD already has; delete that in STD.

### Fixed
- A Docker socket proxy that blocks network or image lookups is now
  reported once, with the setting to change (`NETWORKS=1`, `IMAGES=1`);
  before, network details were silently missing and image lookups logged a
  403 per image. The notifier then backs off for 10 minutes before trying
  again (so fixing the proxy needs no restart) and logs once when the lookup
  works again. `/healthz` gains `docker_permissions` (`networks` / `images`:
  `ok`, `denied` or `unknown`); a denial doesn't make the notifier
  unhealthy. The README has a new "Running behind a docker-socket-proxy"
  section. Nothing sent to STD changes.
- A `dockernotifier.std.*` label named like something the notifier sends
  itself (`container_name`, `networks`, `image_name`, ...) no longer stops
  that container from registering; the label is ignored with a warning.
  `dockernotifier.std.timestamp` is ignored the same way.
- `dockernotifier.std.host` no longer silently overrides the reported host
  name; it is ignored with a warning pointing at `HOST_NAME_OVERRIDE`.
- A mistyped health-check label (`internal.health=ture`) no longer turns
  the check off: it logs a warning and is left out so STD keeps its
  current setting. `on`/`off` are now accepted as well as
  `true`/`false`/`1`/`0`/`yes`/`no`. An unparsable `sort.priority` now
  logs a warning too.

## [0.5.1] — 2026-11-22

### Fixed
- The README now states the project's actual license, GPL-3.0 (matching
  `LICENSE` and the image's license label); it wrongly said MIT.

## [0.5.0] — 2026-11-21

### Added
- A `/healthz` HTTP endpoint (port 8080, set `HEALTH_PORT=0` to disable)
  reports the version, uptime, the Docker connection, and each notifier's
  last success/error; the image now has a Docker `HEALTHCHECK`. A STD or
  DNS outage doesn't mark the notifier unhealthy.
- Sends the running image (digests and OCI labels) to Service Tracker
  Dashboard 0.12.0+ for its image update check; only when STD advertises
  support; opt out with `STD_SEND_IMAGE_INFO=false`. Logs STD's API
  revision at startup.
- Automated test suite (`pytest`, `requirements-dev.txt`) and a CI `Test`
  job. Tooling only; no change to how the notifier runs.

### Changed
- HTTP 4xx responses from STD or Technitium DNS are no longer retried
  (retries now cover connection errors, timeouts, and 5xx only), so a bad
  request or token fails immediately instead of after the backoff window.
- Every request to STD and Technitium DNS now has a 10-second timeout; a
  hung server no longer blocks the notifier indefinitely.

### Security
- A failed Technitium DNS update no longer writes `DNS_SERVER_API_TOKEN`
  into the log (`/config/notifier.log` and stdout); the error is logged
  with the URL query string and credentials removed. Earlier versions
  logged the token on every DNS failure, so consider rotating it if your
  logs are shipped or shared.

## [0.4.3] — 2026-11-21

### Added
- The notifier logs its version at startup
  (`Starting Docker API Notifier version X.Y.Z on host: ...`), so you can
  tell which release a host is running from its logs.

### Changed
- Every change headed for `main` now runs lint, config and
  interpreter-YAML validation, compose validation, an image build, and
  CodeQL code scanning. Old GHCR images are pruned automatically: the
  newest 30 `:sha-*` and 15 semver images are kept, and `:latest`, `:dev`,
  and `:<major>` are never deleted. No change to how the notifier runs.

### Removed
- Docker Hub publishing. Images are published only to
  `ghcr.io/crzykidd/docker-api-notifier`; `crzykidd/docker-api-notifier`
  on Docker Hub stays frozen at v0.4.2 and gets no new tags (including
  `:dev` and `:latest`). The "this image has moved" startup notice
  existed only in the Docker Hub image and is gone with it.

## [0.4.2] — 2026-11-21

### Added
- Images are now published to GitHub Container Registry at
  `ghcr.io/crzykidd/docker-api-notifier` (`:latest`, `:0.4.2`, `:0`,
  plus `:dev` and `:sha-<short>` builds). Switch your compose `image:`
  line to `ghcr.io/crzykidd/docker-api-notifier:latest`. Env vars,
  labels, and volumes are unchanged.

### Deprecated
- **Docker Hub (`crzykidd/docker-api-notifier`) is deprecated; v0.4.2
  is its final release.** The Docker Hub image logs a "this image has
  moved" notice at startup pointing at the GHCR image. It will get no
  further updates — later releases ship to GHCR only. The GHCR image
  does not log the notice.

## [0.4.1] — 2026-05-29

### Fixed
- DNS-only deployments no longer flood the log with a "Service Tracker
  Dashboard not enabled" line on every container, every refresh cycle.
  When `STD_URL` or `STD_API_TOKEN` is missing, the notifier now logs a
  single line at startup that STD integration is disabled, skips the
  periodic refresh loop entirely (it only ever served STD), and does
  not attempt STD dispatch on subsequent events.

### Added
- New env var `HOST_NAME_OVERRIDE`. Sets the host name used as the DNS
  CNAME target (`<host>.<dockerdomain>`), overriding the auto-detected
  hostname. Useful in WSL or other environments where the host's
  hostname differs from the name your DNS entries should point at
  (e.g. Docker Desktop reports the LinuxKit/WSL VM name rather than the
  real host). Unset preserves the existing auto-detection behavior.

## [0.4.0] — 2026-05-14

### Added
- **YAML interpreter mechanism (v0.4.0).** The notifier now reads small
  YAML files that teach it how to interpret labels written by
  third-party tools (Traefik, Dockflare, ...) and forward them to STD
  as structured exposure observations on a new
  `exposure_observations` field. Two interpreters ship baked into the
  image (`traefik.yml`, `dockflare.yml`) and fire automatically for
  any container reported to STD — no opt-in label required. Operators
  who want to extend or override the built-ins mount a directory of
  their own YAMLs at `/app/interpreters/user/`; a user file whose
  `name:` matches a builtin overrides the builtin. Bad YAMLs log a
  warning and are skipped; the notifier continues with whatever
  loaded successfully. A new `docs/community-interpreters/` directory
  holds contributed reference YAMLs (PRs welcome — they are examples,
  not curated products). Full format reference is in `docs/PRD.md`
  §11. **Requires STD v0.6.0 or later**; earlier STD versions reject
  the unknown `exposure_observations` key.
- Debug-only env var `INTERPRETER_RELOAD_ON_EACH_EVENT`. When truthy,
  re-reads the YAML interpreter directories on every dispatch instead
  of once at startup. For iterating on a YAML; not for production
  use.
- New env var `STD_REPORT_ALL_CONTAINERS`. When set to a truthy value
  (`true`, `1`, `yes` — case-insensitive), the notifier reports every
  running container on the host to STD, regardless of whether the
  container has the `dockernotifier.notifiers=service-tracker-dashboard`
  opt-in label. Default off — existing per-container opt-in behavior
  is unchanged for operators who don't set the variable. **Only STD
  dispatch is affected**: the DNS notifier still requires explicit
  per-container opt-in via labels, because DNS records are an external
  side effect that shouldn't fire for containers that didn't ask.
  Unrecognized values (e.g. `maybe`) log a warning at startup and are
  treated as off. The wire payload to STD is identical whether the
  trigger came from a label or from this env var.
- STD payloads now include `networks`, `exposed_ports`, and
  `published_ports` read directly from the Docker API. `networks` is a
  list of `{"name", "aliases"}` objects, one per Docker network the
  container is on. `exposed_ports` is a list of `"<port>/<proto>"`
  strings from the container's `ExposedPorts` config. `published_ports`
  is a list of `{"container_port", "protocol", "host_ip", "host_port"}`
  objects, one per port binding. Empty values are emitted as explicit
  empty lists so STD can distinguish "nothing to report" from "not yet
  reported". No new env vars or labels — capture is automatic for every
  container reported to STD. **Requires STD v0.6.0 or later**; STD
  v0.5.x's strict validator will reject payloads carrying these keys.

### Changed
- **Design principles softened (v0.4.0).** Previously, PRD §1.3 stated
  "no state" and "all configuration is via environment variables.
  There is no config file." Both are now narrower. The notifier still
  holds no per-event state and still has no central config file, but
  it now loads YAML interpreter files at startup. Operators upgrading
  from v0.3.x do not need to take any action — the YAML loader works
  out of the box with the two baked-in interpreters, and the
  filesystem footprint is fully contained inside the notifier
  container.

### Fixed
- Docker event loop no longer logs `Failed to handle <action> event for
  None: Resource ID was not provided` errors. The container ID is now
  read from `event["Actor"]["ID"]` (newer Docker daemons no longer
  populate the legacy top-level `id` field), non-container events
  (network/volume/service) are filtered out before lookup, and the
  expected `NotFound` raised when querying an already-removed container
  on a `destroy` event is swallowed silently.

---

## [0.3.0] — 2026-05-12

### Added
- Shared logging setup module consumed by `main.py` and all notifier
  modules. No more duplicated handler configuration across files.
- Shared retry helper. DNS notifier now retries with backoff using the
  same policy as the STD notifier.
- Common kwargs contract: every notifier module's `register()`
  receives a documented base set of kwargs (`container_name`,
  `container_id`, `docker_host`, `docker_status`, `image_name`,
  `stack_name`, `started_at`, `action`). Notifier-specific extras
  are layered on top.
- Boolean and integer coercion for STD health-check and sort-priority
  labels at the notifier boundary. `dockernotifier.std.internal.health`
  and `dockernotifier.std.external.health` label values are converted
  from string to bool, and `dockernotifier.std.sort.priority` is
  converted from string to int, before being sent to STD.
- PRD §3.3 documents the notifier module contract.
- `notifiers/_template.py` reference implementation for adding new
  notifier targets.

### Changed
- STD notifier emits canonical key names (`host`, `group_name`,
  `internal_health_check_enabled`, `image_icon`, `sort_priority`, ...)
  and posts to `/api/v1/register` instead of `/api/register`. The
  notifier translates legacy label-derived keys to canonical names
  client-side; unknown keys are dropped before sending so STD's
  strict pydantic validator does not reject the request.
- Stack-name resolution: when `com.docker.compose.project` is missing,
  the notifier passes `stack_name=None` rather than splitting the
  container name on `_`.
- Replaced per-notifier `DNS_LOG_TO_STDOUT` and `STD_LOG_TO_STDOUT`
  env vars with a single `NOTIFIER_LOG_TO_STDOUT`. Default unchanged
  (console on). Operators who previously set `DNS_LOG_TO_STDOUT=0` or
  `STD_LOG_TO_STDOUT=0` should switch to `NOTIFIER_LOG_TO_STDOUT=0`.
- DNS notifier now raises on HTTP 4xx/5xx responses from Technitium
  and retries transient failures. Previously HTTP errors were silently
  logged as successes.
- DNS notifier's "triggered for" log line now reports the actual Docker
  action (e.g. `start`, `boot`, `refresh`) instead of the literal string
  `"event"`. Operators with log filters or alerts that grep specifically
  for `due to "event"` will need to update them.

### Removed
- Unused `trigger_reason` parameter from the DNS notifier's `register()`
  signature.
- Inline `watched_actions` literal in `main()`; the Docker event loop
  now reads from the module-level `WATCHED_DOCKER_ACTIONS` constant.

### Fixed
- Real Docker actions and synthetic actions (`boot`, `refresh`) are now
  declared as separate constants in `main.py` (`WATCHED_DOCKER_ACTIONS`
  and `SYNTHETIC_ACTIONS`) and composed into `NOTIFIER_TRIGGERS`. No
  behavior change — clarifies what the notifier subscribes to from
  Docker vs. what it injects internally.
- Misleading comment on `STD_REFRESH_SECONDS` ("60 minutes" → "60
  seconds").

---

## [0.2.3] — 2026-XX-XX

Released. Detailed notes not retained.

## [0.2.2] — 2026-XX-XX
Released.

## [0.2.1] — 2026-XX-XX
Released.

## [0.2.0] — 2026-XX-XX
Released.

## [0.1.5] — 2026-XX-XX
Released.

## [0.1.4] — 2026-XX-XX
Released.

## [0.1.3] — 2026-XX-XX
Released.

## [0.1.2] — 2026-XX-XX
Released.

## [0.1.1] — 2026-XX-XX
Released.

## [0.1.0] — 2026-XX-XX

Initial public release.

[Unreleased]: https://github.com/crzykidd/docker-api-notifier/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/crzykidd/docker-api-notifier/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/crzykidd/docker-api-notifier/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/crzykidd/docker-api-notifier/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/crzykidd/docker-api-notifier/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/crzykidd/docker-api-notifier/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/crzykidd/docker-api-notifier/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/crzykidd/docker-api-notifier/compare/v0.4.3...v0.5.0
[0.4.3]: https://github.com/crzykidd/docker-api-notifier/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/crzykidd/docker-api-notifier/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.4.1
[0.4.0]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.4.0
[0.3.0]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.3.0
[0.2.3]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.2.3
[0.2.2]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.2.2
[0.2.1]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.2.1
[0.2.0]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.2.0
[0.1.5]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.1.5
[0.1.4]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.1.4
[0.1.3]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.1.3
[0.1.2]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.1.2
[0.1.1]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.1.1
[0.1.0]: https://github.com/crzykidd/docker-api-notifier/releases/tag/v0.1.0
