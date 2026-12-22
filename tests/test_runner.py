"""These tests run real PowerShell without administrator rights; the elevated process is always a fake."""
import subprocess

import pytest

import runner


@pytest.fixture(autouse=True)
def temp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path


STEPS = "$Results['a'] = 'before'; Save-Results; "


def test_run_timeout_returns_what_was_saved(temp_dir):
    with pytest.raises(runner.RunError, match="too long") as e:
        runner.run(STEPS + "Start-Sleep 60", timeout=6)
    assert e.value.partial == {"a": "before"}
    assert list(temp_dir.iterdir()) == []


def test_run_script_that_dies_returns_what_was_saved():
    with pytest.raises(runner.RunError) as e:
        runner.run(STEPS + "[Environment]::Exit(1)")
    assert e.value.partial == {"a": "before"}


def test_run_error_keeps_the_saved_results():
    with pytest.raises(runner.RunError, match="boom") as e:
        runner.run(STEPS + "throw 'boom'")
    assert e.value.partial == {"a": "before"}


def test_run_success_returns_only_the_final_results():
    assert runner.run(STEPS + "$Results['a'] = 'after'") == {"a": "after"}


def test_answer_ignores_a_line_cut_short(tmp_path):
    (tmp_path / "x").write_text('{"a": 1}\n{"a": 2, "b', encoding="utf-8")
    assert runner._answer(str(tmp_path / "x")) == {"a": 1}


def test_run_script_impossible_to_start_is_a_run_error(monkeypatch):
    def fail(*_a, **_k):
        raise OSError("no such program")
    monkeypatch.setattr(runner.subprocess, "run", fail)
    with pytest.raises(runner.RunError, match="could not be started"):
        runner.run("1")


@pytest.mark.parametrize("stops, message", [(True, "was stopped"), (False, "may still be running")])
def test_run_elevated_script_has_a_time_limit(monkeypatch, stops, message):
    class Fake:
        terminated = False

        def __init__(self, exe, args):
            pass

        def wait(self, timeout=None):
            assert timeout is not None, "unlimited wait"
            if not (self.terminated and stops):
                raise subprocess.TimeoutExpired("x", timeout)

        def terminate(self):
            self.terminated = True
    monkeypatch.setattr(runner, "is_admin", lambda: False)
    monkeypatch.setattr(runner, "ElevatedProcess", Fake)
    with pytest.raises(runner.RunError, match=message):
        runner.run("1", admin=True, timeout=1)
