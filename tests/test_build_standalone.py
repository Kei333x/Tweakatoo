import os
import re
import subprocess

import pytest

import build_standalone

ROOT = build_standalone.HERE


@pytest.fixture
def dist(tmp_path, monkeypatch):
    monkeypatch.setattr(build_standalone, "DIST", str(tmp_path))
    build_standalone.main()
    return tmp_path


def test_main_embeds_the_script_unchanged(dist):
    with open(os.path.join(ROOT, "crash_analyzer.ps1"), encoding="utf-8-sig", newline="") as f:
        source = f.read()
    for name in ("CrashAnalyzer.bat", "CrashAnalyzer-Quick-EN.bat"):
        data = (dist / name).read_bytes()
        assert data.startswith(b"@echo off\r\n") and data.count(b"\n") == data.count(b"\r\n")
        text = data.decode("utf-8")
        assert text.count(build_standalone.MARK) == 1
        assert text.split(build_standalone.MARK + "\r\n")[1] == source


def test_main_only_the_quick_version_presets_the_mode(dist):
    assert "CRASH_MODE=quick" in (dist / "CrashAnalyzer-Quick-EN.bat").read_text(encoding="utf-8").split(build_standalone.MARK)[0]
    assert "CRASH_MODE" not in (dist / "CrashAnalyzer.bat").read_text(encoding="utf-8").split(build_standalone.MARK)[0]


def _launchers():
    with open(os.path.join(ROOT, "CrashAnalyzer.bat"), encoding="utf-8") as f:
        return {"CrashAnalyzer.bat": f.read(), "standalone": build_standalone.HEADER}


@pytest.mark.parametrize("name", ["CrashAnalyzer.bat", "standalone"])
def test_launcher_checks_rights_without_the_server_service(name):
    # "net session" also fails when the Server service is off: the file asked for permission again and again
    text = _launchers()[name]
    assert "net session" not in text and r"%SystemRoot%\System32\fltmc.exe" in text


@pytest.mark.parametrize("args", [[], ["-Mode", "quick", "-OutDir", r"C:\my reports\one"]])
def test_launcher_keeps_the_parameters_when_it_asks_for_rights(tmp_path, args):
    """The restart line runs for real, without asking for administrator rights and on a harmless file."""
    text = _launchers()["CrashAnalyzer.bat"]
    settings = "\n".join(re.findall(r'^set "CRASH(?:BAT|ARGS)=.*$', text, re.M))
    line = next(x.strip() for x in text.splitlines() if "-Verb RunAs" in x).replace("-Verb RunAs", "-Wait -WindowStyle Hidden")
    folder = tmp_path / "with space"
    folder.mkdir()
    bat, out = folder / "launch.bat", tmp_path / "out.txt"
    bat.write_text(f'@echo off\nif defined AGAIN (\n>"{out}" echo [%*]\nexit /b\n)\nset AGAIN=1\n{settings}\n{line}\n', encoding="ascii")
    subprocess.run([str(bat)] + args, timeout=60, check=True)
    assert out.read_text().strip() == f"[{subprocess.list2cmdline(args)}]"
