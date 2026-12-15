from unittest import mock

import pytest

import main


def _attrs(health=None):
    state = {"Status": "running", "StartedAt": "t"}
    if health is not None:
        state["Health"] = health
    return {"State": state}


@pytest.mark.parametrize("health,expected", [
    ({"Status": "healthy"}, "healthy"),
    ({"Status": "unhealthy"}, "unhealthy"),
    ({"Status": "starting"}, "starting"),
    (None, "none"),
    ({}, "none"),
    ({"Status": "weird"}, "none"),
    ({"Status": "none"}, "none"),
])
def test_extract_docker_health(health, expected):
    assert main._extract_docker_health(_attrs(health)) == expected


@pytest.mark.parametrize("raw,expected", [
    ("health_status: unhealthy", "health_status"),
    ("health_status:healthy", "health_status"),
    ("health_status", "health_status"),
    ("start", "start"),
    ("exec_start: /bin/sh", "exec_start: /bin/sh"),
    (None, None),
])
def test_normalize_action(raw, expected):
    assert main._normalize_action(raw) == expected


def test_health_status_triggers_std_not_dns():
    assert main.is_trigger_enabled("service-tracker-dashboard", "health_status")
    assert not main.is_trigger_enabled("dns", "health_status")
    assert "exec_start" not in main.WATCHED_DOCKER_ACTIONS
    assert "exec_die" not in main.WATCHED_DOCKER_ACTIONS


def _container(health):
    c = mock.Mock()
    c.name = "db"
    c.id = "cid"
    c.attrs = {
        "Image": "sha256:" + "b" * 64,
        "Config": {"Image": "pg:16", "Labels": {
            "dockernotifier.notifiers": "service-tracker-dashboard,dns",
            "dockernotifier.dns.containerhostname": "db",
            "dockernotifier.dns.containerzone": "example.com",
            "dockernotifier.dns.dockerdomain": "docker.example.com",
        }},
        "State": {"Status": "running", "StartedAt": "t",
                  **({"Health": health} if health else {})},
        "NetworkSettings": {},
    }
    return c


@pytest.fixture
def notifiers(monkeypatch):
    std, dns = mock.Mock(), mock.Mock()
    monkeypatch.setattr(main, "service_tracker_dashboard", std)
    dns.name = "technitium"
    monkeypatch.setattr(main, "DNS_BACKENDS", [dns])
    monkeypatch.setattr(main, "STD_CONFIGURED", True)
    std.image_info_supported.return_value = False
    return std, dns


def test_health_status_event_registers_with_std_only(notifiers):
    std, dns = notifiers
    main.handle_container_event(_container({"Status": "unhealthy"}), "host", "health_status")
    assert std.register.call_args.kwargs["docker_health"] == "unhealthy"
    assert std.register.call_args.kwargs["action"] == "health_status"
    dns.register.assert_not_called()


def test_start_passes_none_when_no_healthcheck(notifiers):
    std, _ = notifiers
    main.handle_container_event(_container(None), "host", "start")
    assert std.register.call_args.kwargs["docker_health"] == "none"
