"""Everything happens inside tmp_path: no real cache, service, Docker or Recycle Bin is touched."""
import _winapi
import os
import subprocess
import time
from types import SimpleNamespace

import pytest

import cleanup
import runner

OLD = time.time() - 30 * 86400


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """An old folder with an old file, a recent file and a link to a folder that must survive."""
    monkeypatch.setattr(cleanup, "is_admin", lambda: False)
    monkeypatch.setattr(cleanup, "touched", lambda st: st.st_mtime)  # the creation date cannot be set from here
    outside, temp = tmp_path / "outside", tmp_path / "temp"
    (temp / "app" / "sub").mkdir(parents=True)
    outside.mkdir()
    for f in (outside / "precious.txt", temp / "app" / "old.txt", temp / "app" / "sub" / "old.txt", temp / "app" / "new.txt"):
        f.write_bytes(b"x" * 100)
    _winapi.CreateJunction(str(outside), str(temp / "app" / "link"))
    for p in (outside / "precious.txt", temp / "app" / "old.txt", temp / "app" / "sub" / "old.txt", temp / "app" / "sub", temp / "app"):
        os.utime(p, (OLD, OLD))
    return temp


def target(temp, **kw):
    return {"id": "x", "group": "g", "title": "Test", "clean": "files", "paths": [str(temp)], "age": 86400, **kw}


def test_clean_age_is_checked_file_by_file(tree):
    cleanup.Cleaner()._clean_one(target(tree))
    assert (tree / "app" / "new.txt").exists()
    assert not (tree / "app" / "old.txt").exists() and not (tree / "app" / "sub").exists()
    assert (tree.parent / "outside" / "precious.txt").exists()


def test_clean_files_extracted_today_with_an_old_date_stay(tree, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(cleanup, "is_admin", lambda: False)
    cleanup.Cleaner()._clean_one(target(tree))
    assert (tree / "app" / "old.txt").exists()


def test_clean_name_ending_with_a_dot_does_not_delete_another_file(tree):
    dotted = "\\\\?\\" + str(tree / "a.txt.")
    open(dotted, "w").close()
    os.utime(dotted, (OLD, OLD))
    (tree / "a.txt").write_text("recent")
    cleanup.Cleaner()._clean_one(target(tree))
    assert os.listdir(tree) == ["a.txt", "app"]


def test_clean_folder_that_is_a_link_is_reported(tree):
    assert "link" in cleanup.Cleaner()._clean_one(target(tree / "app" / "link"))
    assert (tree.parent / "outside" / "precious.txt").exists()


def test_elevated_temp_cleanup_checks_age_file_by_file(tree, monkeypatch, tmp_path):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    code = """
      Get-ChildItem -LiteralPath $In.p -Recurse -Force | Where-Object { $_.Name -match '^(old.txt|sub|app)$' } | ForEach-Object { $_.CreationTime = (Get-Date).AddDays(-30) }
      foreach ($f in 'app\\old.txt', 'app\\sub\\old.txt', 'app\\sub', 'app') { (Get-Item -LiteralPath (Join-Path $In.p $f)).LastWriteTime = (Get-Date).AddDays(-30) }
      Get-ChildItem -LiteralPath $In.p -Force | ForEach-Object { Remove-Old $_.FullName }"""
    runner.run(cleanup.PS_REMOVE_TREE + code, {"p": str(tree)})
    assert (tree / "app" / "new.txt").exists() and not (tree / "app" / "old.txt").exists() and not (tree / "app" / "sub").exists()
    assert (tree.parent / "outside" / "precious.txt").exists()


def test_windows_temp_uses_the_check_file_by_file():
    code = next(t["ps"] for t in cleanup.TARGETS if t["id"] == "wintemp")
    assert "Remove-Old" in code and "Remove-Tree" not in code


@pytest.mark.parametrize("path", ["C:\\", cleanup.HOME, os.path.dirname(cleanup.HOME), cleanup.WINDIR, "Temp", ""])
def test_temp_variable_pointing_to_a_folder_with_other_things_is_ignored(monkeypatch, path):
    monkeypatch.setenv("TEMP", path)
    assert cleanup._temp_dir() == ""


def test_size_does_not_follow_links_and_counts_hard_links_once_complete(tree, tmp_path):
    os.link(tree / "app" / "new.txt", tmp_path / "elsewhere")
    os.link(tree / "app" / "old.txt", tree / "same")
    assert cleanup._size(str(tree)) == 200


@pytest.fixture
def cleaner(journal, monkeypatch):
    def make(*targets):
        monkeypatch.setattr(cleanup, "TARGETS", list(targets))
        monkeypatch.setattr(cleanup, "is_admin", lambda: False)
        return cleanup.Cleaner()
    return make


def test_clean_measures_before_and_after_even_during_a_scan(cleaner, tree):
    c = cleaner(target(tree))
    c.sizes, c.scanning = {"x": 5_000_000}, True
    r = c.clean(["x"])
    assert r["freed"] == 200 and c.sizes["x"] == 100
    assert c.busy is None


def test_scan_started_before_a_cleanup_does_not_bring_back_the_old_size(cleaner, tree, monkeypatch):
    c = cleaner(target(tree))
    real = cleanup._size

    def size(path, *a):
        n = real(path, *a)
        if c.scanning and not c.busy:
            monkeypatch.setattr(cleanup, "_size", real)
            c.clean(["x"])
        return n
    monkeypatch.setattr(cleanup, "_size", size)
    c.scan()
    assert c.sizes["x"] == 100


def test_clean_nothing_chosen_is_not_a_success(cleaner):
    assert not cleaner().clean(["unknown"])["ok"]


def test_clean_errors_starting_the_script_are_journaled(cleaner, monkeypatch, journal):
    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(runner, "run", full)
    r = cleaner(target("C:\\none", clean="ps", ps="")).clean(["x"])
    assert not r["ok"] and len(journal.entries()) == 1


def docker(monkeypatch, host="npipe:////./pipe/x", info=0, prune=0):
    calls = []

    def run(args, **k):
        calls.append(args[1:])
        code = info if args[1] == "info" else prune if "prune" in args else 0
        return SimpleNamespace(returncode=code, stdout=host, stderr="broken")
    monkeypatch.setattr(cleanup, "is_admin", lambda: False)
    monkeypatch.setattr(cleanup, "_which", lambda n: "docker.exe")
    monkeypatch.setattr(cleanup, "subprocess", SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired))
    return calls


@pytest.mark.parametrize("kw", [{"info": 1}, {"prune": 1}, {"host": "ssh://server"}])
def test_docker_failures_are_not_reported_as_ok(monkeypatch, kw):
    calls = docker(monkeypatch, **kw)
    with pytest.raises(RuntimeError):
        cleanup.Cleaner()._clean_one({"clean": "docker"})
    assert "prune" in kw or not any("prune" in c for c in calls)


def test_docker_success(monkeypatch):
    calls = docker(monkeypatch)
    assert "compact" in cleanup.Cleaner()._clean_one({"clean": "docker"})
    assert sum("prune" in c for c in calls) == 2


@pytest.mark.parametrize("result,size,ok", [(0, 0, True), (-2147418113, 0, True), (-2147467259, 5000, False)])
def test_recycle_bin_failure_is_not_reported_as_ok(monkeypatch, result, size, ok):
    shell = SimpleNamespace(SHEmptyRecycleBinW=lambda *a: result)
    monkeypatch.setattr(cleanup, "_recycle_size", lambda: size)
    monkeypatch.setattr(cleanup.ctypes, "windll", SimpleNamespace(shell32=shell))
    if ok:
        cleanup.Cleaner()._clean_one({"clean": "recycle"})
    else:
        with pytest.raises(RuntimeError):
            cleanup.Cleaner()._clean_one({"clean": "recycle"})


@pytest.mark.parametrize("code,ok", [(0, True), (3010, True), (1726, False)])
def test_dism_failure_is_not_reported_as_ok(cleaner, monkeypatch, tmp_path, code, ok):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    dism = next(t for t in cleanup.TARGETS if t["id"] == "dism")
    fake = "function Dism.exe { cmd.exe /c exit %d }; " % code + dism["ps"]
    r = cleaner({**dism, "admin": False, "ps": fake}).clean(["dism"])
    assert r["ok"] is ok and (ok or "1726" in r["results"][0]["msg"])


@pytest.mark.parametrize("was,fails", [("Running", False), ("Stopped", False), ("Running", True)])
def test_windows_update_services_return_to_their_previous_state(monkeypatch, tmp_path, was, fails):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    fake = r"""
      $script:state = @{ wuauserv = $In.was; bits = $In.was }
      function Get-Service { param($Name, $ErrorAction) foreach ($n in $Name) { [pscustomobject]@{ Name = $n; Status = $script:state[$n] } } }
      function Stop-Service { param($Name, [switch]$Force, $ErrorAction) foreach ($n in $Name) { $script:state[$n] = 'Stopped' } }
      function Start-Service { param($Name, $ErrorAction) foreach ($n in $Name) { $script:state[$n] = 'Running' } }
      function Get-ChildItem { if ($In.fails) { throw 'listing failed' } }
      function Remove-Tree { throw 'must not be reached' }
    """
    code = next(t["ps"] for t in cleanup.TARGETS if t["id"] == "wudownload")
    body = fake + "try { " + code + "; $Results['r'] = 'ok' } catch { $Results['r'] = \"$_\" }; $Results['s'] = @($script:state.Values | Sort-Object -Unique)"
    res = runner.run(body, {"was": was, "fails": fails})
    assert res["s"] in (was, [was]) and (res["r"] != "ok") is fails


@pytest.mark.parametrize("code,exists,outcome", [(0, True, "ok"), (5, True, "diskpart failed (code 5)"), (0, False, "not found")])
def test_docker_disk_failures_are_not_reported_as_ok(monkeypatch, tmp_path, code, exists, outcome):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    disk = tmp_path / "docker_data.vhdx"
    if exists:
        disk.write_bytes(b"")
    fake = r"""
      $script:calls = @()
      function Get-Process { }
      function Stop-Process { }
      function Start-Sleep { }
      function Get-Command { }
      function wsl.exe { $script:calls += 'wsl' }
      function diskpart.exe { $script:calls += "diskpart $args"; cmd.exe /c exit $In.code }
    """
    body = fake + "$env:TEMP = $In.tmp; try { " + cleanup._VHD_PS + "; $Results['r'] = 'ok' } catch { $Results['r'] = \"$_\" }; $Results['c'] = @($script:calls)"
    res = runner.run(body, {"vhd": str(disk), "code": code, "tmp": str(tmp_path)})
    assert outcome in res["r"]
    assert len(res["c"] or []) == (0 if not exists else 3 if code else 2)  # after a failure the disk is detached
