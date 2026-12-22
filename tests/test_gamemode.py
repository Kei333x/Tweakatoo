"""No program is really closed or started: psutil, taskkill and wsl.exe are replaced."""
import json
import subprocess
from types import SimpleNamespace

import pytest

import gamemode

EXES = {"A.exe": r"C:\Apps\A.exe", "B.exe": r"C:\Apps\B.exe", "Docker Desktop.exe": r"C:\Docker\Docker Desktop.exe"}


@pytest.fixture
def game(tmp_path, monkeypatch, journal):
    """`running`: the programs that are open; `refuse`: those that do not close."""
    g = SimpleNamespace(running=set(), refuse=set(), calls=[], started=[], wsl=b"", wsl_code=0, wsl_hangs=False, path=tmp_path / "gamemode.json")
    monkeypatch.setattr(gamemode, "DATA", str(tmp_path))
    monkeypatch.setattr(gamemode, "STATE", str(g.path))
    monkeypatch.setattr(gamemode, "SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setattr(gamemode.time, "sleep", lambda s: None)
    monkeypatch.setattr(gamemode, "_procs", lambda name: [SimpleNamespace(pid=1, info={"name": name, "ppid": 0, "exe": EXES[name]})] if name in g.running else [])

    def fake_run(args, **kwargs):
        g.calls.append(args)
        if "--shutdown" in args and g.wsl_hangs:
            raise subprocess.TimeoutExpired(args, 60)
        if "/IM" in args and args[-1] not in g.refuse:
            g.running.discard(args[-1])
        return SimpleNamespace(returncode=g.wsl_code if "wsl.exe" in args[0] else 0, stdout=g.wsl)
    monkeypatch.setattr(gamemode.subprocess, "run", fake_run)
    monkeypatch.setattr(gamemode, "start_app", g.started.append)
    monkeypatch.setattr(gamemode.os.path, "isfile", lambda p: True)
    g.state = lambda: json.loads(g.path.read_text(encoding="utf-8"))
    return g


def names(state):
    return [c["name"] for c in state["closed"]]


def test_activate_interrupted_still_knows_the_closed_apps(game, monkeypatch):
    game.running |= {"A.exe", "B.exe"}
    gamemode.save_settings({"apps": ["A.exe", "B.exe"], "docker": False, "wsl": False})
    real = gamemode._close

    def crash(name, force):
        if name == "B.exe":
            raise KeyboardInterrupt
        return real(name, force)
    monkeypatch.setattr(gamemode, "_close", crash)
    with pytest.raises(KeyboardInterrupt):
        gamemode.activate()
    assert game.state()["active"] and "A.exe" in names(game.state())
    assert gamemode.deactivate()["ok"] and game.started == [EXES["A.exe"]]


def test_activate_wsl_that_hangs_does_not_lose_the_apps(game):
    game.running.add("A.exe")
    game.wsl, game.wsl_hangs = "Ubuntu\r\n".encode("utf-16-le"), True
    gamemode.save_settings({"apps": ["A.exe"], "docker": False})
    res = gamemode.activate()
    assert res["ok"] and "WSL: did not shut down" in res["report"]
    assert names(game.state()) == ["A.exe"] and game.state()["wsl"] is False


def test_activate_reports_docker_that_does_not_close(game):
    game.running.add("Docker Desktop.exe")
    game.refuse.add("Docker Desktop.exe")
    gamemode.save_settings({"wsl": False})
    assert "Docker Desktop: will not close" in gamemode.activate()["report"]
    assert game.state()["docker"] is None


@pytest.mark.parametrize("text, running", [
    ("Ubuntu-22.04\r\n", True), ("docker-desktop\r\n", True), ("There are no running distributions.\r\n", False),
    ("Non sono presenti distribuzioni in esecuzione.\r\n", False), ("", False)])
@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-8"])
def test_wsl_running_ignores_messages(game, text, running, encoding):
    game.wsl = text.encode(encoding)
    assert gamemode._wsl_running() is running


def test_activate_settings_changed_after_the_confirmation_closes_nothing(game, monkeypatch):
    monkeypatch.setattr(gamemode, "_close", lambda *a: pytest.fail("executed"))
    assert gamemode.activate({**gamemode.settings(), "force": True, "apps": ["other.exe"]})["ok"] is False


def test_activate_unwritable_state_closes_nothing(game, monkeypatch):
    game.running.add("A.exe")
    gamemode.save_settings({"apps": ["A.exe"]})

    def full(*_a):
        raise OSError("disk full")
    monkeypatch.setattr(gamemode, "_write", full)
    assert gamemode.activate()["ok"] is False
    assert game.calls == [] and game.running == {"A.exe"}


def test_activate_unreadable_state_does_not_replace_it(game, monkeypatch):
    game.path.write_text(json.dumps({"active": True, "closed": [{"name": "A.exe", "exe": EXES["A.exe"]}]}))
    real = open

    def locked(path, mode="r", *a, **k):
        if str(path) == str(game.path) and "r" in mode:
            raise PermissionError("locked")
        return real(path, mode, *a, **k)
    with monkeypatch.context() as m:
        m.setattr("builtins.open", locked)
        assert gamemode.activate()["ok"] is False and gamemode.deactivate()["ok"] is False
    assert names(game.state()) == ["A.exe"]


def test_write_interrupted_keeps_the_previous_state(game, monkeypatch):
    gamemode._write(gamemode.STATE, {"active": True, "closed": []})

    def interrupted(_data, f, **_k):
        f.write('{"act')
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(gamemode.json, "dump", interrupted)
        with pytest.raises(KeyboardInterrupt):
            gamemode._write(gamemode.STATE, {})
    assert game.state()["active"] is True


@pytest.mark.parametrize("content", ["[]", "5", '{"active": true, "closed": ["x", {"exe": 1}]}'])
def test_state_with_the_wrong_shape_is_tolerated(game, content):
    game.path.write_text(content)
    assert gamemode.state().get("closed", []) == []


def test_deactivate_reports_what_could_not_be_reopened(game, monkeypatch):
    game.path.write_text(json.dumps({"active": True, "closed": [{"name": "A.exe", "exe": EXES["A.exe"]}], "docker": EXES["Docker Desktop.exe"]}))

    def fail(exe):
        raise OSError("gone")
    monkeypatch.setattr(gamemode, "start_app", fail)
    assert "A.exe, Docker Desktop.exe" in gamemode.deactivate()["msg"]
