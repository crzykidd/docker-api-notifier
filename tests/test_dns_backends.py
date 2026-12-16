import logging
from unittest import mock

import pytest

import dns_backends
import health
import main
from tests.test_dispatch import _container


def _resolve(env):
    return dns_backends.resolve_backends(env)


def _names(backends):
    return [(b.name, b.base_url) for b in backends]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for v in ("DNS_SERVER_URL", "DNS_SERVER_API_TOKEN", "DNS_SERVER_TYPE",
              "TECHNITIUM_URL", "TECHNITIUM_API_TOKEN"):
        monkeypatch.delenv(v, raising=False)


def test_nothing_configured():
    assert _resolve({}) == []


def test_legacy_env_only_is_technitium():
    got = _resolve({"DNS_SERVER_URL": "http://d:5380/api/zones/records/add",
                    "DNS_SERVER_API_TOKEN": "t"})
    assert _names(got) == [("technitium", "http://d:5380")]


def test_new_env_only():
    got = _resolve({"TECHNITIUM_URL": "http://d:5380", "TECHNITIUM_API_TOKEN": "t"})
    assert _names(got) == [("technitium", "http://d:5380")]


def test_both_new_wins_with_warning(caplog):
    with caplog.at_level(logging.WARNING):
        got = _resolve({"TECHNITIUM_URL": "http://new:5380", "TECHNITIUM_API_TOKEN": "n",
                        "DNS_SERVER_URL": "http://old:5380", "DNS_SERVER_API_TOKEN": "o"})
    assert _names(got) == [("technitium", "http://new:5380")]
    assert "using TECHNITIUM_URL" in caplog.text


def test_partial_pair_is_inactive_and_warned(caplog):
    with caplog.at_level(logging.WARNING):
        assert _resolve({"TECHNITIUM_URL": "http://d"}) == []
    assert "must both be set" in caplog.text


@pytest.mark.parametrize("type_value", [None, "", "Technitium", "technitium-dns", "TECHNITIUM"])
def test_type_selects_technitium(type_value):
    env = {"DNS_SERVER_URL": "http://d", "DNS_SERVER_API_TOKEN": "t"}
    if type_value is not None:
        env["DNS_SERVER_TYPE"] = type_value
    assert _names(_resolve(env)) == [("technitium", "http://d")]


def test_free_text_type_falls_back_with_warning(caplog):
    with caplog.at_level(logging.WARNING):
        got = _resolve({"DNS_SERVER_URL": "http://d", "DNS_SERVER_API_TOKEN": "t",
                        "DNS_SERVER_TYPE": "my dns box"})
    assert _names(got) == [("technitium", "http://d")]
    assert "not recognised" in caplog.text


@pytest.mark.parametrize("type_value", ["pihole", "Pi-hole"])
def test_legacy_pair_with_pihole_type_configures_pihole(type_value):
    got = _resolve({"DNS_SERVER_URL": "http://pi.test/admin/", "DNS_SERVER_API_TOKEN": "pw",
                    "DNS_SERVER_TYPE": type_value})
    assert _names(got) == [("pihole", "http://pi.test")]


def test_startup_log_has_no_token(caplog):
    with caplog.at_level(logging.INFO):
        _resolve({"TECHNITIUM_URL": "http://d:5380", "TECHNITIUM_API_TOKEN": "sekret"})
    assert "technitium (http://d:5380)" in caplog.text
    assert "sekret" not in caplog.text


def _backend(name, **attrs):
    b = mock.Mock()
    b.name = name
    for k, v in attrs.items():
        setattr(b, k, v)
    return b


def test_dispatch_to_every_backend_with_one_raising(monkeypatch):
    bad = _backend("a")
    bad.register.side_effect = RuntimeError("boom")
    good = _backend("b")
    std = mock.Mock()
    std.image_info_supported.return_value = False
    monkeypatch.setattr(main, "service_tracker_dashboard", std)
    monkeypatch.setattr(main, "STD_CONFIGURED", True)
    monkeypatch.setattr(main, "DNS_BACKENDS", [bad, good])
    main.handle_container_event(_container(), "host", "start")
    good.register.assert_called_once()
    kw = good.register.call_args.kwargs
    assert kw["container_fqdn"] == "web.example.com"
    assert kw["docker_domain"] == "docker.example.com"
    assert kw["value"] == "host.docker.example.com"
    std.register.assert_called_once()
    assert health._notifiers["dns.a"]["error_count"] == 1


def test_boot_scan_wrapped_by_begin_and_end(monkeypatch):
    order = []
    b = _backend("a")
    b.begin_boot.side_effect = lambda: order.append("begin")
    b.end_boot.side_effect = lambda: order.append("end")
    client = mock.Mock()
    client.containers.list.side_effect = lambda: order.append("scan") or [mock.Mock()]
    client.events.return_value = iter(())
    monkeypatch.setattr(main.docker, "from_env", lambda: client)
    monkeypatch.setattr(main, "DNS_BACKENDS", [b])
    monkeypatch.setattr(main, "STD_CONFIGURED", False)
    monkeypatch.setattr(main, "handle_container_event",
                        lambda *a, **k: order.append("handle"))
    monkeypatch.setattr(main.health, "start_from_env", lambda: None)
    main.main()
    assert order == ["begin", "scan", "handle", "end"]
    b.shutdown.assert_called_once()


def test_end_boot_runs_when_scan_fails(monkeypatch):
    b = _backend("a")
    client = mock.Mock()
    client.containers.list.side_effect = RuntimeError("docker down")
    monkeypatch.setattr(main.docker, "from_env", lambda: client)
    monkeypatch.setattr(main, "DNS_BACKENDS", [b])
    monkeypatch.setattr(main, "STD_CONFIGURED", False)
    monkeypatch.setattr(main.health, "start_from_env", lambda: None)
    with pytest.raises(RuntimeError):
        main.main()
    b.begin_boot.assert_called_once()
    b.end_boot.assert_called_once()


def test_no_backends_skips_without_error(monkeypatch, caplog):
    std = mock.Mock()
    std.image_info_supported.return_value = False
    monkeypatch.setattr(main, "service_tracker_dashboard", std)
    monkeypatch.setattr(main, "STD_CONFIGURED", True)
    monkeypatch.setattr(main, "DNS_BACKENDS", [])
    with caplog.at_level(logging.WARNING):
        main.handle_container_event(_container(), "host", "start")
    assert "No DNS backend configured" in caplog.text
    std.register.assert_called_once()
