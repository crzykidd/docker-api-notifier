"""
DNS backends: the pluggable list behind the `dns` notifier.

One notifier can drive several DNS servers at once (Technitium and Pi-hole) from the same container labels. This module owns:

  * `DnsBackend`  - the interface every backend implements;
  * the registry  - `register_backend_type()` maps a backend name to its
    env vars and a factory; backend modules call it at import;
  * `resolve_backends()` - env -> list of active backend objects;
  * `register_all()` / `begin_boot_all()` / `end_boot_all()` /
    `shutdown_all()` - fan-out helpers that never let one backend's
    failure stop the others.

Env resolution (per backend type):
  1. the backend's own vars (`TECHNITIUM_URL` + `TECHNITIUM_API_TOKEN`);
  2. the legacy pair `DNS_SERVER_URL` + `DNS_SERVER_API_TOKEN`, which
     feeds the backend named by `DNS_SERVER_TYPE` (unset / `technitium*`
     / anything unrecognised -> technitium; `pihole` / `pi-hole` ->
     pihole). The backend's own vars win when both are set.

Credentials are passed to the backend constructor; a backend never reads
env inside `register()`.
"""

import os
from dataclasses import dataclass
from typing import Callable, Optional

import health
from logging_setup import get_logger

logger = get_logger("dns_backends")

LEGACY_URL_VAR = "DNS_SERVER_URL"
LEGACY_SECRET_VAR = "DNS_SERVER_API_TOKEN"
LEGACY_TYPE_VAR = "DNS_SERVER_TYPE"


# --- overwrite policy (DNS_OVERWRITE) ------------------------------------------
#
# Backend-neutral. A backend looks up what already exists at the name, turns
# each record into an `ExistingRecord` (it alone knows how to tell whether the
# record is ours: `owned`), calls `decide()`, and acts on the answer. For a
# skip it calls `self.record_skip(...)` (a warning plus the /healthz counter,
# never an error).

OVERWRITE_VAR = "DNS_OVERWRITE"
MODE_ALL, MODE_OWNED, MODE_NEVER = "all", "owned", "never"
OVERWRITE_MODES = (MODE_ALL, MODE_OWNED, MODE_NEVER)

CREATE, NOOP, REPLACE, SKIP = "create", "noop", "replace", "skip"


@dataclass(frozen=True)
class ExistingRecord:
    """One record already present at the wanted name, as a backend saw it."""
    type: str            # "CNAME", "A", ...
    target: str = ""     # for a CNAME, its target; compared with `_norm_name`
    ttl: Optional[int] = None
    owned: bool = False  # created by this notifier (the backend's own rule)
    disabled: bool = False


def _norm_name(name):
    return str(name or "").strip().rstrip(".").lower()


def parse_overwrite_mode(raw):
    """DNS_OVERWRITE value -> mode. Unset/blank = `all`; a typo = `never`
    (a safety setting must not silently mean "overwrite everything")."""
    value = (raw or "").strip().lower()
    if not value:
        return MODE_ALL
    if value in OVERWRITE_MODES:
        return value
    logger.warning(
        f"{OVERWRITE_VAR}={raw!r} is not one of all, owned, never; "
        f"using 'never' (no existing DNS record will be changed)"
    )
    return MODE_NEVER


def decide(mode, existing, wanted_target, wanted_ttl):
    """What to do for a wanted CNAME given the records already at that name.

    Returns CREATE, NOOP, REPLACE or SKIP. `existing` is a list of
    `ExistingRecord` (empty = nothing at the name). Unknown modes behave
    as `never`.
    """
    existing = list(existing or [])
    if not existing:
        return CREATE
    cnames = [r for r in existing if str(r.type).upper() == "CNAME"]
    if len(cnames) == 1:
        r = cnames[0]
        if (_norm_name(r.target) == _norm_name(wanted_target)
                and r.ttl == wanted_ttl and not r.disabled):
            return NOOP
    if mode == MODE_ALL:
        return REPLACE
    if mode == MODE_OWNED and all(r.owned for r in existing):
        return REPLACE
    return SKIP


class DnsBackend:
    """Interface for one DNS server. Subclass and set `name`."""

    name = "base"
    overwrite_mode = MODE_ALL  # set by resolve_backends() from DNS_OVERWRITE

    def __init__(self, base_url):
        self.base_url = base_url

    def register(self, *, container_fqdn, zone, value, docker_domain=None, **base_kwargs):
        """Create/update the CNAME. Must never raise; records its own
        outcome with `record_success()` / `record_error()`."""
        raise NotImplementedError

    def begin_boot(self):
        """Called before the boot scan. Backends may start batching."""

    def end_boot(self):
        """Called after the boot scan (in a `finally`). Flush batches."""

    def shutdown(self):
        """Called on SIGTERM and normal exit. Flush/close anything open."""

    # Health: each backend reports under the notifier key "dns.<name>".
    def record_success(self):
        health.record_success(f"dns.{self.name}")

    def record_error(self, exc):
        health.record_error(f"dns.{self.name}", exc)

    def record_skip(self, fqdn, current):
        """An overwrite-mode skip: warn and count it. Not an error.
        `current` is a short text of where the name points now."""
        logger.warning(
            f"DNS {self.name}: not changing {fqdn} (DNS_OVERWRITE="
            f"{self.overwrite_mode}); it currently {current}"
        )
        health.record_skip(f"dns.{self.name}")


@dataclass(frozen=True)
class BackendType:
    name: str
    url_var: str
    secret_var: str
    factory: Callable  # factory(url, secret) -> DnsBackend


_REGISTRY = {}


def register_backend_type(name, url_var, secret_var, factory):
    """Make a backend resolvable from env. Called by backend modules."""
    _REGISTRY[name] = BackendType(name, url_var, secret_var, factory)


def _ensure_builtin():
    # Importing a backend module registers its type.
    from notifiers import pihole_dns, technitium_dns  # noqa: F401


def legacy_backend_name(raw):
    """DNS_SERVER_TYPE value -> (backend name, recognised?)."""
    value = (raw or "").strip().lower()
    if not value or value.startswith("technitium"):
        return "technitium", True
    if value in ("pihole", "pi-hole"):
        return "pihole", True
    return "technitium", False


def _get(env, name):
    return (env.get(name) or "").strip()


def resolve_backends(env=None):
    """Build the active backend list from env. Logs the result once.

    Never logs a secret. Returns a list (possibly empty) in registry order.
    """
    env = os.environ if env is None else env
    _ensure_builtin()

    legacy_url = _get(env, LEGACY_URL_VAR)
    legacy_secret = _get(env, LEGACY_SECRET_VAR)
    legacy_pair = bool(legacy_url and legacy_secret)
    if bool(legacy_url) != bool(legacy_secret):
        logger.warning(
            f"{LEGACY_URL_VAR} and {LEGACY_SECRET_VAR} must both be set; "
            "ignoring the incomplete pair"
        )

    legacy_name = None
    if legacy_pair:
        legacy_name, recognised = legacy_backend_name(env.get(LEGACY_TYPE_VAR))
        if not recognised:
            logger.warning(
                f"{LEGACY_TYPE_VAR}={env.get(LEGACY_TYPE_VAR)!r} is not recognised; "
                f"treating {LEGACY_URL_VAR} as a technitium server"
            )
        if legacy_name not in _REGISTRY:
            logger.warning(
                f"{LEGACY_TYPE_VAR} selects '{legacy_name}', which is not available "
                f"in this version; {LEGACY_URL_VAR} is ignored"
            )
            legacy_name = None

    mode = parse_overwrite_mode(env.get(OVERWRITE_VAR))
    logger.info(f"{OVERWRITE_VAR} mode: {mode}")

    backends = []
    for name, spec in _REGISTRY.items():
        url, secret = _get(env, spec.url_var), _get(env, spec.secret_var)
        if bool(url) != bool(secret):
            logger.warning(
                f"{spec.url_var} and {spec.secret_var} must both be set; "
                f"{name} is not active from them"
            )
        if url and secret:
            if legacy_name == name:
                logger.warning(
                    f"Both {spec.url_var}/{spec.secret_var} and "
                    f"{LEGACY_URL_VAR}/{LEGACY_SECRET_VAR} configure {name}; "
                    f"using {spec.url_var} and ignoring the {LEGACY_URL_VAR} pair"
                )
        elif legacy_name == name:
            url, secret = legacy_url, legacy_secret
        else:
            continue
        backend = spec.factory(url, secret)
        backend.overwrite_mode = mode
        backends.append(backend)

    if backends:
        shown = ", ".join(f"{b.name} ({b.base_url})" for b in backends)
        logger.info(f"DNS backends active: {shown}")
    else:
        logger.info("No DNS backend configured; the dns notifier has nothing to update")
    return backends


# --- fan-out helpers ---------------------------------------------------------

def register_all(backends, **kwargs):
    """Send one record to every backend; one failing never stops the rest."""
    for backend in backends:
        try:
            backend.register(**kwargs)
        except Exception as e:  # backends should not raise; belt and braces
            logger.error(
                f"DNS backend {backend.name} raised: {health.sanitize_error(e)}"
            )
            health.record_error(f"dns.{backend.name}", e)


def _call_all(backends, method):
    for backend in backends:
        try:
            getattr(backend, method)()
        except Exception as e:
            logger.error(
                f"DNS backend {backend.name} {method}() failed: {health.sanitize_error(e)}"
            )


def begin_boot_all(backends):
    _call_all(backends, "begin_boot")


def end_boot_all(backends):
    _call_all(backends, "end_boot")


def shutdown_all(backends):
    """Idempotent: SIGTERM and the normal-exit path may both call it."""
    for backend in backends:
        if getattr(backend, "_shutdown_called", False) is True:
            continue
        try:
            backend._shutdown_called = True
        except Exception:
            pass
        _call_all([backend], "shutdown")
