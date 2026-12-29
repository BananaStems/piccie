from types import SimpleNamespace

from engine import kiosk_watchdog


def test_watchdog_recovers_fatal_page_before_first_heartbeat(monkeypatch):
    calls = []
    monkeypatch.setenv("PICCIE_KIOSK_WATCHDOG", "0")
    watchdog = kiosk_watchdog.KioskWatchdog()
    watchdog._armed_at = 0
    monkeypatch.setattr(kiosk_watchdog.time, "monotonic", lambda: 121)
    monkeypatch.setattr(
        kiosk_watchdog.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(command) or SimpleNamespace(returncode=0),
    )

    watchdog._check()

    assert calls == [
        ["pkill", "-f", r"chromium.*--app=http://localhost:8080"]
    ]
    assert watchdog._armed_at == 121


def test_watchdog_does_not_restart_during_startup_grace(monkeypatch):
    monkeypatch.setenv("PICCIE_KIOSK_WATCHDOG", "0")
    watchdog = kiosk_watchdog.KioskWatchdog()
    watchdog._armed_at = 0
    monkeypatch.setattr(kiosk_watchdog.time, "monotonic", lambda: 119)
    monkeypatch.setattr(
        kiosk_watchdog.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Chromium restarted during startup grace")
        ),
    )

    watchdog._check()


def test_watchdog_restarts_a_page_that_went_silent_only_once(monkeypatch):
    calls = []
    clock = [1000.0]
    monkeypatch.setenv("PICCIE_KIOSK_WATCHDOG", "0")
    monkeypatch.setattr(kiosk_watchdog.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        kiosk_watchdog.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(command) or SimpleNamespace(returncode=0),
    )
    watchdog = kiosk_watchdog.KioskWatchdog()
    watchdog.beat()

    clock[0] += 44
    watchdog._check()
    assert calls == []

    clock[0] += 2
    watchdog._check()
    assert len(calls) == 1

    # The new page beats once and dies too: wait out the gap before trying again.
    watchdog.beat()
    clock[0] += 50
    watchdog._check()
    assert len(calls) == 1
    clock[0] += 10
    watchdog._check()
    assert len(calls) == 2
