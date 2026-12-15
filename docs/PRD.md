# docker-api-notifier — Product Requirements Document

> **Status:** living document. Update alongside any change that affects
> architecture, behavior, supported notifier targets, or the contract
> with downstream consumers.

## Revision History

| Version | Date       | Changes |
|---------|------------|---------|
| 0.1     | 2026-05-10 | Initial PRD. Documents current shipped behavior at v0.2.3 and the planned v0.3.0 cleanup. |
| 0.2     | 2026-05-13 | v0.3.1 — STD reporting opt-out mode via `STD_REPORT_ALL_CONTAINERS` env var. §1.3 softened to reflect per-host opt-out scope. |
| 0.3     | 2026-05-13 | v0.3.2 — capture container network membership and port information from the Docker API and forward to STD. §3.3 base kwargs contract grows three rows (`networks`, `exposed_ports`, `published_ports`). |
| 0.4     | 2026-05-14 | v0.4.0 — YAML interpreter mechanism, STD opt-out env var (`STD_REPORT_ALL_CONTAINERS`), network/ports capture, and design-principle softening. Originally planned as v0.3.1 / v0.3.2 / v0.4.0; consolidated into a single v0.4.0 release. §1.3 softens "no state" and "env vars only" to reflect YAML configuration. §3 architecture grows an interpreter component. §4 documents the interpreter loader paths and volume-mount convention. §11 fully documents the YAML format and wire emission. |
| 0.5     | 2026-05-29 | Optional `HOST_NAME_OVERRIDE` env var for the DNS CNAME target. No PRD section changes — env vars are documented in the README per §4. Addresses environments (e.g. WSL/Docker Desktop) where the detected host name differs from the DNS name. |
| 0.6     | 2026-05-29 | STD dispatch and the periodic refresh loop are now gated on STD being configured. §3.2 event-flow notes the loop starts only when `STD_URL`/`STD_API_TOKEN` are set; DNS-only deployments log the disabled state once instead of per-event. |
| 0.7     | 2026-05-29 | Release prep for v0.4.1. §5 "Current State" bumped to v0.4.1; no behavioral content change — rows 0.5/0.6 already documented the shipped fixes. |
| 0.8     | 2026-11-21 | v0.4.2 — registry move. Images now publish to GHCR (`ghcr.io/crzykidd/docker-api-notifier`); v0.4.2 is the final Docker Hub release and its image logs a startup "moved" notice (gated on the `REGISTRY_NOTICE=dockerhub` build arg). §5 bumped to v0.4.2; §8 documents both registries. No wire-contract change. |
| 0.9     | 2026-11-21 | Unreleased — Docker Hub publishing removed; GHCR is the only registry. §8 updated; the `REGISTRY_NOTICE` build arg and startup notice are gone. |
| 0.10    | 2026-11-21 | Unreleased — adopts the `code-checkin-and-pr`, `handoff-prompt-workflow`, and `release-prep-and-cut` standards (see `standards.md`). §8 documents the `VERSION` file, CI checks, GHCR retention, and the `/release-prep` → `/release-cut` flow. §5.3 lint item resolved. Version logged at startup. |
| 0.11    | 2026-11-21 | Release prep for v0.4.3 (first release under the adopted standards). §5 bumped to v0.4.3. Ships rows 0.9–0.10: GHCR-only publishing, the `VERSION` file + startup version log, and the new CI/CodeQL/retention. No wire-contract change. |
| 0.12    | 2026-11-21 | Unreleased (targets v0.5.0) — `image_info` (running image digests and OCI labels) sent to STD v0.12.0+, gated on STD's `/api/v1/meta`; opt-out `STD_SEND_IMAGE_INFO`. New §9.4 documents the wire contract, the capability gate, and the 0.5.0 ↔ STD 0.12.0+ pairing. Retry policy changed (§5.1, §5.2 N1): 4xx is no longer retried; every outbound request has a 10 s timeout. A `pytest` suite and a CI `Test` job now exist (§10 test-coverage question resolved). |
| 0.13    | 2026-11-21 | Unreleased (targets v0.5.0) — `/healthz` health endpoint. §3 diagram and §3.1 add `health.py` and its HTTP daemon thread; §3.3 step 4 says notifiers record their final outcome for it; §4 documents `HEALTH_PORT`; new §4.2 documents the endpoint, 200/503 semantics (downstream outages never make it unhealthy) and the image `HEALTHCHECK`. No wire-contract change. |
| 0.14    | 2026-11-21 | Release prep for v0.5.0. §5 bumped to v0.5.0 (ToC link fixed). Ships rows 0.12–0.13: `image_info` to STD v0.12.0+ gated on `/api/v1/meta`, the `/healthz` endpoint and image `HEALTHCHECK`, 4xx no longer retried, 10 s request timeouts, the `pytest` suite, and a fix that stops the DNS token being written to the log. Adds the `image_info` wire key (STD v0.12.0+, capability-gated). |
| 0.15    | 2026-11-22 | Release prep for v0.5.1. §5 bumped to v0.5.1. Docs-only release: the README's license statement corrected to GPL-3.0 (matching `LICENSE`). No behavior or wire-contract change. |
| 0.16    | 2026-11-22 | Unreleased (targets v0.6.0) — `networks[]` items gain optional `driver` / `ip_address` / `ipv6_address` / `mac_address` (STD v0.13.0+), gated per feature on `/api/v1/meta` (`network_details`); opt-out `STD_SEND_NETWORK_DETAILS`. §3.3 `networks` row, §7 captured fields and §9.4 (now a per-feature gate) updated. `dockernotifier.std.*` labels: reserved keys dropped with a warning (`host` points at `HOST_NAME_OVERRIDE`), unparsable bools left out instead of sent as false, new `dockernotifier.std.skip`. |
| 0.17    | 2026-11-22 | Unreleased (targets v0.6.0) — a Docker socket proxy that answers 403 to the network or image lookup is reported once per transition (naming `NETWORKS=1` / `IMAGES=1`), backed off for 10 minutes, and surfaced in `/healthz` as `docker_permissions`. New `docker_access.py` holds the shared state. README gains a socket-proxy section. No wire-contract change. |
| 0.18    | 2026-11-22 | Release prep for v0.6.0. §5 bumped to v0.6.0; row 0.15 moved back into order. Ships rows 0.16–0.17: per-network `driver` / `ip_address` / `ipv6_address` / `mac_address` to STD v0.13.0+ behind a per-feature `/meta` gate (`network_details`, opt-out `STD_SEND_NETWORK_DETAILS`), `dockernotifier.std.skip`, hardened `dockernotifier.std.*` labels, and one-time docker-socket-proxy 403 warnings with `/healthz` `docker_permissions`. Adds the `networks[]` detail keys to the wire contract (STD v0.13.0+, capability-gated). |
| 0.19    | 2026-11-22 | Unreleased (targets v0.7.0) — §3.2: the periodic refresh loop now waits one interval before its first pass (no startup double-register). The DNS notifier skips `records/add` when the CNAME already matches (target and TTL) and treats an HTTP-200 `status != "ok"` reply as a failure; no wire-contract or env-var change. |
| 0.20    | 2026-11-22 | Unreleased (targets v0.7.0) — §4.2: optional `HEALTH_ALLOWED_IPS` client-IP allowlist for `/healthz` (IPs/CIDRs, loopback always allowed, 403 for others, fail closed when every entry is invalid). No wire-contract change. |
| 0.21    | 2026-11-22 | Release prep for v0.7.0. §5 bumped to v0.7.0. Ships the `/healthz` IP allowlist (`HEALTH_ALLOWED_IPS`), the production compose example, the Alpine base image, the DNS unchanged-record skip, and the log cleanup. No wire-contract change. |
| 0.22    | 2026-11-23 | Release prep for v0.7.1. §5 bumped to v0.7.1. Patch: the notifier exits cleanly on SIGTERM (`docker stop` no longer waits out the grace period); CI actions updated and Dependabot grouped into one weekly PR. No wire-contract change. |
| 0.23    | 2026-12-13 | Unreleased (targets v0.8.0) — `docker_health` (Docker healthcheck result) sent to STD v0.14.0+, gated on STD's `/api/v1/meta` feature `docker_health` (API revision 9). New §9.6; §3.3 gains the `docker_health` kwarg; `health_status` container events now trigger the STD notifier. §10: "Health check of notifier itself" marked resolved (`/healthz`, v0.5.0). |
| 0.24    | 2026-12-13 | Release prep for v0.8.0. §5 bumped to v0.8.0. Ships `docker_health` (Docker healthcheck result) to STD v0.14.0+, gated on the `docker_health` meta feature. Extends the wire contract (additive, gated). |
| 0.25    | 2026-12-15 | Unreleased (targets v0.9.0) — DNS becomes a list of pluggable backends (`dns_backends.py`: `DnsBackend` interface with `register` / `begin_boot` / `end_boot` / `shutdown`, an env-driven resolver, fan-out helpers). Technitium moves onto it with no wire change. New env vars `TECHNITIUM_URL` (base URL; full add URL still accepted) and `TECHNITIUM_API_TOKEN`; the legacy `DNS_SERVER_URL`/`DNS_SERVER_API_TOKEN` pair feeds the backend named by `DNS_SERVER_TYPE`. §3, §3.1, §3.3, §4 and §4.2 updated; `/healthz` `notifiers.dns` gains a per-backend `backends` section. No STD wire-contract change. |
| 0.26    | 2026-12-15 | Unreleased (targets v0.9.0) — §4: new `DNS_OVERWRITE` (`all`/`owned`/`never`) policy with the backend-neutral `decide()` helper, fail-closed lookups, and `skipped_conflicts` / `last_skipped_at` in `/healthz` `dns.backends`. No STD wire-contract change. |
| 0.27    | 2026-12-15 | Unreleased (targets v0.9.0) — §4: Pi-hole v6 DNS backend (`PIHOLE_URL` + `PIHOLE_PASSWORD`, or the legacy pair with `DNS_SERVER_TYPE=pihole`): local CNAMEs via the REST API, boot changes batched into one FTL restart with a `/config/pihole-restart-pending` marker, ownership by target suffix. "Pi-hole (planned)" removed. No STD wire-contract change. |
| 0.28    | 2026-12-15 | Unreleased (targets v0.9.0) — §4: `DNS_SERVER_URL` / `DNS_SERVER_API_TOKEN` / `DNS_SERVER_TYPE` marked deprecated (still supported; staged removal: startup warning first, removal later). Compose examples switched to `TECHNITIUM_*`. Revision rows 0.25–0.27 put back in ascending order. No STD wire-contract change. |
| 0.29    | 2026-12-15 | Release prep for v0.9.0. §5 bumped to v0.9.0. Ships rows 0.25–0.28: Pi-hole v6 DNS backend (headline), DNS as a list of pluggable backends (Technitium and Pi-hole together), `TECHNITIUM_URL`/`TECHNITIUM_API_TOKEN`, `DNS_OVERWRITE` (`all`/`owned`/`never`), per-backend `/healthz`, and the `DNS_SERVER_*` deprecation. No STD wire-contract change. |

---

## Table of Contents

1. [Product Overview](#1-product-overview)
2. [Scope](#2-scope)
3. [Architecture](#3-architecture)
4. [Configuration Model](#4-configuration-model)
5. [Current State (v0.8.0)](#5-current-state-v080)
6. [v0.3.0 — Cleanup Release](#6-v030--cleanup-release)
7. [Delivered in v0.4.0](#7-delivered-in-v040)
8. [Versioning, Branches, and Releases](#8-versioning-branches-and-releases)
9. [Cross-Repo Coordination](#9-cross-repo-coordination)
10. [Open Questions](#10-open-questions)
11. [YAML Interpreter Format Reference](#11-yaml-interpreter-format-reference)

---

## 1. Product Overview

`docker-api-notifier` runs as a sidecar on each Docker host. Its job is to
react to container lifecycle events on that host and notify external
systems so they stay in sync with reality without a human in the loop.

### 1.1 Original problem space

- DNS records for containers drifted whenever stacks moved between hosts.
- Service dashboards became stale and required manual upkeep.

### 1.2 Solution shape

- Read Docker events from the local socket.
- Read `dockernotifier.*` labels from each container to learn what each
  container wants.
- Fan out to one or more notifier modules (DNS, dashboard, future).

The notifier deliberately holds no per-event runtime state. Each
event is processed independently against current container metadata.
The only on-disk inputs are YAML interpreter files loaded once at
startup (see §1.3 and §11).

### 1.3 Design principles

- **Opt-in per container by default.** No labels means no notification —
  run safely alongside containers that don't know or care about this
  notifier. STD reporting can be flipped to opt-out on a per-host basis
  via the `STD_REPORT_ALL_CONTAINERS` env var (see §7.2); other notifier
  targets remain per-container opt-in regardless, because they create
  external side effects (DNS records, etc.) that should not fire for
  containers that didn't ask.
- **Independent notifier modules.** Each downstream system is its own
  module under `notifiers/` with its own auth, retry, and payload shape.
- **No runtime state.** No database, no cache, no queue. Per-event work
  is derived from the live Docker socket. As of v0.4.0 the notifier
  does load YAML interpreter files at startup (see §11) — this is
  configuration, not per-event memory, and it is read once into a
  module-level structure that does not change as events flow through.
  The "no per-event state" half of the principle still holds.
- **Configuration via env vars and labels, plus YAML for interpreters.**
  Through v0.3.x, env vars and container labels were the only inputs.
  v0.4.0 adds optional YAML interpreter files mounted into the
  container; they exist because expressing match/extract logic for
  third-party label schemes (Traefik, Dockflare, ...) as Python forks
  is heavier than necessary. See §4 for the loader layout and §11 for
  the full format.
- **One instance per host.** Multi-host coordination is out of scope.

---

## 2. Scope

### 2.1 In scope

- Watching Docker events on a single host per running instance.
- Periodic re-scans as a self-healing measure for missed events.
- Dispatching to pluggable notifier modules under `notifiers/`.
- Reading container metadata exclusively from labels (no shared config
  file describing services).

### 2.2 Out of scope

- Multi-host orchestration. One notifier instance per host.
- Storing or rendering service state (that's STD's job).
- Acting as an authoritative source for DNS or dashboard config; both
  are derived from container labels.
- Bidirectional sync. The notifier writes outward only.

---

## 3. Architecture

```
┌────────────────────────────────┐
│   Docker host                  │
│                                │
│  ┌──────────────┐              │
│  │ Containers   │              │
│  │ with labels  │              │
│  └──────┬───────┘              │
│         │                      │
│  ┌──────▼─────────┐            │
│  │ Docker socket  │            │
│  └──────┬─────────┘            │
│         │                      │
│  ┌──────▼─────────────────┐    │
│  │ docker-api-notifier    │    │
│  │   main.py event loop   │    │
│  │   ├─ boot scan         │    │
│  │   ├─ event subscription│    │
│  │   └─ periodic re-scan  │    │
│  │                        │    │
│  │   health.py (/healthz) │    │
│  │   └─ HTTP daemon thread│    │
│  │                        │    │
│  │   interpreter_loader   │    │
│  │   ├─ builtin YAMLs     │    │
│  │   └─ user YAMLs (mount)│    │
│  │                        │    │
│  │   notifiers/           │    │
│  │   ├─ technitium_dns    │    │
│  │   │  (via dns_backends)│    │
│  │   └─ service_tracker_  │    │
│  │      dashboard         │    │
│  └────┬───────────┬───────┘    │
└───────│───────────│────────────┘
        ▼           ▼
   Technitium     STD instance
   DNS server     /api/v1/register
```

### 3.1 Module responsibilities

- **`main.py`** — Docker client setup, event subscription, label parsing,
  per-notifier dispatch, periodic re-scan thread. Starts the health
  endpoint before the boot scan.
- **`health.py`** — lock-guarded health state (event/refresh counters,
  per-notifier last success/error), the `/healthz` JSON snapshot, and a
  stdlib `ThreadingHTTPServer` in a daemon thread (`HEALTH_PORT`, default
  8080, `0` disables). `main.py` and each notifier's `register()` call its
  recorders. `healthcheck.py` is the Docker `HEALTHCHECK` probe.
- **`dns_backends.py`** — the DNS backend list. Defines the `DnsBackend`
  interface (`name`, `register(...)`, `begin_boot()`, `end_boot()`,
  `shutdown()`), a registry (`register_backend_type`) mapping a backend
  name to its env vars and factory, `resolve_backends()` (env -> active
  backends, logged once, never a token) and the fan-out helpers
  `register_all` / `begin_boot_all` / `end_boot_all` / `shutdown_all`,
  which isolate one backend's failure from the others. `main.py` builds
  `DNS_BACKENDS` once; `"dns"` in `dockernotifier.notifiers` sends the
  record to every one. `begin_boot`/`end_boot` bracket the boot scan and
  `shutdown` runs on SIGTERM and normal exit.
- **`notifiers/<target>.py`** — one module per downstream system. Each
  exposes a `register(...)` function and owns its own retry policy,
  authentication, and payload shape.
- **Common concerns** that should live outside individual notifier
  modules: logging configuration, retry helpers, label-to-payload
  mapping. Logging (`logging_setup.py`) and retry (`retry.py`) were
  unified in v0.3.0 and are consumed by both notifier modules.
  Label-to-payload translation still lives inside each notifier
  module — see `notifiers/service_tracker_dashboard.py:_to_canonical`
  for STD's mapping.
- **`interpreter_loader.py`** — loads and evaluates the YAML
  interpreters introduced in v0.4.0. Runs once at startup to load
  YAMLs from `/app/interpreters/builtin/` and `/app/interpreters/user/`
  into a module-level structure; runs once per dispatch event to
  produce the list of `ExposureObservation` dicts forwarded to STD as
  `exposure_observations`. See §11 for the full design.

### 3.2 Event flow

1. Boot pass on startup — every running container is processed with
   `action="boot"`.
2. Docker event subscription — events whose `Action` is in
   `watched_actions` are processed live.
3. Periodic loop — every `STD_REFRESH_SECONDS` (default 60s; the first
   pass runs one interval after startup, since the boot pass already
   reported everything), every running container is reprocessed with `action="refresh"`. Started
   only when STD is configured (see below).

The periodic loop exists for resilience: if the notifier missed an
event (network blip, container crash mid-event), the next refresh pass
catches it. Because `refresh` is an STD-only trigger (DNS fires only on
`boot`/`start`), the loop is started only when STD is configured
(`STD_URL` and `STD_API_TOKEN` both set). On a DNS-only deployment the
notifier logs one line at startup that STD is disabled, does not start
the loop, and skips STD dispatch on every event — rather than logging a
"not enabled" line per container per pass.

### 3.3 Notifier Module Contract

Every notifier module under `notifiers/` follows the same shape so
that adding a new downstream target is a small, mechanical change.

#### File layout

- One module per downstream system: `notifiers/<target>.py`.
- The module exposes a single public function:
  `register(**kwargs) -> None`. DNS backends are the exception: they
  implement the `DnsBackend` interface from `dns_backends.py` (a class
  whose `register(*, container_fqdn, zone, value, docker_domain, **base_kwargs)`
  follows the same rules below, plus `begin_boot` / `end_boot` / `shutdown`)
  and call `register_backend_type(...)` at import. Credentials are passed
  to the constructor, not read from env inside `register`. A backend
  records health under `dns.<name>` (`DnsBackend.record_success` /
  `record_error`).
- The module owns its own auth handling, payload construction,
  and wire format. It does not own logging configuration or
  retry policy — both are shared.

#### Required imports

```python
from logging_setup import get_logger
from retry import with_retry

logger = get_logger("<target>_notifier")
```

The logger name should be `<target>_notifier` so log lines remain
filterable per-target.

#### The base kwargs contract

`main.py` invokes `register(**kwargs)` with the following keyword
arguments guaranteed present:

| Key | Type | Meaning |
|-----|------|---------|
| `container_name` | str | Container name (no leading `/`) |
| `container_id` | str | Full Docker container ID |
| `docker_host` | str | The host this notifier instance runs on |
| `docker_status` | str | Container state (e.g. "running", "exited") |
| `docker_health` | str | Docker healthcheck result: `starting`, `healthy`, `unhealthy`, or `none` (no `State.Health`). Added in v0.8.0; the STD notifier sends it only when STD advertises `docker_health` (§9.6); DNS ignores it. |
| `image_name` | str | Image reference from container config |
| `stack_name` | Optional[str] | `com.docker.compose.project` label or `None` |
| `started_at` | str | ISO timestamp from container state |
| `action` | str | The action that triggered this call (e.g. "start", "boot", "refresh") |
| `networks` | list[dict] | One entry per Docker network the container is on: `{"name": str, "aliases": [str, ...]}`. Empty list if the container is on no networks. Added in v0.4.0. Since v0.6.0 `collect()` (`network_info.py`) also adds optional `driver`, `ip_address`, `ipv6_address`, `mac_address` when the STD notifier is going to fire; the STD notifier reduces items back to `{name, aliases}` unless STD advertises `network_details` (§9.4). DNS ignores `networks`. |
| `exposed_ports` | list[str] | Container's `ExposedPorts` config as a list of `"<port>/<proto>"` strings (e.g. `"5173/tcp"`). Empty list if none. Added in v0.4.0. |
| `published_ports` | list[dict] | One entry per `(container_port, host_port)` mapping: `{"container_port": int, "protocol": str, "host_ip": str, "host_port": int}`. Empty list if no published ports. Added in v0.4.0. |

The last three (`networks`, `exposed_ports`, `published_ports`) live
in `base_kwargs` because they are inherent container facts read off
the Docker API, not per-target extras derived from labels. STD is
the only consumer today; other notifiers receive them via
`**kwargs` and may ignore them.

Modules may additionally receive notifier-specific extras (typically
from stripped label namespaces). A module reading any extra should
use `kwargs.get(...)` with a sensible default rather than relying
on presence.

#### Required behavior

A `register()` implementation must:

1. Read its own required env vars (e.g. `<TARGET>_URL`,
   `<TARGET>_API_TOKEN`). Return early with a single info log line
   if any are missing — do not raise.
2. Translate the kwargs into the downstream system's wire format.
   The translation lives inside the module, not in `main.py`.
3. Send the request, using `@with_retry` on the network call.
4. Catch `requests.RequestException` after retries; log and return.
   Do not let transient failures kill the event loop in `main.py`.
   Record the final outcome for `/healthz` (`health.record_success(name)`
   / `health.record_error(name, exc)`); see `notifiers/_template.py`.
5. Not catch broader exceptions — programming errors should propagate
   to `main.py`'s outer try/except for visibility.

#### Wiring a new notifier into dispatch

In `main.py`:

1. Add the module's name to `NOTIFIER_TRIGGERS`, declaring which
   actions the notifier responds to (drawn from
   `WATCHED_DOCKER_ACTIONS` and `SYNTHETIC_ACTIONS`).
2. Add a dispatch branch in `handle_container_event` that calls the
   module's `register(**base_kwargs, **target_specific_extras)`.

In `README.md`:

3. Document the module's required env vars.
4. Document any `dockernotifier.<target>.*` labels operators set.

A reference implementation lives at `notifiers/_template.py`.

---

## 4. Configuration Model

Most configuration is via environment variables and container labels.
Through v0.3.x there was no config file at all. As of v0.4.0 there is
one narrow exception: **YAML interpreter files** loaded from two
on-disk paths inside the container.

Two reasons env vars + labels remain the default:

1. The notifier is meant to be one-line-deployable on every host. A
   shared config file for general behavior would be one more thing to
   template and sync.
2. Per-container behavior comes from labels on those containers, which
   is the right place for it — the people writing the compose files
   know what they want.

Environment variables are documented in the `README.md`.

**DNS backend env vars.** Each backend has its own pair, active when both
are set: Technitium `TECHNITIUM_URL` (base URL; the old full
`.../api/zones/records/add` form is accepted and a proxy path prefix kept)
+ `TECHNITIUM_API_TOKEN`; Pi-hole (v6 only) `PIHOLE_URL` (base URL; trailing `/`, `/admin`, `/api` stripped) + `PIHOLE_PASSWORD` (app password with `webserver.api.app_sudo=true`, or the admin password).
The legacy `DNS_SERVER_URL` + `DNS_SERVER_API_TOKEN` pair feeds the backend
named by `DNS_SERVER_TYPE` (unset / `technitium*` / unrecognised text ->
technitium, the last with a warning; `pihole` / `pi-hole` -> pihole). A
backend's own vars win over the legacy pair, with a warning. One backend
per type. The legacy pair and `DNS_SERVER_TYPE` are **deprecated** (still
supported); removal is staged: a startup deprecation warning in a later
release, removal after that, each announced in the CHANGELOG.

**DNS overwrite policy.** `DNS_OVERWRITE` = `all` (default) | `owned` |
`never`, case-insensitive, one value for every backend; an unrecognised
value warns and acts as `never`. Backend-neutral logic lives in
`dns_backends.decide(mode, existing, target, ttl)` -> `create | noop |
replace | skip`; a backend turns each record at the name into an
`ExistingRecord(type, target, ttl, owned, disabled)` (it owns the
ownership rule: Technitium = comment starts `Added by docker-api-notifier`;
Pi-hole = CNAME target ends in `.<dockerdomain>`, local DNS A/AAAA never)
and reports a skip through `DnsBackend.record_skip()`. Table: nothing
there -> create; already our target and TTL -> no-op; otherwise `all`
replaces, `owned` replaces only when every existing record is ours, `never`
skips. Skips are warnings counted as `skipped_conflicts` / `last_skipped_at`
in `/healthz` `dns.backends.<name>` (summed in the roll-up), not errors. In
`owned`/`never` a failed lookup writes nothing and is a DNS error (fail
closed); in `all` it falls through to the add. Technitium sends
`overwrite=false` when creating in `owned`/`never`; an "already exists"
reply is a skip.

**Pi-hole backend** (`notifiers/pihole_dns.py`, v6 REST API only). Login
`POST /api/auth` with the password, then the session id in the `X-FTL-SID`
header (one session reused, re-login once on 401, `DELETE /api/auth` on
shutdown). Records are `dns.cnameRecords` entries `"<fqdn>,<target>,300"`:
list with `GET /api/config/dns/cnameRecords`, add with `PUT .../<url-encoded
entry>` (duplicate = 400, tolerated), remove with `DELETE` (404 tolerated);
replace = DELETE then PUT. `GET /api/config/dns/hosts` finds a local A/AAAA
at the name. Every change restarts pihole-FTL (about 1 s with DNS, API and
UI down), so between `begin_boot()` and `end_boot()` writes use
`restart=false` and one `POST /api/action/restartdns` follows; the marker
`/config/pihole-restart-pending` records unapplied changes (a leftover one
forces the restart at the next boot). Live events write with `restart=true`
and do not poll; `shutdown()` sends one `restartdns` if the marker exists,
then logs out. A lookup failure never writes, in every mode. A 403 on a
config write names `webserver.api.app_sudo`; on `restartdns`,
`webserver.api.allow_destructive`.

### 4.1 Interpreter YAML loader (v0.4.0+)

The notifier reads YAML files from two paths at startup:

- `/app/interpreters/builtin/` — baked into the container image. Ships
  `traefik.yml` and `dockflare.yml`.
- `/app/interpreters/user/` — empty by default; operators mount their
  own YAMLs here:

  ```yaml
  volumes:
    - ./my-interpreters:/app/interpreters/user:ro
  ```

A user file whose `name:` matches a builtin **overrides** the builtin
(useful for tweaking the shipped Traefik/Dockflare logic without
forking). Files that fail to parse or validate are logged at warning
level and skipped; the notifier continues with whatever loaded
successfully.

The set of loaded interpreters is read once at startup into a
module-level structure. No reload-on-change. The debug-only
`INTERPRETER_RELOAD_ON_EACH_EVENT` env var bypasses the cache and
reloads on every dispatch — useful when iterating on a YAML, not
intended for production.

See §11 for the YAML format and emission semantics.

### 4.2 Health endpoint (v0.5.0+)

`HEALTH_PORT` (default `8080`; `0` disables; non-integer falls back to
the default with a warning) controls the `/healthz` endpoint served by
`health.py`. `GET /healthz` returns JSON: version, start time and uptime,
host, Docker connection (cached `ping()`, <= 15 s), event/refresh-loop
activity, loaded interpreters, and per-notifier `configured` /
last-success / last-error / counts (the STD block also carries the cached
`/api/v1/meta` gate state; the `dns` block is a roll-up across DNS backends
with a per-backend `backends` map). HTTP 200 / `"ok"` when Docker answers and the
event loop runs; 503 / `"unhealthy"` when Docker is unreachable.
**Downstream (STD, DNS server) failures never make it unhealthy**: they
appear in the per-notifier fields only, so an auto-restart setup cannot
restart-loop the notifier over another system's outage. Error strings are
truncated to 200 chars and credential-scrubbed (the Technitium token rides in a
query string that `requests` echoes in exceptions; `TECHNITIUM_API_TOKEN`,
`PIHOLE_PASSWORD`, `DNS_SERVER_API_TOKEN` and `STD_API_TOKEN` values are masked). Unknown paths get a
JSON 404; a bind failure logs an error and the notifier runs without the
endpoint. The image declares `EXPOSE 8080` and a `HEALTHCHECK` running
`healthcheck.py` (exits 0 when `HEALTH_PORT=0`). This is notifier-only
and does not touch the STD wire contract.

`HEALTH_ALLOWED_IPS` (optional) restricts who may read the endpoint: a
comma- and/or whitespace-separated list of IPv4/IPv6 addresses or CIDR
networks, parsed once at start with `ipaddress.ip_network(strict=False)`.
Unset/empty means open to any client. Loopback is always allowed so the
image `HEALTHCHECK` works. The check runs in the HTTP handler for GET and
HEAD, on the TCP peer (`client_address[0]`, IPv4-mapped IPv6 normalised;
`X-Forwarded-For` is never trusted), before any snapshot work; a denied
client gets 403 `{"error": "forbidden"}` for every path, logged at DEBUG
only. An unparsable entry is warned about and skipped; if all entries are
invalid the endpoint fails closed to loopback only, with an error log.
Caveat: the filter sees the address Docker delivers. With normal published
ports (iptables DNAT) remote clients keep their real source IP; clients
via the host's own loopback / docker-proxy may appear as the bridge
gateway (e.g. `172.x.0.1`), which must then be listed.

---

## 5. Current State (v0.9.0)

Tags shipped on `main`: v0.1.0 → v0.9.0. v0.3.0 (2026-05-12) resolved
every issue listed in §5.2 below. v0.4.0 (2026-05-14) shipped the
work originally scoped across three separate releases
(v0.3.1 / v0.3.2 / v0.4.0); the consolidation is summarized in §7.
v0.4.1 (2026-05-29) is a DNS/logging fix release — a DNS host-name
override (`HOST_NAME_OVERRIDE`) and a fix for STD-unconfigured log
flooding. It does not change the STD wire contract. v0.4.2
(2026-11-21) moves image publishing to GHCR; it is the final Docker Hub
release and has no behavior change beyond the Docker Hub image's
startup "moved" notice. v0.4.3 (2026-11-21) is the first GHCR-only
release: it logs its version at startup and is the first release cut
under the adopted CI and release standards. No wire-contract change.
v0.5.0 (2026-11-21) sends `image_info` to STD v0.12.0+ (only when STD's
`/api/v1/meta` advertises it; older STD keeps working), adds the
`/healthz` endpoint and image `HEALTHCHECK`, stops retrying 4xx, adds
10 s request timeouts, and stops the DNS token leaking into the log.
v0.5.1 (2026-11-22) is docs-only: the README now states the actual
license (GPL-3.0). No behavior or wire-contract change. v0.6.0
(2026-11-22) sends each network's driver, IPv4, IPv6 and MAC to STD
v0.13.0+ (only when `/api/v1/meta` advertises `network_details`), adds
the `dockernotifier.std.skip` label, hardens `dockernotifier.std.*` label
handling, and reports a docker-socket-proxy 403 once with the setting to
change. v0.7.0 (2026-11-22) adds an optional `/healthz` client-IP
allowlist (`HEALTH_ALLOWED_IPS`) and a production compose example, moves
the image to Alpine without pip/setuptools/wheel, skips DNS records that
already match, and logs each dispatch once. No wire-contract change.
v0.7.1 (2026-11-23) makes the notifier exit cleanly on SIGTERM, so
`docker stop` no longer waits out the grace period. No wire-contract
change. v0.8.0 (2026-12-13) sends each container's Docker healthcheck
result (`docker_health`) to STD v0.14.0+ (only when `/api/v1/meta`
advertises `docker_health`) and reports healthcheck transitions
immediately via Docker's `health_status` event. v0.9.0 (2026-12-15) adds a Pi-hole v6 DNS
backend, lets one notifier drive Technitium and Pi-hole together, adds
`DNS_OVERWRITE` (`all`/`owned`/`never`) and the per-backend
`TECHNITIUM_*` / `PIHOLE_*` variables, and deprecates `DNS_SERVER_*`.
No wire-contract change.

### 5.1 What works today

- Docker event subscription with a fixed action whitelist.
- Boot-time full scan.
- Periodic re-scan thread.
- DNS notifier with retry, requests-based, raises on HTTP 4xx/5xx.
- STD notifier with `tenacity`-backed retry, bearer-token auth.
- Shared retry policy (`retry.py`): retries connection errors, timeouts
  and HTTP 5xx; a 4xx raises immediately (no retry). Every outbound
  request passes `REQUEST_TIMEOUT_SECONDS` (10 s).
- Running-image reporting (`image_info`) to STD v0.12.0+, gated on
  `/api/v1/meta` (see §9.4).
- `pytest` suite under `tests/` (fakes Docker and HTTP), run by the CI
  `Test` job.
- Label-driven notifier opt-in via `dockernotifier.notifiers`.
- Per-host STD opt-out via `STD_REPORT_ALL_CONTAINERS` (see §7.2).
- Network and port capture forwarded to STD on every payload (see §7.3).
- YAML-driven interpreter layer producing `exposure_observations` for
  STD (see §7.4 for the v0.4.0 summary, §11 for the format reference).
- Per-notifier label namespaces (`dockernotifier.dns.*`,
  `dockernotifier.std.*`).

### 5.2 Known issues at v0.2.3 (targeted for v0.3.0)

| ID  | Area                  | Issue                                                                                                  |
|-----|-----------------------|--------------------------------------------------------------------------------------------------------|
| N1  | DNS notifier          | **Resolved in v0.3.0.** No retry on transient failure. STD notifier uses `tenacity`; DNS doesn't. Asymmetric. Fixed by extracting a shared `with_retry` decorator (`retry.py`) consumed by both notifiers. DNS also now calls `raise_for_status()` so HTTP errors are no longer silently logged as successes. (Since v0.5.0 only 5xx is retried; a 4xx raises immediately, see §9.4.) |
| N2  | DNS notifier          | **Resolved in v0.3.0.** `trigger_reason` parameter accepted but never used. Removed from the `register()` signature; the trigger log line now reads `action` from the common kwargs contract instead, so it reports the real Docker action (`start`, `boot`, `refresh`) rather than the literal default `"event"`. |
| N3  | Logging               | **Resolved in v0.3.0.** Log handler setup duplicated across `main.py`, `notifiers/technitium_dns.py`, and `notifiers/service_tracker_dashboard.py`. |
| N4  | Event handling        | **Resolved in v0.3.0.** `"refresh"` is in `NOTIFIER_TRIGGERS["service-tracker-dashboard"]` but not in `watched_actions`, so it never fires from the event stream. The periodic loop is the only path that uses it. |
| N5  | Stack-name fallback   | **Resolved in v0.3.0.** When `com.docker.compose.project` is missing, falls back to splitting `container.name` on `_`. Fragile and wrong for any container whose name contains an underscore for unrelated reasons. Fixed by removing the fallback entirely: `stack_name` is now `None` when the label is absent, and each notifier handles that case explicitly. |
| N6  | Comments              | **Resolved in v0.3.0.** `STD_REFRESH_SECONDS` default comment in `main.py` says "60 minutes" but the value is 60 seconds.      |
| N7  | Wire contract         | **Resolved in v0.3.0.** STD notifier now translates its working kwargs dict into STD v0.5.0's canonical schema (`host`, `group_name`, `image_icon`, `internal_health_check_enabled`, `external_health_check_enabled`, `sort_priority`, ...) and posts to `/api/v1/register`. Bool and int coercion happens at the notifier boundary; unknown keys are dropped client-side so STD's strict pydantic validator does not reject the request. |

### 5.3 Minor housekeeping (not blocking v0.3.0 but worth doing)

- ~~No CI lint job.~~ Resolved: `ruff` runs in CI (`ci.yml`, `ruff.toml`).
- `requirements.txt` is unpinned. Pinning would protect reproducibility.

---

## 6. v0.3.0 — Cleanup Release

**Required STD v0.5.0 to ship first**, because v0.3.0 emits canonical
key names against `/api/v1/register`. STD v0.5.0 introduced that
endpoint.

### 6.1 Goals

- Resolved every issue in §5.2.
- Established a small set of internal modules that future notifier targets
  can rely on (logging, retry helper).
- Switched STD notifier to canonical key names + `/api/v1/register`.

### 6.2 Behavior changes visible to operators

None for end users. Container labels and environment variables continue
to work exactly as before. The wire payload to STD changes, but STD's
v0.5.0 compat shim accepts both old and new shapes during the overlap
window.

### 6.3 Internal changes

- Single shared logging setup module; notifier modules and `main.py`
  consume it instead of re-declaring handlers.
- Shared retry helper used by both DNS and STD notifiers; symmetric
  retry policy.
- Stack-name resolution falls back to `None` rather than splitting on
  `_`. Downstream notifiers handle the missing-stack case explicitly.
- `"refresh"` removed from `NOTIFIER_TRIGGERS` (it's not an action;
  the periodic loop calls `handle_container_event(... action="refresh")`
  directly and the dispatch logic is rewritten to not consult the
  trigger map for synthetic actions).
- DNS notifier signature drops `trigger_reason`.
- Comment fix on `STD_REFRESH_SECONDS`.

### 6.4 Out of scope for v0.3.0

- New notifier targets (Slack, ntfy, etc.). The cleanup makes adding
  these easier later, but none ship in v0.3.0.
- Multi-host coordination.
- A config file. Env vars + labels remain the only inputs.
- Test suite. Worth doing eventually (see §10), not in v0.3.0.

---

## 7. Delivered in v0.4.0

Originally planned as three separate releases — v0.3.1
(STD opt-out env var), v0.3.2 (network & port capture), and v0.4.0
(YAML interpreter mechanism) — consolidated into a single v0.4.0
release. The full operator-facing changelog lives in `CHANGELOG.md`;
this section captures the design intent and scope decisions for each
piece so they remain part of the PRD record.

The whole bundle is **paired with STD v0.6.0**, which adds the
consumer side: it accepts `networks`, `exposed_ports`,
`published_ports`, and `exposure_observations` on `/api/v1/register`
and ships the synthesizer that turns observations into rendered
exposure rows. STD v0.5.x's strict pydantic validator rejects all
four keys, so operators must upgrade STD before the notifier.

### 7.1 Design principle reconciliation

This release deliberately softens principles previously stated in
§1.3:

- "No state." → "No runtime state." Configuration is now loaded from
  YAML at startup. Per-event state still does not exist.
- "All configuration is via environment variables." → no longer
  literally true. Env vars + labels remain the default, with a narrow
  exception for interpreter YAMLs.
- "Opt-in per container." → still the default, but STD reporting can
  be flipped to per-host opt-out via `STD_REPORT_ALL_CONTAINERS`. DNS
  and other side-effect notifiers remain per-container opt-in.

§1.3 has been updated to reflect all three softenings.

### 7.2 STD reporting opt-out mode (`STD_REPORT_ALL_CONTAINERS`)

A single env var flips STD reporting from per-container opt-in to
per-host opt-out.

- **STD only.** The env var affects only the STD notifier dispatch.
  The DNS notifier (and any future notifier that creates external
  side effects) continues to require explicit per-container opt-in
  via `dockernotifier.notifiers=...`.
- **Per-host, not per-container.** The env var is read once at
  startup on each notifier instance. There is intentionally no
  per-container override label — that would defeat the purpose.
- **Running containers only.** Behavior matches existing dispatch:
  the boot pass and periodic refresh loop iterate
  `client.containers.list()`. Stopped containers are not retroactively
  reported.
- Truthy values: `true`, `1`, `yes` (case-insensitive). Anything
  else (including unrecognized strings like `maybe`) is treated as
  off; unrecognized values log a single warning at startup.
- When on, every running container on the host is reported to STD
  on boot, on watched Docker events, and on each periodic refresh
  tick — regardless of whether the container's
  `dockernotifier.notifiers` label includes
  `service-tracker-dashboard` (or even exists at all).
- `dockernotifier.std.*` labels on individual containers are still
  honored. Containers without those labels are reported with the
  minimum information available; STD's wire contract makes most
  fields optional and applies its own defaults.
- A container with `dockernotifier.notifiers=dns` only (no STD
  opt-in) AND the env var set: STD fires (env-var path) **and** DNS
  fires (label path). The env var adds STD; it does not subtract
  anything.
- Wire contract unchanged. STD receives identical
  `/api/v1/register` payloads regardless of whether the trigger came
  from a label or from the env var.

Out of scope: per-container opt-out (a label like
`dockernotifier.std.skip=true` to suppress reporting even when the
env var is set), changing DNS opt-in semantics, reporting
non-running containers.

### 7.3 Network & port capture

Container network membership and port information are read directly
from the Docker API and forwarded to STD as canonical fields, so
STD's UI can render badges/links without re-reading the Docker
socket itself. Pure capture — no interpretation, no derived
semantics.

Captured fields (added to the base kwargs contract; see §3.3 table):

- `networks` — list of `{"name": str, "aliases": [str, ...]}`. One
  entry per Docker network the container is on. Read from
  `container.attrs["NetworkSettings"]["Networks"]`. Aliases is an
  empty list (not null) when a network has no aliases.
- `exposed_ports` — list of `"<port>/<proto>"` strings. Read from
  `container.attrs["Config"]["ExposedPorts"]`. Just the keys.
- `published_ports` — list of `{"container_port": int, "protocol":
  str, "host_ip": str, "host_port": int}`. One entry per
  `(container_port, host_port)` binding. Read from
  `container.attrs["NetworkSettings"]["Ports"]`. Entries with a null
  binding list (exposed-but-not-published) are skipped.

Coercion at the boundary:

- `host_port` arrives from Docker as a string (`"5173"`); coerced
  to `int`.
- `container_port` is parsed from the `"<port>/<proto>"` key and
  cast to `int`.
- `protocol` is the string after the slash (typically `"tcp"` or
  `"udp"`), kept as-is.

Empty values are emitted as explicit empty lists, not null. This
lets STD's UI distinguish "we know there's nothing" from "the
notifier hasn't reported yet" (where the field is absent / null).
The STD notifier's `_PASSTHROUGH` set covers all three new fields;
no translation is needed because they are already in canonical
shape.

Only the STD notifier consumes these fields today. The DNS notifier
receives them through `**kwargs` and ignores them. Storing them in
`base_kwargs` rather than as STD-specific extras keeps them
available for any future notifier (e.g. a Traefik-config emitter)
without rerunning the Docker API call.

Since v0.6.0 each item may also carry `driver`, `ip_address`,
`ipv6_address` and `mac_address` (STD v0.13.0+; see §9.5). Still out of
scope: gateways and other per-network detail;  per-host filtering of which networks to
report; sending the data anywhere besides STD.

### 7.4 YAML interpreter mechanism

A YAML-driven interpreter layer reads labels written by third-party
tools (Traefik, Dockflare, ...) and emits structured exposure
observations to STD as `exposure_observations`. Eliminates the need
for operators to duplicate hostnames into
`dockernotifier.std.internalurl` when the same fact is already
encoded in their Traefik/Dockflare labels.

Goals:

- Translate third-party label schemes into a uniform shape STD
  understands, without operators having to fork the notifier for
  each new tool.
- Ship sensible defaults for the two tools the maintainer actually
  runs (Traefik, Dockflare).
- Offer operators a path to add new interpreters without rebuilding
  the image: drop a YAML in a mounted directory.
- Maintain a community-reference directory in the repo for sharing
  contributed interpreters.

Loader (`interpreter_loader.py`):

- `load_interpreters()` returns a `LoadResult(interpreters, ...)`
  containing the compiled interpreters and a flag indicating whether
  any directories were even found.
- `evaluate(interpreters, labels)` runs every interpreter against a
  container's labels and returns the concatenated list of emitted
  observations.
- `/app/interpreters/builtin/` is read first. Then
  `/app/interpreters/user/` — user files with a `name:` matching a
  builtin override the builtin and the override is logged.
- Files that fail YAML parsing, validation, or regex compilation
  log a warning and are skipped. The loader does not raise; bad
  files do not block startup.
- Loaded interpreters are stored in a module-level dict keyed by
  name. Not re-read per event. The debug-only
  `INTERPRETER_RELOAD_ON_EACH_EVENT=true` env var re-reads both
  directories on every dispatch — useful when iterating on a YAML,
  not for production.

Wire emission: the STD notifier passes `exposure_observations`
through unchanged via `_PASSTHROUGH`. The value is one of:

- A **list** (possibly empty) — emitted when at least one
  interpreter is loaded. An empty list means "interpreters ran and
  nothing matched"; STD interprets this as "clear all exposure rows
  for this container."
- **`None`** — emitted when no interpreters are loaded (empty dirs
  or all failed validation). STD treats null as "no update;
  preserve existing exposure rows." This distinction matters when
  an operator disables interpreters at runtime — STD doesn't
  suddenly forget exposure data.

The STD notifier's `_to_canonical` filter drops `None` values from
outgoing payloads, so `None` becomes "field absent" on the wire.

Baked-in interpreters (`/app/interpreters/builtin/`):

- `traefik.yml` — regex-match flavor. Captures router names, reads
  the rule for `Host(...)`, reads `tls` and `entrypoints`. Emits
  one observation per router.
- `dockflare.yml` — fixed-key match (`dockflare.enable=true`).
  Reads `dockflare.hostname`, optional `dockflare.access.policy`
  and `dockflare.access.group`. Emits a single observation with
  `tls: true` (Cloudflare Tunnel implies HTTPS) and an `auth`
  string of the form `cloudflare_access:<policy>` (or `null` if no
  policy is set, thanks to the null-propagation rule).

Community-reference directory (`docs/community-interpreters/`):

- `README.md` — explains the directory, the format, and the
  explicit non-guarantee.
- `traefik.yml`, `dockflare.yml` — reference copies of the
  builtins. Operators starting a new interpreter from scratch read
  these to see the format in practice.
- `template.yml` — heavily annotated skeleton.

PRs that add new interpreters are welcome. The maintainer does not
QA every contribution — examples may or may not work for a given
operator's setup. Operators adapt and mount as needed.

The full YAML format reference (match flavors, extract semantics,
emit substitution rules, null propagation) lives in §11.

Out of scope: reloading interpreters at runtime without notifier
restart (`INTERPRETER_RELOAD_ON_EACH_EVENT` is a debugging
affordance, not a feature); per-container interpreter selection;
per-host curation of which YAMLs apply (mount different files on
different hosts is the answer); network-membership-based matching
inside the notifier (STD's synthesizer handles that on its side);
a web UI for managing interpreters; validating emit outputs against
STD's `ExposureObservation` schema beyond basic structure.

### 7.5 Dependencies

- Hard pairing: **STD v0.6.0** must be deployed before notifier
  v0.4.0 is rolled out. STD v0.5.x's strict pydantic validator
  rejects payloads carrying `networks`, `exposed_ports`,
  `published_ports`, or `exposure_observations`.

---

## 8. Versioning, Branches, and Releases

- `main` is the default branch and the source of truth for releases.
- All work happens on `dev`. PR `dev` → `main` when ready to release.
- Branch protection (ruleset "Require PR for Main"): require PR, block
  force-push, block deletion, and require green checks — `build` plus the
  `CI` workflow's `Lint`, `Config validation`, `Compose validation`, and
  CodeQL (`code-checkin-and-pr` standard; see `standards.md`).
- The version lives in the bare-semver `VERSION` file at the repo root;
  `main.py` logs it at startup, and the publish workflow fails a release
  whose tag (minus `v`) differs from it.
- Images publish to `ghcr.io/crzykidd/docker-api-notifier` only. Docker
  Hub (`crzykidd/docker-api-notifier`) is frozen at v0.4.2, its final
  release (that image logged a "moved to GHCR" notice at startup).
- Image tags follow `.github/workflows/docker-publish.yml`:
  - push to `dev` → `:dev` and `:sha-<short>`
  - push to `main` → `:latest` and `:sha-<short>`
  - GitHub Release published → `:latest`, `:<semver>`, `:<major>`
- `.github/workflows/retention.yml` prunes GHCR: keeps the newest 30
  `:sha-*` and 15 semver versions; never deletes `:latest`, `:dev`, `:X`,
  or untagged manifests.
- Releases follow the `release-prep-and-cut` standard: `/release-prep
  <version>` on `dev` (bump `VERSION`, roll CHANGELOG, sync docs, open the
  PR) → human merge + green `main` build → `/release-cut <version>` (tag
  `v<version>` on `main`, publish the GitHub release with the CHANGELOG
  section as its body).

---

## 9. Cross-Repo Coordination

This project is paired with
[service-tracker-dashboard](https://github.com/crzykidd/service-tracker-dashboard).

### 9.1 Contract ownership

STD owns the wire contract for the register endpoint. The notifier is
a producer — it sends what STD documents. Wire-format changes start in
STD; the notifier follows.

### 9.2 Release ordering for the v0.5.0 / v0.3.0 cycle

1. STD v0.5.0 ships with `/api/v1/register` (canonical keys) and the
   compat shim on `/api/register` (legacy keys, deprecated).
2. Notifier v0.3.0 ships with canonical keys against
   `/api/v1/register`.
3. STD v0.6.0 (later) removes `/api/register` and the compat shim.

Operators must upgrade the notifier to v0.3.0+ before STD v0.6.0.

### 9.3 Release ordering for the v0.6.0 / v0.4.0 cycle

1. STD v0.6.0 ships with `networks`, `exposed_ports`,
   `published_ports`, and `exposure_observations` accepted on
   `/api/v1/register`, plus the synthesizer that turns observations
   into rendered exposure rows.
2. Notifier v0.4.0 ships emitting all four fields and loading the
   YAML interpreter layer that produces `exposure_observations`.

If notifier v0.4.0 is deployed against STD v0.5.x, STD's strict
pydantic validator rejects the payload (unknown keys). Operators
must upgrade STD before the notifier.

### 9.4 Running image (`image_info`) — notifier v0.5.0 / STD v0.12.0+

STD 0.12.0 (API revision 5) checks moving tags (`latest`, `stable`)
against the registry's current digest. Only the notifier knows the
digest the container actually runs, so it sends an optional
`image_info` object on `/api/v1/register`:

| Field | Source | Limit |
|---|---|---|
| `id` | `container.attrs["Image"]` (the image id) | 100 |
| `repo_digests` | `images.get(id).attrs["RepoDigests"]`, raw; malformed items dropped | 20 items, each `^[^@\s]{1,255}@sha256:[0-9a-f]{64}$` |
| `created` | image `Created` | 64 |
| `version` / `revision` / `source` | OCI labels `org.opencontainers.image.version` / `.revision` / `.source` | 128 / 128 / 512 |

`None` values and empty lists are omitted. STD's reading: absent or
`null` = keep stored values; present = replace (omitted fields are
cleared). The image is resolved **by id, not tag**, so a pulled-but-not-
recreated container still reports the digest it really runs. Lookups are
best effort (a pruned image or API error means no `image_info`, never a
failed register) and cached by image id.

**Capability gate.** STD's schema is `extra="forbid"`, so the field is
sent only when `GET <STD_URL>/api/v1/meta` (unauthenticated; returns
`std_version`, `api_revision`, `features`) lists `"image_info"`. A 404
(STD < 0.10.0), a connection error or a bad body means "not supported".
The answer is cached (guarded by a lock; the refresh thread and event
loop both register) and re-checked when the `X-STD-API-Revision`
response header changes, after a register 400 that blames `image_info`
(`unknown_keys` contains it, or a `details[].loc[0]` is `image_info`;
the register is retried once without it), and, while the last check
failed, at most every 5 minutes. STD's version and API revision are
logged at startup and when they change; "does not accept image_info" is
logged once. `std_status()` exposes the cached state.

Opt-out: `STD_SEND_IMAGE_INFO=false`. DNS never receives `image_info`.

**Pairing:** notifier v0.5.0 ↔ STD v0.12.0+. STD ships first (it has);
older STD keeps working because the field is simply not sent.

The gate is generalized per feature (`feature_supported(name)`; `image_info_supported()`
is a thin wrapper) and rejections are tracked per feature and API revision.

### 9.5 Network details (`networks[]` extras) — notifier v0.6.0 / STD v0.13.0+

STD 0.13.0 accepts four optional keys on each `networks` item and
advertises the feature `network_details` in `/api/v1/meta`. The wire
shape is `{"name", "aliases", "driver", "ip_address", "ipv6_address",
"mac_address"}`; STD forbids any other key, and answers 400 for the whole
register on an invalid value, so the notifier validates locally: IPs via
`ipaddress` (right family), MAC `xx:xx:xx:xx:xx:xx`, driver at most 32
characters; empty or invalid values are left out of the item.

- IP/IPv6/MAC come from `NetworkSettings.Networks[name]`
  (`IPAddress`, `GlobalIPv6Address`, `MacAddress`); the driver from
  `container.client.networks.get(NetworkID).attrs["Driver"]`, cached per
  `NetworkID` (bounded). A failed lookup omits only the driver.
- Details are collected only for containers STD will receive (DNS-only
  hosts make no extra Docker calls). The gate lives in the STD notifier:
  `register` reduces items to `{name, aliases}` when `network_details` is
  unsupported or `STD_SEND_NETWORK_DETAILS=false`.
- A 400 is attributed to `network_details` only from `details[].loc`
  (`["networks", i, <one of the four keys>, ...]`). An older STD lists just
  `"networks"` in `unknown_keys`; that is never acted on. The retry strips
  the four keys from every item, keeping `name` and `aliases`.
- `/healthz` reports `features_supported` per gated feature.

**Pairing:** notifier v0.6.0 ↔ STD v0.13.0+; STD shipped first.

**HTTP behavior (both notifiers).** Retries cover connection errors,
timeouts and 5xx only; a 4xx raises immediately. All outbound requests
use a 10 s timeout (`retry.REQUEST_TIMEOUT_SECONDS`).

### 9.6 Docker healthcheck (`docker_health`) — notifier v0.8.0 / STD v0.14.0+

STD 0.14.0 (API revision 9) accepts an optional `docker_health`, one of
`starting`, `healthy`, `unhealthy`, `none`, and advertises the feature
`docker_health` in `/api/v1/meta`. STD fails its Container check on
`unhealthy`. Absent or `null` means "not reported" (STD keeps the stored
value), so a container with no healthcheck is sent as the explicit string
`none`, never null.

- Source: `container.attrs["State"]["Health"]["Status"]`; no `Health` key,
  or an unrecognized status, gives `none` (unknown values logged once at
  debug).
- Gate: `register` drops the key unless `feature_supported("docker_health")`;
  a 400 blaming it (`unknown_keys` or `details[].loc[0]`) retries once
  without it and records the rejection per API revision. DNS never
  receives it.
- Events: Docker emits `health_status: <status>` (older/newer versions
  differ on the space) **only when the status changes** (moby
  `daemon/health.go`, `handleProbeResult`), so no dedupe state is kept.
  `main._normalize_action` maps any `health_status…` action to
  `health_status`, which is in the STD triggers only. `exec_start` /
  `exec_die` are deliberately not watched (healthchecks emit them
  constantly). The 60 s refresh loop remains the safety net.
- No new socket-proxy permission: events and container inspect are
  already required.

**Pairing:** notifier v0.8.0 ↔ STD v0.14.0+; STD shipped first.

---

## 10. Open Questions

- **Test coverage.** *Resolved:* a `pytest` suite under `tests/` fakes
  the Docker client and HTTP layer; CI runs it as the `Test` job. Grow
  it as behavior is added.
- **Health check of notifier itself.** *Resolved* in v0.5.0 by the
  `/healthz` endpoint (§4.2) and the image `HEALTHCHECK`.
- **Backoff state across restarts.** Retry state is in-process. If the
  notifier crashes mid-burst it loses its retry queue. Probably
  acceptable for a homelab; flag for review if scale grows.
- **New notifier targets.** Likely candidates if needed: Slack, Discord,
  ntfy, generic webhook. Each one is ~1 module under `notifiers/` plus
  env vars.

---

## 11. YAML Interpreter Format Reference

This is the format contract for YAML interpreter files loaded by
`interpreter_loader.py`. Community contributors and operators
writing their own interpreters should treat this section as
authoritative. See §7.4 for the surrounding release notes and
design intent.

### 11.1 File structure

One file per interpreter, one interpreter per file. Top-level keys:

```yaml
name: <identifier>          # required
description: <free text>    # optional
match:                      # required, exactly one flavor
  any_label_key_matches: '<regex with named captures>'
  # or
  label_key: '<exact key>'
  label_value_equals: '<value>'   # optional, case-insensitive
extract:                    # required (may be empty)
  <local_var>:
    from_label: '<key, may reference {captures}>'
    value_pattern: '<regex over the label value>'   # optional
    capture: '<named group from value_pattern>'      # optional
    coerce: bool | int                               # optional
    default: <value if missing or extraction fails>  # optional
emit:                       # required
  layer: <required string>
  <field>: '<literal or {local_var}>'
  details:
    <field>: '<literal or {local_var}>'
```

### 11.2 Match

- `any_label_key_matches` — regex applied to every label key on the
  container with `fullmatch`. Named captures `(?P<name>...)` become
  available in `extract` via `{name}` substitution. If multiple
  label keys match, the interpreter fires once per match — useful
  for tools that namespace per-router (Traefik).
- `label_key` + optional `label_value_equals` — fires once if the
  exact label key exists. With `label_value_equals`, the value is
  compared case-insensitively after stripping.

A single interpreter must pick exactly one flavor.

### 11.3 Extract

Each entry defines a local variable. The notifier:

1. Substitutes `{capture}` placeholders in `from_label` with values
   from the match step.
2. Looks up that label key on the container.
3. If a `value_pattern` is set, runs `re.search` over the value. If
   `capture` is set, the named group is used; otherwise the whole
   match is the result.
4. Applies `coerce` (`bool` or `int`). Boolean truthy strings are
   `true`, `1`, `yes` (case-insensitive). Failed int coercion falls
   back to `default`.
5. If anything in steps 2–4 fails (label missing, pattern doesn't
   match, capture missing), the variable takes its `default` (or
   `None` if no default was set).

### 11.4 Emit

Each key in `emit` becomes a field on the resulting observation.
String values may reference `{local_var}` placeholders from the
extract step.

Null propagation rules:

- A **bare** placeholder like `'{var}'` resolves to the variable's
  value verbatim — bools stay bools, ints stay ints, lists stay
  lists, `None` passes through as `None`.
- A **mixed** template like `'cloudflare_access:{policy}'` is built
  by string concatenation. If any referenced variable is `None`,
  the whole field resolves to `None` (rather than substituting the
  literal string `"None"`).

`emit.layer` is required and identifies the source tool on the wire.
All other emit fields are optional; STD treats missing fields as
"no information."
