import json
import socket
import subprocess
import sys
from collections import namedtuple
from types import SimpleNamespace

import psutil
import pytest

import monitor
from test_server import call, server  # noqa: F401


@pytest.fixture
def asked(monkeypatch):
    """Elevated monitor whose confirmation dialog always answers Yes."""
    texts = []
    monkeypatch.setattr(monitor, "is_admin", lambda: True)
    monkeypatch.setattr(monitor, "confirm", lambda text: texts.append(text) or True)
    return texts


def test_confirmation_cannot_be_cut_short_by_what_the_page_sends(server, asked, monkeypatch):
    deleted = []
    monkeypatch.setattr(monitor.bigfiles.scanner, "delete", lambda paths, permanent: deleted.extend(paths) or {"ok": True})
    call("POST", "/api/bigfiles/delete", {"paths": ["C:\\harmless\0" + "\n" * 80, "C:\\important"], "permanent": True})
    assert deleted and "\0" not in asked[0] and "\n\n\n" not in asked[0]
    assert "C:\\important" in asked[0] and "permanently" in asked[0]


def test_confirmation_says_how_many_items_are_not_shown(server, asked, monkeypatch):
    monkeypatch.setattr(monitor.bigfiles.scanner, "delete", lambda paths, permanent: {"ok": True})
    call("POST", "/api/bigfiles/delete", {"paths": [f"C:\\{i}\\" + "x" * 300 for i in range(100)]})
    shown = asked[0].count("C:\\")
    assert 0 < shown < 100 and f"{100 - shown} more" in asked[0] and len(asked[0]) < 3000


def test_undo_changed_while_the_dialog_is_open_is_refused(server, asked, monkeypatch):
    specs = iter([{"action": "power.plan", "params": {}}, {"action": "smb1.on", "params": {}}])
    monkeypatch.setattr(monitor.actions, "undo_spec", lambda eid: next(specs))
    monkeypatch.setattr(monitor.actions, "undo", lambda *a: pytest.fail("executed"))
    status, _, data = call("POST", "/api/journal/undo?id=x")
    assert status == 409 and json.loads(data)["ok"] is False


def test_game_mode_confirmation_shows_everything_it_closes(server, asked, monkeypatch):
    monkeypatch.setattr(monitor.gamemode, "settings", lambda: {"apps": ["a.exe"], "wsl": True, "docker": True, "force": True})
    monkeypatch.setattr(monitor.gamemode, "activate", lambda expected: {"ok": True})
    call("POST", "/api/gamemode/on")
    assert all(word in asked[0] for word in ("a.exe", "Docker", "WSL", "force"))


def test_game_mode_settings_changed_while_the_dialog_is_open_are_refused(server, asked, monkeypatch):
    lists = iter([["a.exe"], ["b.exe"]])
    monkeypatch.setattr(monitor.gamemode, "settings", lambda: {"apps": next(lists), "wsl": False, "docker": False, "force": False})
    monkeypatch.setattr(monitor.gamemode, "activate", lambda expected: pytest.fail("executed"))
    status, _, data = call("POST", "/api/gamemode/on")
    assert status == 409 and json.loads(data)["ok"] is False


def test_same_user_checks_the_server_address_too(monkeypatch):
    address = namedtuple("address", "ip port")
    conn = SimpleNamespace(pid=psutil.Process().pid, laddr=address("127.0.0.1", 5000), raddr=address("127.0.0.2", monitor.PORT))
    monkeypatch.setattr(monitor.psutil, "net_connections", lambda kind: [conn])
    assert monitor._same_user(("127.0.0.1", 5000)) is False
    conn.raddr = address("127.0.0.1", monitor.PORT)
    assert monitor._same_user(("127.0.0.1", 5000)) is True


def test_unused_open_keys_do_not_pile_up(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(monitor.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(monitor, "_open_keys", {})
    for _ in range(5):
        monitor.dashboard_url()
        now[0] += 61
    assert len(monitor._open_keys) == 1


def table_row(pid=50, created=100.0, cpu=0.0, **kw):
    return SimpleNamespace(**{"pid": pid, "ppid": 0, "image": "a.exe", "created": created, "cpu": cpu, "threads": 1, "handles": 1,
                              "mem": 1, "private": 1, "read": 0, "write": 0, **kw})


@pytest.fixture
def table(monkeypatch):
    """Processes seen by collect(), without reading the real ones."""
    rows, now = [], [1000.0]
    monkeypatch.setattr(monitor, "_gpu", SimpleNamespace(ok=False, sample=lambda: ({}, {"gpu": 0, "engines": {}})))
    monkeypatch.setattr(monitor, "_ctx", SimpleNamespace(autostart={}, signatures={}, gpus=[], request_signature=lambda path: None))
    monkeypatch.setattr(monitor, "_procs", {})
    monkeypatch.setattr(monitor, "_snapshot", {"processes": [], "system": {}, "time": 0})
    monkeypatch.setattr(monitor, "system_processes", lambda: list(rows))
    monkeypatch.setattr(monitor, "read_identity", lambda pid, image: {"name": image, "exe": "", "user": "", "cmdline": ""})
    monkeypatch.setattr(monitor.context, "window_titles", dict)
    monkeypatch.setattr(monitor.network, "live_rates", dict)
    monkeypatch.setattr(monitor.time, "monotonic", lambda: now[0])
    return SimpleNamespace(rows=rows, now=now)


def test_reused_pid_shows_the_new_process(table):
    table.rows[:] = [table_row(image="old.exe", cpu=500.0, read=9_000)]
    monitor.collect()
    table.now[0] += 2
    table.rows[:] = [table_row(image="new.exe", created=200.0, cpu=501.0, read=10_000)]
    row = monitor.collect()["processes"][0]
    assert (row["name"], row["started"], row["cpu"], row["io_read"]) == ("new.exe", 200.0, 0.0, 0)


def test_cpu_and_disk_are_measured_between_two_readings(table, monkeypatch):
    monkeypatch.setattr(monitor, "NCPU", 4)
    table.rows[:] = [table_row(cpu=10.0, read=0, write=0)]
    assert monitor.collect()["processes"][0]["cpu"] == 0.0
    table.now[0] += 2
    table.rows[:] = [table_row(cpu=14.0, read=2_000, write=500)]
    row = monitor.collect()["processes"][0]
    assert (row["cpu"], row["io_read"], row["io_write"]) == (50.0, 1000, 250)


def test_one_unreadable_process_does_not_stop_the_collection(table, monkeypatch):
    table.rows[:] = [table_row(pid=50), table_row(pid=60)]
    calls = []

    def role(_cmdline):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("unexpected")
        return ""
    monkeypatch.setattr(monitor.context, "process_role", role)
    assert [r["pid"] for r in monitor.collect()["processes"]] == [60]


def test_failed_collection_is_reported_and_then_cleared(table, monkeypatch):
    table.rows[:] = [table_row()]
    monitor.collect_once()
    good = monitor.system_processes
    monkeypatch.setattr(monitor, "system_processes", lambda: 1 / 0)
    monitor.collect_once()
    assert "ZeroDivisionError" in monitor._snapshot["error"] and monitor._snapshot["processes"]
    monkeypatch.setattr(monitor, "system_processes", good)
    monitor.collect_once()
    assert monitor._snapshot["error"] == ""


def test_data_of_ended_programs_is_released(table, monkeypatch):
    monkeypatch.setattr(monitor, "_icon_cache", {"C:\\gone.exe": b"png"})
    monkeypatch.setattr(monitor, "_file_info_cache", {"C:\\gone.exe": {}})
    table.rows[:] = [table_row()]
    monitor.collect()
    table.rows.clear()
    monitor.collect()
    assert not monitor._icon_cache and not monitor._file_info_cache and not monitor._procs


def test_system_table_agrees_with_psutil():
    me = psutil.Process()
    row = next(r for r in monitor.system_processes() if r.pid == me.pid)
    assert (row.ppid, row.image.lower()) == (me.ppid(), me.name().lower())
    assert abs(row.created - me.create_time()) < 0.01
    assert abs(row.mem - me.memory_info().rss) < 20 * 2**20 and row.threads >= 1 and row.handles > 0
    assert abs(row.cpu - sum(me.cpu_times()[:2])) < 1


def test_import_starts_no_collectors():
    code = "import threading, monitor; assert monitor._gpu is None and monitor._ctx is None and threading.active_count() == 1"
    subprocess.run([sys.executable, "-c", code], cwd=monitor.HERE, check=True, timeout=30)


@pytest.mark.parametrize("exe", [r"C:\x\windows\system32\svchost.exe", r"D:\Windows\System32\svchost.exe", r"C:\Windows\System32evil\svchost.exe"])
def test_false_system_folder_is_reported(monkeypatch, exe):
    monkeypatch.setattr(monitor, "_SYSTEM_FOLDERS", ("c:/windows/system32/", "c:/windows/syswow64/"), raising=False)
    assert "NOT in" in (monitor.classify("svchost.exe", exe)[2] or "")
    assert "system folder" not in monitor.location_hint(exe)


@pytest.mark.parametrize("folder", ["System32", "SYSWOW64"])
def test_real_system_folder_is_not_reported(folder):
    exe = rf"{monitor.WINDIR}\{folder}\svchost.exe"
    assert monitor.classify("svchost.exe", exe)[2] is None and "system folder" in monitor.location_hint(exe)


def test_change_in_progress_is_counted_and_new_ones_are_refused_while_closing(server, monkeypatch):
    seen = []
    monkeypatch.setattr(monitor.actions, "open_target", lambda uri: seen.append(monitor.changes_running()) or True)
    assert call("POST", "/api/open", {"uri": "x"})[0] == 200 and seen == [True]
    monkeypatch.setattr(monitor, "_closing", True)
    assert call("POST", "/api/open", {"uri": "x"})[0] == 503 and len(seen) == 1


def test_monitor_keeps_running_without_the_icon_if_it_fails(monkeypatch):
    log = []
    monkeypatch.setattr(monitor, "Server", lambda *a: SimpleNamespace(serve_forever=lambda: log.append("served")))
    monkeypatch.setattr(monitor.threading, "Timer", lambda *a: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(monitor.health, "start_background", lambda: None)
    for name in ("start_collectors", "refresh_services_forever", "collect_forever"):
        monkeypatch.setattr(monitor, name, lambda: None)
    monkeypatch.setattr(monitor.sys, "argv", ["monitor.py", "--tray", "--no-browser"])
    monkeypatch.setattr(monitor, "_tray_running", False)
    monkeypatch.setattr(monitor.tray.Tray, "available", lambda self: True)

    def broken(self):
        raise OSError("no taskbar")
    monkeypatch.setattr(monitor.tray.Tray, "run", broken)
    monitor.main()
    assert log == ["served"] and monitor._tray_running is False


def test_invalid_address_is_a_bad_request(server):
    with socket.create_connection((monitor.HOST, monitor.PORT), timeout=10) as s:
        s.sendall(f"GET http://[ HTTP/1.1\r\nHost: 127.0.0.1:{monitor.PORT}\r\n\r\n".encode())
        assert int(s.recv(1000).split()[1]) == 400


def test_automatic_start_needs_a_real_true(server, monkeypatch):
    asked = []
    monkeypatch.setattr(monitor.tray, "set_autostart", lambda enable: asked.append(enable) or enable)
    call("POST", "/api/settings/autostart", {"enable": "false"})
    assert asked == [False]


def test_infinite_size_for_the_large_files_search_uses_the_default(server, monkeypatch):
    asked = []
    monkeypatch.setattr(monitor.bigfiles.scanner, "scan_async", lambda threshold: asked.append(threshold) or {"ok": True})
    assert call("POST", "/api/bigfiles/scan", {"min": float("inf")})[0] == 200
    assert asked == [monitor.bigfiles.DEFAULT_MIN]


@pytest.mark.parametrize("name, session, ours", [("pythonw.exe", 1, True), ("node.exe", 1, False), ("python.exe", 0, False)])
def test_browser_opens_only_if_the_port_belongs_to_a_monitor_of_this_session(monkeypatch, name, session, ours):
    def taken(*a):
        raise OSError("in use")
    opened, told = [], []
    listening = SimpleNamespace(pid=77, status=monitor.psutil.CONN_LISTEN, laddr=(monitor.HOST, monitor.PORT))
    monkeypatch.setattr(monitor, "Server", taken)
    monkeypatch.setattr(monitor.sys, "argv", ["monitor.py"])
    monkeypatch.setattr(monitor.psutil, "net_connections", lambda kind: [listening])
    monkeypatch.setattr(monitor, "system_processes", lambda: [SimpleNamespace(pid=77, image=name, session=session),
                                                              SimpleNamespace(pid=monitor.os.getpid(), image="python.exe", session=1)])
    monkeypatch.setattr(monitor, "open_as_user", opened.append)
    monkeypatch.setattr(monitor, "notice", told.append)
    monitor.main()
    assert (len(opened), len(told)) == ((1, 0) if ours else (0, 1))
    assert ours or name in told[0]


def test_taken_port_is_reported_at_logon_too_where_there_is_no_console(monkeypatch):
    def taken(*a):
        raise OSError("in use")
    told = []
    monkeypatch.setattr(monitor, "Server", taken)
    monkeypatch.setattr(monitor.sys, "argv", ["monitor.py", "--tray", "--no-browser"])
    monkeypatch.setattr(monitor.sys, "stderr", None)
    monkeypatch.setattr(monitor, "_port_owner", lambda: (False, "node.exe"))
    monkeypatch.setattr(monitor, "notice", told.append)
    monitor.main()
    assert len(told) == 1
