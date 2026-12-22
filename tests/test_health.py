import ctypes
import subprocess
import sys
import threading
import time

import pytest

import context
import health


def event(ts, provider="nvlddmkm", eid=153):
    return {"p": provider, "i": eid, "l": 2, "t": ts, "m": "message", "bc": ""}


@pytest.fixture
def answers(monkeypatch):
    """Replaces PowerShell: each call returns (or raises) the next answer."""
    queue = []

    def fake(_script, stdin=None, timeout=None):
        a = queue.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(context, "_powershell", fake)
    monkeypatch.setattr(health.psutil, "boot_time", lambda: time.time() - 3600)
    return queue


def test_refresh_no_events_is_ok(answers):
    answers.append({"error": "", "events": []})
    s = health.Sentinel()
    s.refresh()
    assert s.summary()["ok"] is True and s.summary()["week"] == 0


@pytest.mark.parametrize("answer", [None, [], {"error": "The RPC server is unavailable", "events": []}, TimeoutError()])
def test_refresh_failed_read_is_an_error(answers, answer):
    answers.append(answer)
    s = health.Sentinel()
    s.refresh()
    assert s.summary()["ok"] is False and s.summary()["error"]


def test_refresh_failed_read_keeps_last_good_counts(answers):
    answers += [{"error": "", "events": [event(time.time())]}, None]
    s = health.Sentinel()
    s.refresh()
    s.refresh()
    assert s.full()["ok"] is False and s.full()["cats"]["gpu"]["week"] == 1


def test_refresh_after_failed_read_notifies_only_new_events(answers):
    old, new = event(time.time() - 60), event(time.time())
    answers += [{"error": "", "events": [old]}, None, {"error": "", "events": [old]}, {"error": "", "events": [new, old]}]
    s, notified = health.Sentinel(), []
    s.listeners.append(notified.append)
    for _ in range(4):
        s.refresh()
    assert [len(n) for n in notified] == [1]


def test_history_failed_read_raises_and_is_not_cached(answers):
    answers += [None, {"error": "", "events": [event(time.time())]}]
    s = health.Sentinel()
    with pytest.raises(RuntimeError):
        s.history(7)
    assert sum(s.history(7)["series"]["gpu"]) == 1


# The PowerShell code runs for real, with Get-WinEvent replaced: no event log is read.
def _with_fake_get_winevent(monkeypatch, body):
    fake = "function Get-WinEvent { [CmdletBinding()]param($FilterHashtable, $LogName, $MaxEvents) " + body + " }\n"
    monkeypatch.setattr(health, "_PS_EVENTS", fake + health._PS_EVENTS)


_NONE = "Write-Error 'none' -ErrorId 'NoMatchingEventsFound,Microsoft.PowerShell.Commands.GetWinEventCommand'"


@pytest.mark.parametrize("body", [
    "Write-Error 'The RPC server is unavailable'",
    "throw 'The RPC server is unavailable'",
    # without permission the filtered query says "no events": only the plain read reveals the error
    "if ($LogName) { throw 'Unauthorized operation' } else { " + _NONE + " }",
])
def test_query_events_powershell_failure_raises(monkeypatch, body):
    _with_fake_get_winevent(monkeypatch, body)
    with pytest.raises(RuntimeError, match="unavailable|Unauthorized"):
        health._query_events()


def test_query_events_powershell_no_events_returns_empty(monkeypatch):
    _with_fake_get_winevent(monkeypatch, "if ($LogName) { 'one' } else { " + _NONE + " }")
    assert health._query_events() == []


def test_query_events_powershell_single_event_with_missing_provider(monkeypatch):
    _with_fake_get_winevent(monkeypatch, """
      Write-Error 'no provider' -ErrorId 'NoMatchingProvidersFound,Microsoft.PowerShell.Commands.GetWinEventCommand'
      [pscustomobject]@{ ProviderName = 'nvlddmkm'; Id = 153; Level = 2; TimeCreated = [datetime]'2026-01-02'; Message = 'reset' }""")
    assert [(e["provider"], e["id"], e["msg"]) for e in health._query_events()] == [("nvlddmkm", 153, "reset")]


def bugcheck(ts, code="209"):
    return {"p": "Microsoft-Windows-Kernel-Power", "i": 41, "l": 1, "t": ts, "m": "rebooted", "bc": code}


def bluescreen(ts):
    return event(ts, "Microsoft-Windows-WER-SystemErrorReporting", 1001)


@pytest.mark.parametrize("code", ["209", "0"])
def test_refresh_blue_screen_with_two_events_is_counted_once(answers, code):
    now = time.time()
    answers.append({"error": "", "events": [bluescreen(now), bugcheck(now - 20, code)]})
    s = health.Sentinel()
    s.refresh()
    assert {k: c["week"] for k, c in s.full()["cats"].items()} == {"gpu": 0, "whea": 0, "crash": 0, "bsod": 1}
    assert len(s.full()["recent"]) == 1


def test_refresh_two_close_blue_screens_are_counted_twice(answers):
    now = time.time()
    answers.append({"error": "", "events": [bugcheck(now), bugcheck(now - 200), bluescreen(now - 220)]})
    s = health.Sentinel()
    s.refresh()
    assert s.full()["cats"]["bsod"]["week"] == 2


@pytest.mark.parametrize("first, second", [(bugcheck, bluescreen), (bluescreen, bugcheck)])
def test_refresh_second_event_of_a_blue_screen_does_not_notify_again(answers, first, second):
    now = time.time()
    one, two = first(now - 20), second(now)
    answers += [{"error": "", "events": []}, {"error": "", "events": [one]}, {"error": "", "events": [two, one]}]
    s, notified = health.Sentinel(), []
    s.listeners.append(notified.append)
    for _ in range(3):
        s.refresh()
    assert len(notified) == 1


def test_history_blue_screen_with_two_events_is_counted_once(answers):
    now = time.time()
    answers.append({"error": "", "events": [bluescreen(now), bugcheck(now)]})
    assert sum(health.Sentinel().history(7)["series"]["bsod"]) == 1


# ---------------------------------------------------------------- ElevatedProcess

def _process(monkeypatch, admin, code):
    """An ElevatedProcess on a harmless Python child, through the direct start or through a process handle."""
    if admin:
        monkeypatch.setattr(health, "is_admin", lambda: True)
        return health.ElevatedProcess(sys.executable, ["-c", code])
    monkeypatch.setattr(health, "is_admin", lambda: False)
    child = subprocess.Popen([sys.executable, "-c", code])
    duplicate = ctypes.windll.kernel32.OpenProcess
    duplicate.restype = ctypes.c_void_p

    def fake(info):
        info._obj.hProcess = duplicate(0x1F0FFF, False, child.pid)
        return True
    monkeypatch.setattr(health._shell32, "ShellExecuteExW", fake)
    p = health.ElevatedProcess(sys.executable, [])
    p.child = child
    return p


@pytest.mark.parametrize("admin", [True, False])
def test_elevated_process_wait_timeout_then_terminate(monkeypatch, admin):
    p = _process(monkeypatch, admin, "import time; time.sleep(30)")
    with pytest.raises(subprocess.TimeoutExpired):
        p.wait(timeout=0.2)
    assert p.terminate() is True
    assert p.wait(timeout=10) == 1


@pytest.mark.parametrize("admin", [True, False])
def test_elevated_process_wait_twice_returns_the_same_code(monkeypatch, admin):
    p = _process(monkeypatch, admin, "raise SystemExit(7)")
    assert [p.wait(), p.wait(timeout=1)] == [7, 7]


def test_elevated_process_terminate_refused_returns_false(monkeypatch):
    p = _process(monkeypatch, False, "import time; time.sleep(30)")
    with monkeypatch.context() as m:
        m.setattr(health._kernel32, "TerminateProcess", lambda *_: 0)
        assert p.terminate() is False
    p.terminate()
    p.wait()


# ---------------------------------------------------------------- Analyzer

class FakeProcess:
    def __init__(self, *_):
        self.end = threading.Event()
        self.stoppable = True
        FakeProcess.last = self

    def wait(self, timeout=None):
        self.end.wait(10)
        return 1

    def terminate(self):
        return self.stoppable


@pytest.fixture
def analyzer(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "REPORTS", str(tmp_path))
    monkeypatch.setattr(health, "WORK", str(tmp_path / "work"))
    monkeypatch.setattr(health, "is_admin", lambda: False)
    monkeypatch.setattr(health, "ElevatedProcess", FakeProcess)
    a = health.Analyzer()
    yield a
    if getattr(FakeProcess, "last", None):
        FakeProcess.last.end.set()


def until(analyzer, state):
    for _ in range(200):
        if (analyzer.status() or {}).get("state") == state:
            return True
        time.sleep(0.02)
    return False


def test_start_while_cancelling_is_refused(analyzer):
    assert analyzer.start("quick", "en", 7, "skip")["ok"] and until(analyzer, "running")
    assert analyzer.cancel()["ok"]
    assert analyzer.start("quick", "en", 7, "skip")["ok"] is False
    FakeProcess.last.end.set()
    assert until(analyzer, "cancelled")


def test_cancel_refused_by_windows_is_reported(analyzer):
    assert analyzer.start("quick", "en", 7, "skip")["ok"] and until(analyzer, "running")
    FakeProcess.last.stoppable = False
    assert analyzer.cancel()["ok"] is False
    assert analyzer.status()["state"] == "running"


def test_cancel_after_the_report_was_saved_keeps_it(analyzer, tmp_path):
    job = analyzer.start("quick", "en", 7, "skip")
    assert until(analyzer, "running") and analyzer.cancel()["ok"]
    (tmp_path / job["id"]).mkdir()
    (tmp_path / job["id"] / "report.json").write_text("{}")
    FakeProcess.last.end.set()
    assert until(analyzer, "done")


def test_start_failure_ends_in_error_and_can_be_retried(analyzer, monkeypatch):
    def broken(*_):
        raise OSError("not enough memory")
    monkeypatch.setattr(health, "ElevatedProcess", broken)
    assert analyzer.start("quick", "en", 7, "skip")["ok"] and until(analyzer, "error")
    assert "not enough memory" in analyzer.status()["message"]
    assert analyzer.start("quick", "en", 7, "skip")["ok"] and until(analyzer, "error")


def test_start_reports_folder_not_writable_is_an_error(analyzer, monkeypatch, tmp_path):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(health, "REPORTS", str(tmp_path / "file"))
    assert analyzer.start("quick", "en", 7, "skip")["ok"] is False
    assert analyzer.status() is None


def test_history_shorter_period_after_a_longer_one_has_only_its_days(answers):
    answers.append({"error": "", "events": [event(time.time())]})
    s = health.Sentinel()
    s.history(90)
    h = s.history(30)
    assert (len(h["dates"]), len(h["series"]["gpu"]), h["series"]["gpu"][-1], h["days"]) == (30, 30, 1, 30)
