"""Everything happens inside tmp_path; the paths to classify are invented (tmp_path itself is below %TEMP%)."""
import _winapi
import os
import time

import pytest

import bigfiles
import cleanup
import runner

DAY = 86400
NOW = time.time()


def reason(path, days=400):
    return bigfiles.classify(path, path.rsplit("\\", 1)[1], 2 ** 30, NOW - days * DAY, NOW)[3]


@pytest.mark.parametrize("path", [
    r"D:\Temp\holiday.mkv", r"C:\tmp\project.zip", r"D:\Backup\Users\me\AppData\Local\Temp\a.bin", r"D:\old disk\Windows\Temp\a.bin",
    r"C:\Program Files\App\data.tmp", r"D:\Work\drawing.tmp"])
def test_classify_files_outside_the_real_temp_folders_are_not_leftovers(path):
    assert reason(path) == ""


def test_classify_old_files_in_the_real_temp_folders_are_leftovers():
    assert reason(r"C:\Users\someone\AppData\Local\Temp\a.bin") and reason(os.path.join(cleanup.WINDIR, r"Temp\a.bin"))
    assert not reason(r"C:\Users\someone\AppData\Local\Temp\a.bin", days=1)


@pytest.mark.parametrize("name", ["a.iso.aria2", "a.mkv.!qb", "a.mkv.!ut", "a.mkv.bc!", "a.dctmp", "a.download"])
def test_classify_downloads_that_can_be_resumed_are_not_leftovers(name):
    cat, note, _, why = bigfiles.classify("D:\\Films\\" + name, name, 2 ** 30, NOW - 400 * DAY, NOW)
    assert why == "" and "resume" in note


def test_classify_browser_downloads_are_leftovers_after_a_week():
    assert reason(r"D:\x\a.zip.crdownload", days=8) and not reason(r"D:\x\a.zip.crdownload", days=6)
    assert reason(r"C:\Users\me\Downloads\a.zip.part", days=8) and not reason(r"D:\Backup\archive.part")


def item(path, **kw):
    st = os.lstat(path)
    return {"path": str(path), "name": os.path.basename(path), "size": st.st_size, "mtime": st.st_mtime, "is_dir": os.path.isdir(path), "note": "",
            "cleanup": "", "cat": "", "reason": "x", "deletable": True, "warn": "", "in_use": False, "admin": False, "bin_ok": False,
            "stamp": [st.st_size, st.st_mtime_ns], "seen": time.time(), **kw}


@pytest.fixture
def scanner(journal, monkeypatch):
    monkeypatch.setattr(bigfiles, "is_admin", lambda: False)
    monkeypatch.setattr(bigfiles, "recycle", lambda path: pytest.fail("the Recycle Bin was used"))
    monkeypatch.setattr(runner, "run", lambda *a, **k: pytest.fail("elevated script started"))
    return bigfiles.BigFiles()


@pytest.fixture
def old(tmp_path):
    folder = tmp_path / "real"
    folder.mkdir()
    f = folder / "old.tmp"
    f.write_bytes(b"x" * 1000)
    os.utime(f, (NOW - 90 * DAY, NOW - 90 * DAY))
    return f


def test_delete_unchanged_file_frees_space(scanner, old):
    scanner.orphans = [item(old)]
    r = scanner.delete([str(old)], permanent=True)
    assert r["ok"] and r["freed"] == 1000 and r["binned"] == 0 and not old.exists()


@pytest.mark.parametrize("admin", [False, True])
def test_delete_file_rewritten_after_the_search_is_refused(scanner, old, admin):
    scanner.orphans = [item(old, admin=admin)]
    old.write_bytes(b"y" * 1000)
    r = scanner.delete([str(old)], permanent=True)
    assert not r["ok"] and "changed" in r["results"][0]["msg"] and old.exists() and r["freed"] == 0


def test_delete_through_a_folder_replaced_by_a_link_is_refused(scanner, old, tmp_path):
    scanner.orphans = [item(old)]
    os.rename(old.parent, tmp_path / "moved")
    _winapi.CreateJunction(str(tmp_path / "moved"), str(tmp_path / "real"))
    r = scanner.delete([str(old)], permanent=True)
    assert not r["ok"] and "link" in r["results"][0]["msg"] and old.exists()


def test_delete_leftover_folder_used_again_after_the_search_is_refused(scanner, old):
    scanner.orphans = [item(old.parent, admin=True, seen=time.time() - 60)]
    (old.parent / "new.bin").write_bytes(b"x")
    r = scanner.delete([str(old.parent)])
    assert not r["ok"] and "changed" in r["results"][0]["msg"] and old.exists()


def test_delete_space_of_recycled_files_is_not_counted_as_freed(scanner, old, monkeypatch, journal):
    def fake(path):
        os.remove(path)
        return True, True
    monkeypatch.setattr(bigfiles, "recycle", fake)
    monkeypatch.setattr(bigfiles, "fits_bin", lambda path, size: True)
    scanner.orphans = [item(old, bin_ok=True)]
    r = scanner.delete([str(old)])
    assert r["ok"] and r["freed"] == 0 and r["binned"] == 1000 and r["results"][0]["binned"] == 1000
    assert "Freed" not in journal.entries()[0]["detail"]


def test_delete_file_that_no_longer_fits_the_bin_is_not_deleted_for_good(scanner, old, monkeypatch):
    monkeypatch.setattr(bigfiles, "bin_limit", lambda root: 0)
    scanner.orphans = [item(old, bin_ok=True)]
    r = scanner.delete([str(old)])
    assert not r["ok"] and old.exists()


def test_delete_hard_link_frees_nothing(scanner, old, tmp_path):
    os.link(old, tmp_path / "other")
    scanner.orphans = [item(old)]
    assert scanner.delete([str(old)], permanent=True)["freed"] == 0


def test_delete_chooses_by_exact_path(scanner, old):
    scanner.orphans = [item(old)]
    assert not scanner.delete([str(old).upper()], permanent=True)["ok"] and old.exists()


def test_delete_errors_starting_the_elevated_script_are_journaled(scanner, old, monkeypatch, journal):
    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(runner, "run", full)
    scanner.orphans = [item(old, admin=True)]
    r = scanner.delete([str(old)])
    assert not r["ok"] and len(journal.entries()) == 1


def test_admin_delete_checks_the_file_again(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    names = ["same", "changed", "open"]
    for n in names:
        (tmp_path / n).write_text("x")
    stamps = [bigfiles.stamp(str(tmp_path / n)) for n in names]
    stamps[1] = [1, stamps[1][1] - 10 ** 9]
    with open(tmp_path / "open"):
        res = runner.run(bigfiles._ADMIN_DELETE_PS, {"paths": [str(tmp_path / n) for n in names], "stamps": stamps})
    assert res["p0"] == "ok" and "changed" in res["p1"] and "in use" in res["p2"]
    assert [(tmp_path / n).exists() for n in names] == [False, True, True]


@pytest.fixture
def scan(scanner, monkeypatch):
    def run(folder):
        monkeypatch.setattr(bigfiles, "fixed_drives", lambda: [str(folder)])
        monkeypatch.setattr(bigfiles, "LEFTOVER_DIRS", [])
        scanner.threshold = 1
        scanner._scan_inner()
        return scanner.state()
    return run


def test_scan_files_extracted_today_with_an_old_date_are_not_leftovers(scan, old):
    assert scan(old.parent)["orphans"] == []


@pytest.mark.parametrize("head,expected", [(b"MDMP", 1), (b"PAGEDU64", 1), (b"\x03\x01oracle", 0)])
def test_scan_only_real_crash_dumps_are_leftovers(scan, old, monkeypatch, head, expected):
    f = old.parent / "backup.dmp"
    f.write_bytes(head + b"x" * 50)
    old.unlink()
    monkeypatch.setattr(bigfiles, "touched", lambda st: NOW - 90 * DAY)
    monkeypatch.setattr(bigfiles, "_TEMP", bigfiles.re.compile("(?!)"))
    monkeypatch.setattr(bigfiles, "_COVERED", [])
    assert len(scan(old.parent)["orphans"]) == expected
