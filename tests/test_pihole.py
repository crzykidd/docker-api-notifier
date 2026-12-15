import logging
import os
from urllib.parse import unquote, urlparse

import pytest
import requests

import dns_backends as db
import health
from notifiers import pihole_dns as ph

BASE = "http://pi.test"
PW = "pi-pass-w0rd"
FQDN = "web.example.com"
VALUE = "host1.docker.example.com"
DOMAIN = "docker.example.com"
ENTRY = f"{FQDN},{VALUE},300"


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


class FakePihole:
    """Just enough of the Pi-hole v6 API, with a call log."""

    def __init__(self):
        self.cnames, self.hosts = [], []
        self.sids, self.next_sid = set(), 1
        self.calls = []            # (method, path, restart-param)
        self.app_sudo = True
        self.allow_destructive = True
        self.restartdns_reply = "ok"   # ok | reset
        self.down_polls = 0        # GET /api/auth fails this many times
        self.fail_next = []        # queue of exceptions for the next requests
        self.lookup_error = None
        self.headers_seen = []

    def request(self, method, url, headers=None, params=None, json=None, timeout=None):
        path = unquote(urlparse(url).path)
        restart = (params or {}).get("restart")
        self.calls.append((method, path, restart))
        self.headers_seen.append(headers)
        if self.fail_next:
            raise self.fail_next.pop(0)
        if path == "/api/auth" and method == "POST":
            if json.get("password") != PW:
                return Resp(401, {"session": {"valid": False}})
            sid = f"sid{self.next_sid}"
            self.next_sid += 1
            self.sids.add(sid)
            return Resp(200, {"session": {"valid": True, "sid": sid, "csrf": "c"}})
        if path == "/api/auth" and method == "GET" and self.down_polls:
            self.down_polls -= 1
            raise requests.ConnectionError("down")
        sid = (headers or {}).get("X-FTL-SID")
        if sid not in self.sids:
            return Resp(401, {"error": {"message": "unauthorized"}})
        if path == "/api/auth":
            return Resp(204) if method == "DELETE" and not self.sids.discard(sid) else Resp(200, {})
        if path == "/api/action/restartdns":
            if not self.allow_destructive:
                return Resp(403, {"error": {"hint": "webserver.api.allow_destructive"}})
            if self.restartdns_reply == "reset":
                raise requests.ConnectionError("reset")
            return Resp(200, {"status": "success"})
        if path == "/api/config/dns/cnameRecords" and method == "GET":
            if self.lookup_error:
                raise self.lookup_error
            return Resp(200, {"config": {"dns": {"cnameRecords": list(self.cnames)}}})
        if path == "/api/config/dns/hosts" and method == "GET":
            return Resp(200, {"config": {"dns": {"hosts": list(self.hosts)}}})
        if path.startswith("/api/config/dns/cnameRecords/"):
            if not self.app_sudo:
                return Resp(403, {"error": {"hint": "app_sudo"}})
            entry = path.split("/api/config/dns/cnameRecords/", 1)[1]
            if method == "PUT":
                if entry in self.cnames:
                    return Resp(400, {"error": {"message": "Item already present"}})
                self.cnames.append(entry)
                return Resp(201, {})
            if method == "DELETE":
                if entry not in self.cnames:
                    return Resp(404, {})
                self.cnames.remove(entry)
                return Resp(204)
        raise AssertionError(f"unexpected {method} {path}")

    def writes(self):
        return [(m, p.rsplit("/", 1)[-1], r) for m, p, r in self.calls
                if m in ("PUT", "DELETE") and "cnameRecords/" in p]

    def restarts(self):
        return [c for c in self.calls if c[1] == "/api/action/restartdns"]


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = FakePihole()
    monkeypatch.setattr(ph.requests, "request", f.request)
    monkeypatch.setattr(ph._send.retry, "sleep", lambda s: None)
    monkeypatch.setattr(ph.time, "sleep", lambda s: None)
    monkeypatch.setattr(ph, "MARKER_PATH", str(tmp_path / "pihole-restart-pending"))
    monkeypatch.setenv("PIHOLE_PASSWORD", PW)
    monkeypatch.delenv("DNS_OVERWRITE", raising=False)
    return f


def make(mode="all"):
    b = ph.PiholeBackend(BASE, PW)
    b.overwrite_mode = mode
    return b


def reg(b, fqdn=FQDN, value=VALUE):
    b.register(container_fqdn=fqdn, zone="example.com", value=value,
               docker_domain=DOMAIN, container_name="web", docker_host="host1")


def dns_health():
    return health._notifiers["dns.pihole"]


def marker():
    return os.path.exists(ph.MARKER_PATH)


# --- URL / env ---------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("http://pi.test", "http://pi.test"),
    ("http://pi.test/", "http://pi.test"),
    ("http://pi.test/admin", "http://pi.test"),
    ("http://pi.test/admin/", "http://pi.test"),
    ("http://pi.test/api", "http://pi.test"),
    ("http://pi.test/admin/api/", "http://pi.test"),
    ("https://proxy/pihole/admin", "https://proxy/pihole"),
    ("  http://pi.test:8080/  ", "http://pi.test:8080"),
])
def test_normalize_url(raw, expected):
    assert ph.normalize_base_url(raw) == expected


def test_resolved_from_own_vars_and_alongside_technitium():
    got = db.resolve_backends({
        "PIHOLE_URL": "http://pi.test/admin", "PIHOLE_PASSWORD": "x",
        "TECHNITIUM_URL": "http://t:5380", "TECHNITIUM_API_TOKEN": "y",
    })
    assert sorted((b.name, b.base_url) for b in got) == [
        ("pihole", "http://pi.test"), ("technitium", "http://t:5380")]


@pytest.mark.parametrize("t", ["pihole", "Pi-Hole"])
def test_legacy_type(t):
    got = db.resolve_backends({"DNS_SERVER_URL": "http://pi.test/", "DNS_SERVER_API_TOKEN": "x",
                               "DNS_SERVER_TYPE": t})
    assert [(b.name, b.base_url) for b in got] == [("pihole", "http://pi.test")]


def test_mode_is_set_by_resolver():
    got = db.resolve_backends({"PIHOLE_URL": "http://p", "PIHOLE_PASSWORD": "x",
                               "DNS_OVERWRITE": "owned"})
    assert got[0].overwrite_mode == "owned"


# --- auth ----------------------------------------------------------------------

def test_login_once_reuse_session_and_header(fake):
    b = make()
    reg(b)
    reg(b, fqdn="api.example.com")
    logins = [c for c in fake.calls if c[0] == "POST"]
    assert len(logins) == 1
    assert all(h and h.get("X-FTL-SID") == "sid1" for h in fake.headers_seen[1:])
    assert dns_health()["success_count"] == 2


def test_relogin_once_on_401(fake):
    b = make()
    reg(b)
    fake.sids.clear()  # session expired
    reg(b, fqdn="api.example.com")
    assert len([c for c in fake.calls if c[0] == "POST"]) == 2
    assert f"api.example.com,{VALUE},300" in fake.cnames


def test_wrong_password_records_error_without_secret(fake, caplog):
    b = ph.PiholeBackend(BASE, "wrong-pass")
    with caplog.at_level(logging.DEBUG):
        reg(b)
    assert dns_health()["error_count"] == 1
    assert "wrong-pass" not in caplog.text and "wrong-pass" not in str(dns_health())
    assert fake.cnames == []


def test_logout_on_shutdown(fake):
    b = make()
    reg(b)
    b.shutdown()
    assert ("DELETE", "/api/auth", None) in fake.calls
    assert fake.sids == set()


# --- single record logic ------------------------------------------------------------

def test_create_live_uses_restart_true(fake):
    b = make()
    reg(b)
    assert fake.cnames == [ENTRY]
    assert fake.writes() == [("PUT", ENTRY, "true")]
    assert fake.restarts() == []


def test_unchanged_is_no_write(fake):
    fake.cnames = [ENTRY.upper().replace(",300", ",300")]
    fake.cnames = [f"WEB.example.com,{VALUE}.,300"]
    b = make()
    reg(b)
    assert fake.writes() == []
    assert dns_health()["success_count"] == 1


def test_entry_without_ttl_is_rewritten(fake):
    fake.cnames = [f"{FQDN},{VALUE}"]
    reg(make())
    assert fake.cnames == [ENTRY]


def test_replace_deletes_without_restart_then_puts_with_restart(fake):
    fake.cnames = [f"{FQDN},old.docker.example.com,300"]
    reg(make())
    assert fake.writes() == [
        ("DELETE", f"{FQDN},old.docker.example.com,300", "false"),
        ("PUT", ENTRY, "true"),
    ]
    assert fake.cnames == [ENTRY]
    assert not marker()


def test_duplicate_put_400_is_success(fake):
    fake.cnames = []
    b = make()
    orig = fake.request

    def racy(method, url, **kw):
        if method == "PUT" and "cnameRecords/" in url and ENTRY.split(",")[0] in unquote(url):
            fake.cnames.append(ENTRY)  # someone else wrote it just before
        return orig(method, url, **kw)
    ph.requests.request = racy
    reg(b)
    assert dns_health()["success_count"] == 1 and dns_health()["error_count"] == 0


def test_delete_404_is_success(fake):
    fake.cnames = [f"{FQDN},old.docker.example.com,300"]
    b = make()
    orig = fake.request

    def racy(method, url, **kw):
        if method == "DELETE":
            fake.cnames.clear()  # already gone
        return orig(method, url, **kw)
    ph.requests.request = racy
    reg(b)
    assert fake.cnames == [ENTRY]
    assert dns_health()["error_count"] == 0


def test_failed_put_after_delete_leaves_marker(fake):
    fake.cnames = [f"{FQDN},old.docker.example.com,300"]
    b = make()
    orig = fake.request

    def boom(method, url, **kw):
        if method == "PUT":
            raise requests.ConnectionError("down")
        return orig(method, url, **kw)
    ph.requests.request = boom
    reg(b)
    assert dns_health()["error_count"] == 1
    assert marker()


def test_5xx_retried_per_request(fake):
    fake.fail_next = [requests.ConnectionError("a")]  # the login attempt fails once
    reg(make())
    assert fake.cnames == [ENTRY]


# --- overwrite modes -----------------------------------------------------------------

OLD_OURS = f"{FQDN},old.{DOMAIN},300"
OLD_FOREIGN = f"{FQDN},hand.other.net,300"


@pytest.mark.parametrize("mode,existing,expect_change", [
    ("all", OLD_OURS, True), ("owned", OLD_OURS, True), ("never", OLD_OURS, False),
    ("all", OLD_FOREIGN, True), ("owned", OLD_FOREIGN, False), ("never", OLD_FOREIGN, False),
])
def test_modes_cname(fake, mode, existing, expect_change):
    fake.cnames = [existing]
    reg(make(mode))
    assert (fake.cnames == [ENTRY]) is expect_change
    h = dns_health()
    assert h["error_count"] == 0
    assert h.get("skipped_conflicts", 0) == (0 if expect_change else 1)


def test_ownership_is_by_target_suffix_not_substring(fake):
    fake.cnames = [f"{FQDN},x{DOMAIN},300"]  # ends with the domain but no dot boundary
    reg(make("owned"))
    assert dns_health().get("skipped_conflicts") == 1


@pytest.mark.parametrize("mode,changes", [("all", True), ("owned", False), ("never", False)])
def test_dns_hosts_conflict(fake, mode, changes, caplog):
    fake.hosts = ["10.0.0.9 web.example.com"]
    with caplog.at_level(logging.WARNING):
        reg(make(mode))
    assert (fake.cnames == [ENTRY]) is changes
    if changes:
        assert "local DNS record" in caplog.text
    else:
        assert dns_health().get("skipped_conflicts") == 1


def test_hosts_alias_and_ipv6_detected(fake):
    fake.hosts = ["fd00::1 other.example.com Web.Example.com"]
    reg(make("never"))
    assert dns_health().get("skipped_conflicts") == 1 and fake.cnames == []


@pytest.mark.parametrize("mode", ["all", "owned", "never"])
def test_lookup_failure_never_writes(fake, mode):
    fake.lookup_error = requests.ConnectionError("down")
    reg(make(mode))
    assert fake.writes() == []
    assert dns_health()["error_count"] == 1


# --- boot transaction -------------------------------------------------------------------

def test_boot_batches_into_one_restart(fake):
    b = make()
    b.begin_boot()
    reg(b)
    reg(b, fqdn="api.example.com")
    assert marker()
    assert all(r == "false" for _, _, r in fake.writes())
    assert fake.restarts() == []
    b.end_boot()
    assert len(fake.restarts()) == 1
    assert not marker()
    assert dns_health()["success_count"] == 3  # 2 registers + the restart


def test_boot_no_changes_no_marker_no_restart(fake):
    fake.cnames = [ENTRY]
    b = make()
    b.begin_boot()
    reg(b)
    b.end_boot()
    assert fake.writes() == [] and fake.restarts() == [] and not marker()


def test_leftover_marker_forces_restart(fake):
    open(ph.MARKER_PATH, "w").close()
    fake.cnames = [ENTRY]
    b = make()
    b.begin_boot()
    reg(b)
    b.end_boot()
    assert len(fake.restarts()) == 1 and not marker()


def test_restartdns_connection_reset_tolerated_then_polled(fake):
    fake.restartdns_reply = "reset"
    fake.down_polls = 3
    b = make()
    b.begin_boot()
    reg(b)
    b.end_boot()
    polls = [c for c in fake.calls if c[0] == "GET" and c[1] == "/api/auth"]
    assert len(polls) == 4
    assert not marker() and dns_health()["error_count"] == 0


def test_poll_timeout_keeps_marker_and_records_error(fake, monkeypatch):
    fake.down_polls = 10_000
    t = iter(range(0, 10_000, 20))
    monkeypatch.setattr(ph.time, "monotonic", lambda: next(t))
    b = make()
    b.begin_boot()
    reg(b)
    b.end_boot()
    assert marker()
    assert dns_health()["error_count"] == 1


def test_boot_end_exits_batch_mode(fake):
    b = make()
    b.begin_boot()
    b.end_boot()
    reg(b)
    assert fake.writes() == [("PUT", ENTRY, "true")]


def test_end_boot_without_begin_is_harmless(fake):
    make().end_boot()
    assert fake.calls == []


# --- shutdown / hints ------------------------------------------------------------------------

def test_shutdown_with_marker_restarts_once_without_polling(fake):
    b = make()
    b.begin_boot()
    reg(b)
    b.shutdown()
    assert len(fake.restarts()) == 1
    assert not [c for c in fake.calls if c[0] == "GET" and c[1] == "/api/auth"]
    assert not marker()
    assert ("DELETE", "/api/auth", None) in fake.calls


def test_shutdown_reset_keeps_marker(fake):
    fake.restartdns_reply = "reset"
    b = make()
    b.begin_boot()
    reg(b)
    b.shutdown()
    assert marker()


def test_shutdown_without_marker_only_logs_out(fake):
    b = make()
    reg(b)
    b.shutdown()
    assert fake.restarts() == []


def test_shutdown_never_raises(fake):
    b = make()
    reg(b)
    fake.fail_next = [requests.ConnectionError("x")]
    b.shutdown()


def test_app_sudo_403_hint(fake, caplog):
    fake.app_sudo = False
    with caplog.at_level(logging.ERROR):
        reg(make())
    assert "webserver.api.app_sudo" in caplog.text
    assert "app_sudo" in dns_health()["last_error"]


def test_allow_destructive_403_hint(fake, caplog):
    fake.allow_destructive = False
    b = make()
    b.begin_boot()
    reg(b)
    with caplog.at_level(logging.ERROR):
        b.end_boot()
    assert "webserver.api.allow_destructive" in caplog.text
    assert marker()


# --- secrets ----------------------------------------------------------------------------------

def test_password_and_sid_never_logged(fake, caplog):
    fake.app_sudo = False
    b = make()
    with caplog.at_level(logging.DEBUG):
        reg(b)
        b.begin_boot()
        reg(b)
        b.end_boot()
        b.shutdown()
    assert PW not in caplog.text and "sid1" not in caplog.text
    assert PW not in str(health._notifiers)


def test_password_scrubbed_from_health_error(fake):
    health.record_error("dns.pihole", RuntimeError(f"bad {PW} here"))
    assert PW not in dns_health()["last_error"]


# --- both backends -------------------------------------------------------------------------------

def test_both_backends_active_and_independent(fake, monkeypatch):
    from unittest import mock
    t = mock.Mock()
    t.name = "technitium"
    t.register.side_effect = RuntimeError("t down")
    p = make()
    db.register_all([t, p], container_fqdn=FQDN, zone="example.com", value=VALUE,
                    docker_domain=DOMAIN, container_name="web", docker_host="h")
    assert fake.cnames == [ENTRY]
    t.register.assert_called_once()
