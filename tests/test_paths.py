import importlib
import os
import sys

import pytest

import cleanup
import monitor
import paths
import tray


@pytest.fixture
def packaged(monkeypatch, tmp_path):
    """The modules as PyInstaller would load them; afterwards they go back to how they were."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Program Files\Tweakatoo\Tweakatoo.exe")
    importlib.reload(paths)
    yield paths
    monkeypatch.undo()
    importlib.reload(paths)


def test_from_source_the_data_stays_in_the_program_folder():
    root = os.path.dirname(os.path.abspath(paths.__file__))
    assert paths.DATA == os.path.join(root, "data") and paths.REPORTS == os.path.join(root, "crash_reports")


def test_packaged_data_goes_to_the_folder_of_the_user(packaged):
    expected = os.path.join(os.environ["LOCALAPPDATA"], "Tweakatoo")
    assert os.path.normcase(packaged.USER) == os.path.normcase(expected)
    assert packaged.DATA.startswith(packaged.USER) and packaged.REPORTS.startswith(packaged.USER)


def test_packaged_data_folder_as_administrator_is_the_one_of_the_desktop_user(packaged, monkeypatch):
    monkeypatch.setattr(packaged.winsafe, "is_admin", lambda: True)
    assert os.path.normcase(packaged._local_appdata()) == os.path.normcase(os.environ["LOCALAPPDATA"])


def test_packaged_data_folder_without_file_explorer_is_the_one_of_the_account(packaged, monkeypatch):
    def missing():
        raise PermissionError("File Explorer is not running")
    monkeypatch.setattr(packaged.winsafe, "is_admin", lambda: True)
    monkeypatch.setattr(packaged.winsafe, "_shell_token", missing)
    assert os.path.normcase(packaged._local_appdata()) == os.path.normcase(os.environ["LOCALAPPDATA"])


def test_packaged_automatic_start_launches_the_executable(packaged):
    assert tray.autostart_command() == '"C:\\Program Files\\Tweakatoo\\Tweakatoo.exe" --no-browser --tray'


def test_packaged_pip_cleanup_does_not_start_another_tweakatoo(packaged):
    try:
        importlib.reload(cleanup)
        pip = next(t for t in cleanup.TARGETS if t["id"] == "pip")
        assert pip["cmd"] == ["pip", "cache", "purge"] and pip["tool"] == "pip"
    finally:
        sys.frozen = False
        importlib.reload(paths)
        importlib.reload(cleanup)


def test_every_module_keeps_its_data_where_paths_says():
    """A module that wrote next to the program would fail once installed in Program Files."""
    root = os.path.dirname(os.path.abspath(paths.__file__))
    for name in os.listdir(root):
        if name.endswith(".py") and name not in ("paths.py", "build_app.py", "build_standalone.py"):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                text = f.read()
            assert 'HERE, "data"' not in text and 'HERE, "crash_reports"' not in text, name


def test_monitor_recognizes_the_packaged_program_on_its_port(monkeypatch):
    from types import SimpleNamespace as N
    conn = N(pid=77, status=monitor.psutil.CONN_LISTEN, laddr=(monitor.HOST, monitor.PORT))
    monkeypatch.setattr(monitor.psutil, "net_connections", lambda _k: [conn])
    monkeypatch.setattr(monitor, "system_processes", lambda: [N(pid=77, image="Tweakatoo.exe", session=1), N(pid=os.getpid(), image="python.exe", session=1)])
    assert monitor._port_owner() == (True, "Tweakatoo.exe")
