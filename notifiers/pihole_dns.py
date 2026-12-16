"""
Pi-hole v6 DNS backend: local CNAME records through the REST API.

Pi-hole v6 only (the v5 `admin/api.php` API is not supported). Records live
in the config key `dns.cnameRecords` as `"<cname>,<target>,<ttl>"` strings;
there is no in-place update (replace = DELETE then PUT) and no comment
field, so "ours" is decided by the target ending in `.<docker_domain>`.

Every `cnameRecords` change restarts pihole-FTL (DNS, the API and the web UI
are down for about a second). So:

  * at boot (`begin_boot()` .. `end_boot()`) every write uses
    `restart=false` and one `restartdns` is sent at the end;
  * a marker file in `/config` records "changes saved but not applied", so a
    run that died before restarting is finished by the next boot;
  * live events write with `restart=true` and never poll for the restart.

Live-tested facts are in docs/decisions.md.
"""

import os
import time
from urllib.parse import quote

import requests

import dns_backends
import health
from dns_backends import DnsBackend, ExistingRecord, register_backend_type
from logging_setup import get_logger
from retry import REQUEST_TIMEOUT_SECONDS, with_retry

logger = get_logger("pihole_dns")

DNS_TTL = 300
MARKER_PATH = "/config/pihole-restart-pending"

# After `restartdns` (or a restart=true write) FTL goes down about a second
# later, so polling straight away would see the old process still answering.
RESTART_GRACE_SECONDS = 3
RESTART_POLL_INTERVAL = 1
RESTART_POLL_TIMEOUT = 60
SHUTDOWN_TIMEOUT = 3

_CNAME_PATH = "/api/config/dns/cnameRecords"
_HOSTS_PATH = "/api/config/dns/hosts"

_SUFFIXES = ("/admin", "/api")


def normalize_base_url(raw):
    """Pi-hole base URL: strip trailing `/`, `/admin` and `/api` (in any
    order), keep a reverse-proxy prefix."""
    url = str(raw or "").strip().rstrip("/")
    changed = True
    while changed:
        changed = False
        for suffix in _SUFFIXES:
            if url.lower().endswith(suffix):
                url = url[: -len(suffix)].rstrip("/")
                changed = True
    return url


def _norm(name):
    return str(name or "").strip().rstrip(".").lower()


class PiholeError(Exception):
    """A Pi-hole API problem with a message safe to log (no secrets)."""


def _send_once(method, url, headers, params, json_body, timeout):
    response = requests.request(
        method, url, headers=headers, params=params, json=json_body, timeout=timeout,
    )
    if response.status_code >= 500:
        response.raise_for_status()  # retried by with_retry
    return response


_send = with_retry(_send_once)


def _api_message(response):
    try:
        err = response.json().get("error") or {}
        return str(err.get("hint") or err.get("message") or "")
    except Exception:
        return ""


class PiholeBackend(DnsBackend):
    """Pi-hole v6 (session id in the `X-FTL-SID` header)."""

    name = "pihole"

    def __init__(self, url, password):
        super().__init__(normalize_base_url(url))
        self._password = password
        self._sid = None
        self._boot = False

    # --- HTTP plumbing ---------------------------------------------------------

    def _login(self, timeout=REQUEST_TIMEOUT_SECONDS, retry=True):
        send = _send if retry else _send_once
        response = send("POST", self.base_url + "/api/auth", None, None,
                        {"password": self._password}, timeout)
        if response.status_code == 429:
            raise PiholeError("Pi-hole login is rate limited (429)")
        try:
            session = response.json().get("session") or {}
        except ValueError:
            session = {}
        if response.status_code != 200 or not session.get("valid") or not session.get("sid"):
            raise PiholeError(
                f"Pi-hole login failed (HTTP {response.status_code}); check PIHOLE_PASSWORD"
            )
        self._sid = session["sid"]

    def _hint(self, path, response):
        status = response.status_code
        detail = _api_message(response)
        if status == 403 and path.startswith("/api/config"):
            return ("Pi-hole refused the config change (403). An app password needs "
                    "webserver.api.app_sudo=true on the Pi-hole; or use the admin password")
        if status == 403 and path.startswith("/api/action"):
            return ("Pi-hole refused the restart (403). Set "
                    "webserver.api.allow_destructive=true on the Pi-hole")
        return f"Pi-hole {path.split('?')[0]} returned HTTP {status}" + (f": {detail}" if detail else "")

    def _call(self, method, path, *, params=None, ok=(200,), timeout=REQUEST_TIMEOUT_SECONDS,
              retry=True, tolerate=()):
        """One API request with the session; re-login once on 401.

        Returns the response when its status is in `ok` or `tolerate`; raises
        PiholeError otherwise. Connection errors / 5xx raise requests errors
        (after retries when `retry`).
        """
        send = _send if retry else _send_once
        for attempt in (1, 2):
            if not self._sid:
                self._login(timeout, retry)
            response = send(method, self.base_url + path, {"X-FTL-SID": self._sid},
                            params, None, timeout)
            if response.status_code == 401 and attempt == 1:
                self._sid = None
                continue
            break
        if response.status_code in ok or response.status_code in tolerate:
            return response
        raise PiholeError(self._hint(path, response))

    # --- marker ------------------------------------------------------------------

    @staticmethod
    def _marker_exists():
        return os.path.exists(MARKER_PATH)

    @staticmethod
    def _set_marker():
        try:
            with open(MARKER_PATH, "w") as f:
                f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
        except OSError as e:
            logger.warning(
                f"Pi-hole: cannot write {MARKER_PATH} ({e.__class__.__name__}); a restart "
                "left pending by a crash will not be retried. Mount /config to keep it"
            )

    @staticmethod
    def _clear_marker():
        try:
            os.remove(MARKER_PATH)
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning(f"Pi-hole: cannot remove {MARKER_PATH}: {e.__class__.__name__}")

    # --- lookups -----------------------------------------------------------------

    def _lookup(self, fqdn, docker_domain):
        """Records at `fqdn` as `ExistingRecord`s plus the raw CNAME entries
        for it. Raises on any failure."""
        domain = _norm(docker_domain)
        body = self._call("GET", _CNAME_PATH).json()
        raw_entries = body["config"]["dns"]["cnameRecords"]
        found, raws = [], []
        for raw in raw_entries:
            parts = [p.strip() for p in str(raw).split(",")]
            if len(parts) < 2 or _norm(parts[0]) != _norm(fqdn):
                continue
            ttl = None
            if len(parts) > 2 and parts[2].isdigit():
                ttl = int(parts[2])
            owned = bool(domain) and _norm(parts[1]).endswith("." + domain)
            found.append(ExistingRecord("CNAME", parts[1], ttl, owned=owned))
            raws.append(str(raw))
        body = self._call("GET", _HOSTS_PATH).json()
        for raw in body["config"]["dns"]["hosts"]:
            tokens = str(raw).split()
            if len(tokens) >= 2 and any(_norm(t) == _norm(fqdn) for t in tokens[1:]):
                found.append(ExistingRecord("AAAA" if ":" in tokens[0] else "A",
                                            tokens[0], None, owned=False))
        return found, raws

    # --- writes ------------------------------------------------------------------

    def _put_cname(self, entry, restart):
        # 400 "Item already present" = a retry or a race already did it.
        return self._call(
            "PUT", f"{_CNAME_PATH}/{quote(entry, safe='')}",
            params={"restart": "true" if restart else "false"},
            ok=(200, 201, 204), tolerate=(400,),
        )

    def _delete_cname(self, entry):
        # 404 = already gone.
        self._call("DELETE", f"{_CNAME_PATH}/{quote(entry, safe='')}",
                   params={"restart": "false"}, ok=(200, 204), tolerate=(404,))

    def register(self, *, container_fqdn, zone=None, value, docker_domain=None, **kwargs):
        """Create/replace the local CNAME. Never raises."""
        container_name = kwargs.get("container_name", "<unknown>")
        mode = self.overwrite_mode
        entry = f"{container_fqdn},{value},{DNS_TTL}"
        try:
            try:
                existing, old_raws = self._lookup(container_fqdn, docker_domain)
            except Exception as e:
                err = RuntimeError(f"record lookup failed, not writing ({health.sanitize_error(e)})")
                logger.error(f"Pi-hole lookup for {container_fqdn} failed; not writing: "
                             f"{health.sanitize_error(e)}")
                self.record_error(err)
                return

            action = dns_backends.decide(mode, existing, value, DNS_TTL)
            if action == dns_backends.NOOP:
                logger.debug(f"Pi-hole record {container_fqdn} already points at {value}; unchanged")
                self.record_success()
                return
            if action == dns_backends.SKIP:
                self.record_skip(container_fqdn, "is " + "; ".join(
                    f"{r.type} -> {r.target}" + ("" if r.owned else " (not created by the notifier)")
                    for r in existing))
                return

            local_a = [r for r in existing if r.type in ("A", "AAAA")]
            if local_a:
                logger.warning(
                    f"Pi-hole: {container_fqdn} also has a local DNS record "
                    f"({local_a[0].target}); the CNAME takes precedence and that record "
                    "stops being served for this name"
                )

            replacing = bool(old_raws)
            if self._boot:
                if not self._marker_exists():
                    self._set_marker()
            elif replacing and not self._marker_exists():
                self._set_marker()  # DELETE is saved unapplied until the PUT restarts

            for raw in old_raws:
                self._delete_cname(raw)
            response = self._put_cname(entry, restart=not self._boot)
            duplicate = response.status_code == 400
            if not self._boot and not duplicate:
                # restart=true applied everything saved so far, incl. any pending.
                self._clear_marker()
            logger.info(f"DNS record {container_fqdn} CNAME {value}: set (pihole)")
            self.record_success()
        except Exception as e:
            logger.error(f"Pi-hole update failed for {container_name}: {health.sanitize_error(e)}")
            self.record_error(e)

    # --- boot transaction ----------------------------------------------------------

    def begin_boot(self):
        self._boot = True

    def end_boot(self):
        self._boot = False
        if not self._marker_exists():
            return
        logger.info("Pi-hole: applying saved DNS changes with one restart")
        try:
            self._restart_dns(timeout=REQUEST_TIMEOUT_SECONDS, retry=False)
            self._wait_until_up()
        except Exception as e:
            logger.error(f"Pi-hole restart after boot failed (will retry at next start): "
                         f"{health.sanitize_error(e)}")
            self.record_error(e)
            return
        self._clear_marker()
        self.record_success()

    def _restart_dns(self, timeout, retry):
        try:
            self._call("POST", "/api/action/restartdns", timeout=timeout, retry=retry)
            return True
        except requests.RequestException as e:
            # FTL kills itself before replying: a reset/closed connection is
            # the expected shape of "sent". Confirmed by polling.
            logger.debug(f"Pi-hole restartdns: {e.__class__.__name__} (treated as sent)")
            return False

    def _wait_until_up(self):
        time.sleep(RESTART_GRACE_SECONDS)
        deadline = time.monotonic() + RESTART_POLL_TIMEOUT
        while True:
            try:
                response = _send_once("GET", self.base_url + "/api/auth",
                                      {"X-FTL-SID": self._sid or ""}, None, None, 3)
                if response.status_code in (200, 401):
                    return
            except requests.RequestException:
                pass
            if time.monotonic() >= deadline:
                raise PiholeError(
                    f"Pi-hole did not answer within {RESTART_POLL_TIMEOUT}s after restartdns")
            time.sleep(RESTART_POLL_INTERVAL)

    # --- shutdown -------------------------------------------------------------------

    def shutdown(self):
        """SIGTERM / exit: finish a pending restart once (no polling), then
        log out. Bounded to a few seconds; never raises."""
        try:
            if self._marker_exists():
                try:
                    if self._restart_dns(timeout=SHUTDOWN_TIMEOUT, retry=False):
                        self._clear_marker()
                except Exception as e:
                    logger.warning(f"Pi-hole: restart at shutdown not sent: "
                                   f"{health.sanitize_error(e)}")
            if self._sid:
                _send_once("DELETE", self.base_url + "/api/auth",
                           {"X-FTL-SID": self._sid}, None, None, SHUTDOWN_TIMEOUT)
                self._sid = None
        except Exception as e:
            logger.debug(f"Pi-hole shutdown: {health.sanitize_error(e)}")


register_backend_type("pihole", "PIHOLE_URL", "PIHOLE_PASSWORD", PiholeBackend)
