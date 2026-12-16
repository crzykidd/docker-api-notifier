import logging
from unittest import mock

import pytest
import requests

import dns_backends as db
import health
from dns_backends import ExistingRecord as R
from notifiers import technitium_dns as dns

BASE_URL = "http://dns.test:5380"
TOKEN = "s3cr3t-token"
FQDN = "web.example.com"
VALUE = "host1.docker.example.com"
OURS = "Added by docker-api-notifier for web at 2026 for host1"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TECHNITIUM_API_TOKEN", TOKEN)
    monkeypatch.delenv("DNS_OVERWRITE", raising=False)
    monkeypatch.setattr(dns._do_dns_update.retry, "sleep", lambda s: None)


# --- decide(): the full table ------------------------------------------------

SAME = R("CNAME", VALUE, 300, owned=False)
OWN_DIFF = R("CNAME", "old.example.com", 300, owned=True)
FOREIGN = R("CNAME", "hand.example.com", 300, owned=False)
OTHER_TYPE = R("A", "10.0.0.1", 300, owned=False)


@pytest.mark.parametrize("mode,existing,expected", [
    *[(m, [], db.CREATE) for m in ("all", "owned", "never")],
    *[(m, [SAME], db.NOOP) for m in ("all", "owned", "never")],
    *[(m, [R("CNAME", VALUE.upper() + ".", 300)], db.NOOP) for m in ("all", "owned", "never")],
    ("all", [OWN_DIFF], db.REPLACE),
    ("owned", [OWN_DIFF], db.REPLACE),
    ("never", [OWN_DIFF], db.SKIP),
    ("all", [FOREIGN], db.REPLACE),
    ("owned", [FOREIGN], db.SKIP),
    ("never", [FOREIGN], db.SKIP),
    ("all", [OTHER_TYPE], db.REPLACE),
    ("owned", [OTHER_TYPE], db.SKIP),
    ("never", [OTHER_TYPE], db.SKIP),
    ("all", [R("CNAME", VALUE, 3600)], db.REPLACE),
    ("owned", [R("CNAME", VALUE, 3600, owned=True)], db.REPLACE),
    ("never", [R("CNAME", VALUE, 3600, owned=True)], db.SKIP),
    ("owned", [R("CNAME", VALUE, 300, owned=True, disabled=True)], db.REPLACE),
    ("owned", [OWN_DIFF, OTHER_TYPE], db.SKIP),
    ("bogus", [FOREIGN], db.SKIP),
])
def test_decide(mode, existing, expected):
    assert db.decide(mode, existing, VALUE, 300) == expected


# --- env parsing ---------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    (None, "all"), ("", "all"), ("  ", "all"),
    ("all", "all"), ("owned", "owned"), ("never", "never"),
    ("OWNED", "owned"), (" Never ", "never"),
])
def test_parse_mode(raw, expected):
    assert db.parse_overwrite_mode(raw) == expected


def test_typo_is_never_with_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert db.parse_overwrite_mode("onwed") == "never"
    assert "DNS_OVERWRITE" in caplog.text and "never" in caplog.text


def test_resolve_sets_mode_and_logs_once(caplog):
    env = {"TECHNITIUM_URL": BASE_URL, "TECHNITIUM_API_TOKEN": TOKEN, "DNS_OVERWRITE": "Owned"}
    with caplog.at_level(logging.INFO):
        backends = db.resolve_backends(env)
    assert backends[0].overwrite_mode == "owned"
    assert caplog.text.count("DNS_OVERWRITE mode: owned") == 1


def test_resolve_default_is_all():
    backends = db.resolve_backends({"TECHNITIUM_URL": BASE_URL, "TECHNITIUM_API_TOKEN": TOKEN})
    assert backends[0].overwrite_mode == "all"


# --- Technitium over faked HTTP --------------------------------------------------

def _resp(body, status=200):
    r = mock.Mock()
    r.status_code = status
    r.text = str(body)
    r.json.return_value = body
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError("boom", response=r)
    return r


def _rec(type_="CNAME", rdata=None, comments="", ttl=300, name=FQDN):
    if rdata is None:
        rdata = {"cname": "old.example.com"}
    return {"name": name, "type": type_, "ttl": ttl, "rData": rdata, "comments": comments}


def _get(*records):
    return _resp({"status": "ok", "response": {"records": list(records)}})


OK_ADD = {"status": "ok", "response": {"addedRecord": {}}}


def _run(monkeypatch, mode, get_resp, add_body=OK_ADD):
    calls = {"get": 0, "adds": []}

    def fake(url, params=None, timeout=None):
        if url.endswith("/records/get"):
            calls["get"] += 1
            if isinstance(get_resp, Exception):
                raise get_resp
            return get_resp
        calls["adds"].append(dict(params))
        return _resp(add_body)

    monkeypatch.setattr(requests, "get", fake)
    b = dns.TechnitiumBackend(BASE_URL, TOKEN)
    b.overwrite_mode = mode
    b.register(container_fqdn=FQDN, zone="example.com", value=VALUE,
               container_name="web", action="start")
    return calls


def _state():
    return health._notifiers.get("dns.technitium", {})


@pytest.mark.parametrize("mode", ["all", "owned", "never"])
def test_noop_when_already_ours(monkeypatch, mode):
    c = _run(monkeypatch, mode, _get(_rec(rdata={"cname": VALUE})))
    assert c["adds"] == [] and _state()["success_count"] == 1


def test_create_flags(monkeypatch):
    assert _run(monkeypatch, "all", _get())["adds"][0]["overwrite"] == "true"
    assert _run(monkeypatch, "owned", _get())["adds"][0]["overwrite"] == "false"
    assert _run(monkeypatch, "never", _get())["adds"][0]["overwrite"] == "false"


@pytest.mark.parametrize("mode", ["all", "owned"])
def test_replace_owned_overwrites(monkeypatch, mode):
    c = _run(monkeypatch, mode, _get(_rec(comments=OURS)))
    assert c["adds"][0]["overwrite"] == "true"


def test_never_skips_owned_different(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        c = _run(monkeypatch, "never", _get(_rec(comments=OURS)))
    assert c["adds"] == []
    assert "old.example.com" in caplog.text and "technitium" in caplog.text
    assert _state().get("error_count", 0) == 0
    assert _state()["skipped_conflicts"] == 1 and _state()["last_skipped_at"]


@pytest.mark.parametrize("mode", ["owned", "never"])
def test_skip_unowned_cname(monkeypatch, mode):
    c = _run(monkeypatch, mode, _get(_rec(comments="made by hand")))
    assert c["adds"] == []
    assert _state()["skipped_conflicts"] == 1 and _state().get("error_count", 0) == 0


@pytest.mark.parametrize("mode", ["owned", "never"])
def test_skip_non_cname(monkeypatch, mode):
    c = _run(monkeypatch, mode, _get(_rec("A", {"ipAddress": "10.0.0.1"})))
    assert c["adds"] == [] and _state()["skipped_conflicts"] == 1


def test_all_overwrites_unowned_and_other_types(monkeypatch):
    assert _run(monkeypatch, "all", _get(_rec(comments="hand")))["adds"][0]["overwrite"] == "true"
    assert _run(monkeypatch, "all", _get(_rec("A", {"ipAddress": "1.2.3.4"})))["adds"][0]["overwrite"] == "true"


@pytest.mark.parametrize("bad", [
    requests.ConnectionError("down"),
    _resp({}, 500),
    _resp({"status": "error", "errorMessage": "no zone"}),
    _resp({"status": "ok"}),
])
def test_lookup_failure_fails_closed(monkeypatch, bad):
    for mode in ("owned", "never"):
        health.reset()
        c = _run(monkeypatch, mode, bad)
        assert c["adds"] == []
        assert _state()["error_count"] == 1
        assert TOKEN not in _state()["last_error"]


def test_lookup_failure_falls_through_in_all(monkeypatch):
    c = _run(monkeypatch, "all", requests.ConnectionError("down"))
    assert len(c["adds"]) == 1 and c["adds"][0]["overwrite"] == "true"
    assert _state()["success_count"] == 1


def test_race_already_exists_is_skip(monkeypatch, caplog):
    body = {"status": "error", "errorMessage": "Cannot add record: record already exists."}
    with caplog.at_level(logging.WARNING):
        c = _run(monkeypatch, "owned", _get(), add_body=body)
    assert c["adds"][0]["overwrite"] == "false"
    assert _state()["skipped_conflicts"] == 1 and _state().get("error_count", 0) == 0


def test_other_error_on_create_is_error(monkeypatch):
    body = {"status": "error", "errorMessage": "Zone not found"}
    _run(monkeypatch, "owned", _get(), add_body=body)
    assert _state()["error_count"] == 1 and _state().get("skipped_conflicts", 0) == 0


# --- /healthz -------------------------------------------------------------------

def test_health_rollup_counts_skips(monkeypatch):
    health.configure(dns_backends=["technitium", "pihole"])
    health.record_skip("dns.technitium")
    health.record_skip("dns.technitium")
    health.record_skip("dns.pihole")
    with health._lock:
        d = health._dns_rollup()
    assert d["skipped_conflicts"] == 3
    assert d["backends"]["technitium"]["skipped_conflicts"] == 2
    assert d["last_skipped_at"] and d["backends"]["pihole"]["last_skipped_at"]


def test_health_defaults_zero():
    health.configure(dns_backends=["technitium"])
    with health._lock:
        d = health._dns_rollup()
    assert d["skipped_conflicts"] == 0 and d["last_skipped_at"] is None
    assert d["backends"]["technitium"]["skipped_conflicts"] == 0
