from datetime import datetime

import requests

import dns_backends
import health
from dns_backends import DnsBackend, ExistingRecord, register_backend_type
from logging_setup import get_logger
from retry import REQUEST_TIMEOUT_SECONDS, with_retry

logger = get_logger("dns_notifier")


@with_retry
def _do_dns_update(dns_url, params):
    response = requests.get(dns_url, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response


DNS_TTL = 300
_ADD_PATH = "/api/zones/records/add"
_GET_PATH = "/api/zones/records/get"


def normalize_base_url(raw):
    """Technitium base URL from an operator value.

    Accepts the base (`http://dns:5380`) or the old full add URL
    (`.../api/zones/records/add`); trailing slashes are dropped. Any other
    path (a reverse-proxy prefix) is preserved.
    """
    url = str(raw or "").strip().rstrip("/")
    if url.endswith(_ADD_PATH):
        url = url[: -len(_ADD_PATH)].rstrip("/")
    return url


def _norm(name):
    return str(name or "").strip().rstrip(".").lower()


OWNED_COMMENT_PREFIX = "Added by docker-api-notifier"


def _lookup_records(base_url, token, fqdn, zone):
    """Records currently at `fqdn`, as `ExistingRecord`s. Raises on any
    problem (connection error, non-200, `status != "ok"`, odd payload).

    Uses Technitium's `records/get`. Callers must never log the raw
    exception: the token rides in the query string.
    """
    response = requests.get(
        base_url + _GET_PATH,
        params={"token": token, "domain": fqdn, "zone": zone},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    body = response.json()
    if body.get("status") != "ok":
        raise RuntimeError(body.get("errorMessage") or f"status {body.get('status')}")
    found = []
    for r in body["response"]["records"]:
        if _norm(r.get("name")) != _norm(fqdn):
            continue
        rtype = str(r.get("type", ""))
        rdata = r.get("rData") or {}
        if rtype.upper() == "CNAME":
            target = rdata.get("cname", "")
        else:  # A/AAAA/...: a printable value for the warning only
            target = next((str(v) for v in rdata.values()), "")
        found.append(ExistingRecord(
            type=rtype,
            target=str(target),
            ttl=int(r["ttl"]) if r.get("ttl") is not None else None,
            owned=str(r.get("comments") or "").startswith(OWNED_COMMENT_PREFIX),
            disabled=bool(r.get("disabled", False)),
        ))
    return found


def _describe(records):
    return "; ".join(f"{r.type} -> {r.target}" + ("" if r.owned else " (not created by the notifier)")
                     for r in records)


def _is_already_exists(message):
    return "already exist" in str(message or "").lower()


class TechnitiumBackend(DnsBackend):
    """Technitium DNS Server (HTTP API, token in the query string)."""

    name = "technitium"

    def __init__(self, url, token):
        super().__init__(normalize_base_url(url))
        self._token = token

    def register(self, *, container_fqdn, zone, value, docker_domain=None, **kwargs):
        """
        Register a CNAME with Technitium DNS. Never raises.

        Accepts the common notifier base kwargs contract via **kwargs;
        container_name, docker_host, and stack_name are read out for
        log lines and the record comment. Unrecognised kwargs are
        ignored, which keeps the signature forward-compatible as the
        contract grows.
        """
        token = self._token
        container_name = kwargs.get("container_name", "<unknown>")
        docker_host = kwargs.get("docker_host", "<unknown>")
        stack_name = kwargs.get("stack_name")
        action = kwargs.get("action", "<unknown>")

        logger.debug(f'DNS notifier triggered for "{container_name}" due to "{action}"')

        timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S%z")
        if stack_name:
            comment = f"Added by docker-api-notifier for {container_name} (stack: {stack_name}) at {timestamp} for {docker_host}"
        else:
            comment = f"Added by docker-api-notifier for {container_name} at {timestamp} for {docker_host}"

        mode = self.overwrite_mode
        params = {
            "token": token,
            "domain": container_fqdn,
            "zone": zone,
            "type": "CNAME",
            "ttl": DNS_TTL,
            "overwrite": "true",
            "value": value,
            "comments": comment,
        }

        try:
            existing = _lookup_records(self.base_url, token, container_fqdn, zone)
        except Exception as e:
            if mode != dns_backends.MODE_ALL:
                # Fail closed: without a lookup we cannot tell what we would overwrite.
                err = RuntimeError(f"record lookup failed, not writing ({health.sanitize_error(e)})")
                logger.error(
                    f"DNS lookup for {container_fqdn} failed and DNS_OVERWRITE={mode}; "
                    f"not writing: {health.sanitize_error(e)}"
                )
                self.record_error(err)
                return
            logger.debug(f"DNS record lookup for {container_fqdn} failed, will add: {health.sanitize_error(e)}")
            existing = None  # fall through to the add, as before DNS_OVERWRITE

        if existing is not None:
            action_taken = dns_backends.decide(mode, existing, value, DNS_TTL)
            if action_taken == dns_backends.NOOP:
                logger.debug(f"DNS record {container_fqdn} already points at {value}; unchanged")
                self.record_success()
                return
            if action_taken == dns_backends.SKIP:
                self.record_skip(container_fqdn, "is " + _describe(existing))
                return
            if action_taken == dns_backends.CREATE and mode != dns_backends.MODE_ALL:
                # Nothing there: do not clobber a record created since the lookup.
                params["overwrite"] = "false"

        try:
            response = _do_dns_update(self.base_url + _ADD_PATH, params)
            logger.debug(f'DNS update response for {container_fqdn}: {response.text}')
            # Technitium reports API errors as HTTP 200 with status != "ok".
            try:
                body = response.json()
                status = body.get("status")
                error_message = body.get("errorMessage")
            except ValueError:
                status, error_message = None, None
            if (status is not None and status != "ok"
                    and params["overwrite"] == "false" and _is_already_exists(error_message)):
                # Lost a race with another writer: a conflict, not a failure.
                self.record_skip(container_fqdn, "was created by someone else just now")
                return
            if status is not None and status != "ok":
                err = RuntimeError(error_message or f"status {status}")
                logger.error(
                    f'DNS update failed for {container_name}: {health.sanitize_error(err)}'
                )
                self.record_error(err)
                return
            logger.info(f"DNS record {container_fqdn} CNAME {value}: set")
            self.record_success()
        except requests.RequestException as e:
            # requests embeds the full URL in its errors, and the token rides in
            # the query string: never log the raw exception.
            logger.error(f'DNS update failed for {container_name} after retries: {health.sanitize_error(e)}')
            self.record_error(e)


register_backend_type("technitium", "TECHNITIUM_URL", "TECHNITIUM_API_TOKEN", TechnitiumBackend)
