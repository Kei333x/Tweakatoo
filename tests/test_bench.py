import ctypes
import json
import os

import pytest

import bench


class FakeKernel:
    """Stands in for kernel32: files are only created in the temporary folder, nothing is measured."""

    def __init__(self, failing_open=0, failing_io=""):
        self.failing_open, self.failing_io = failing_open, failing_io
        self.opens, self.open_handles, self.buffers = 0, set(), []

    def VirtualAlloc(self, _, size, *a):
        self.buffers.append(ctypes.create_string_buffer(size))
        return ctypes.addressof(self.buffers[-1])

    def VirtualFree(self, *a):
        return 1

    def CreateFileW(self, path, *a):
        self.opens += 1
        if self.opens == self.failing_open:
            return bench.INVALID
        with open(path, "ab"):
            pass
        self.open_handles.add(self.opens)
        return self.opens

    def CloseHandle(self, h):
        self.open_handles.discard(h)
        return 1

    def _io(self, name, size, done):
        ok = name != self.failing_io
        done._obj.value = size if ok else 0
        return int(ok)

    def WriteFile(self, h, buf, size, done, _):
        return self._io("write", size, done)

    def ReadFile(self, h, buf, size, done, _):
        return self._io("read", size, done)

    def SetFilePointerEx(self, *a):
        return 1


@pytest.fixture
def disk(tmp_path, monkeypatch):
    monkeypatch.setattr(bench.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(bench.psutil, "disk_usage", lambda _: type("U", (), {"free": 10**12})())

    def run(**fake):
        kernel = FakeKernel(**fake)
        monkeypatch.setattr(bench, "_k32", kernel)
        result = bench.disk_test(size_mb=8, chunk_mb=4, random_seconds=0.01)
        assert not kernel.open_handles and not os.listdir(tmp_path)
        return result

    return run


@pytest.fixture
def archive(tmp_path, monkeypatch, journal):
    path = tmp_path / "benchmarks.json"
    monkeypatch.setattr(bench, "FILE", str(path))
    return path


@pytest.mark.parametrize("fake", [{"failing_open": 1}, {"failing_open": 2}, {"failing_open": 4},
                                  {"failing_io": "write"}, {"failing_io": "read"}])
def test_disk_test_failure_reports_an_error_instead_of_a_speed(disk, fake):
    assert set(disk(**fake)) == {"error"}


def test_disk_test_success_reports_speeds(disk):
    assert set(disk()) == {"seq_write", "seq_read", "rand4k_iops", "rand4k_us"}


def test_write_interrupted_keeps_the_previous_results(archive):
    archive.write_text('[{"id": "a", "ts": 1}]', encoding="utf-8")

    with pytest.raises(TypeError):
        bench._write([{"id": "b", "ts": object()}])

    assert json.loads(archive.read_text(encoding="utf-8")) == [{"id": "a", "ts": 1}]


def test_damaged_archive_is_set_aside_before_being_replaced(archive):
    archive.write_text('[{"id": "a"', encoding="utf-8")

    assert bench.bench.results() == []
    bench._write([])

    assert [p.read_text(encoding="utf-8") for p in archive.parent.glob("benchmarks.corrupt-*")] == ['[{"id": "a"']


def test_delete_does_not_overwrite_an_unreadable_archive(archive, monkeypatch):
    archive.write_text('[{"id": "a", "ts": 1}]', encoding="utf-8")
    real = open

    def locked(path, mode="r", *a, **k):
        if path == str(archive) and "r" in mode:
            raise PermissionError("locked")
        return real(path, mode, *a, **k)

    monkeypatch.setattr("builtins.open", locked)

    with pytest.raises(bench.journal.JournalError):
        bench.bench.delete("x")
    monkeypatch.undo()

    assert json.loads(archive.read_text(encoding="utf-8")) == [{"id": "a", "ts": 1}]


def test_net_test_offline_counts_the_lost_packets(monkeypatch):
    rows = [{"label": "Cloudflare", "avg": None, "jitter": None, "lost": 10},
            {"label": "Google", "avg": None, "jitter": None, "lost": 10}]
    monkeypatch.setattr(bench.network, "stability_test", lambda **k: rows)
    monkeypatch.setattr(bench.network, "system_dns", lambda: [])

    assert bench.net_test()["lost"] == 20
