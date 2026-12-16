import signal

import pytest

import main


def test_sigterm_handler_exits_cleanly():
    with pytest.raises(SystemExit) as exc:
        main._handle_sigterm(signal.SIGTERM, None)
    assert exc.value.code == 0


def test_sigterm_shuts_down_every_backend_even_if_one_fails(monkeypatch):
    from unittest import mock
    bad, good = mock.Mock(), mock.Mock()
    bad.name, good.name = "a", "b"
    bad.shutdown.side_effect = RuntimeError("boom")
    monkeypatch.setattr(main, "DNS_BACKENDS", [bad, good])
    with pytest.raises(SystemExit) as exc:
        main._handle_sigterm(signal.SIGTERM, None)
    assert exc.value.code == 0
    good.shutdown.assert_called_once()
    # The normal-exit path calling again must not re-run shutdown.
    main.dns_backends.shutdown_all([bad, good])
    good.shutdown.assert_called_once()
