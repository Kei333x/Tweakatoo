"""Quick benchmark for before/after comparisons: CPU (single core and all cores), memory, system disk and network.

Takes about 30-40 seconds. Results are stored in data\\benchmarks.json and can be compared with each other.
Measurements vary by a few percentage points from one run to the next: differences under 5% are not significant.
"""
import ctypes
import hashlib
import json
import os
import random
import statistics
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from ctypes import wintypes

import psutil

import journal
import network
from winsafe import as_user

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "data", "benchmarks.json")

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
_k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
_k32.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.VirtualAlloc.restype = ctypes.c_void_p
_k32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
_k32.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
INVALID = ctypes.c_void_p(-1).value
NO_BUFFERING, WRITE_THROUGH, SEQUENTIAL, RANDOM = 0x20000000, 0x80000000, 0x08000000, 0x10000000


def _hash_for(seconds, buf):
    n, end = 0, time.perf_counter() + seconds
    while time.perf_counter() < end:
        hashlib.sha256(buf).digest()  # hashlib releases the GIL: threads really do run in parallel
        n += len(buf)
    return n


def cpu_test(seconds=2.5, tries=2):
    """Best of several runs: reduces the effect of other programs using the CPU at that moment."""
    buf = os.urandom(8 * 2**20)
    single = max(_hash_for(seconds, buf) for _ in range(tries)) / seconds / 2**20
    threads = psutil.cpu_count() or 4
    best = 0
    with ThreadPoolExecutor(threads) as ex:
        for _ in range(tries):
            best = max(best, sum(ex.map(lambda _: _hash_for(seconds, buf), range(threads))))
    return {"single": round(single), "multi": round(best / seconds / 2**20), "threads": threads}


def _write(data):
    journal.write_atomic(FILE, lambda f: json.dump(data, f, ensure_ascii=False, indent=1))


def mem_test(size_mb=512, rounds=6):
    src = bytearray(os.urandom(2**20)) * size_mb
    best = 0
    for _ in range(rounds):
        t = time.perf_counter()
        dst = bytes(src)  # 512 MB copy: read + write
        dt = time.perf_counter() - t
        best = max(best, size_mb / dt / 1024)
        del dst
    return {"copy_gbs": round(best, 1)}


def _checked(ok):
    if not ok:
        raise OSError(f"disk test failed (error {ctypes.get_last_error()})")


@contextmanager
def _opened(path, access, disposition, flags):
    h = _k32.CreateFileW(path, access, 0, None, disposition, NO_BUFFERING | flags, None)
    _checked(h != INVALID)
    try:
        yield h
    finally:
        _k32.CloseHandle(h)


def _transfer(fn, h, buf, size):
    done = wintypes.DWORD()
    _checked(fn(h, buf, size, ctypes.byref(done), None) and done.value == size)


def disk_test(size_mb=1024, chunk_mb=4, random_seconds=3):
    tmp = tempfile.gettempdir()  # where the test file goes, not necessarily on the system drive
    if psutil.disk_usage(tmp).free < (size_mb * 2**20) * 5:
        return {"error": "not enough free space"}
    path = os.path.join(tmp, f"mp-bench-{uuid.uuid4().hex[:8]}.bin")
    chunk = chunk_mb * 2**20
    buf = _k32.VirtualAlloc(None, chunk, 0x3000, 0x04)
    if not buf:
        return {"error": "not enough memory"}
    ctypes.memmove(buf, os.urandom(chunk), chunk)
    out = {}
    try:
        with _opened(path, 0xC0000000, 2, WRITE_THROUGH | SEQUENTIAL) as h:
            t = time.perf_counter()
            for _ in range(size_mb // chunk_mb):
                _transfer(_k32.WriteFile, h, buf, chunk)
            out["seq_write"] = round(size_mb / (time.perf_counter() - t))
        best = 0
        for _ in range(2):
            with _opened(path, 0x80000000, 3, SEQUENTIAL) as h:
                t = time.perf_counter()
                for _ in range(size_mb // chunk_mb):
                    _transfer(_k32.ReadFile, h, buf, chunk)
                best = max(best, size_mb / (time.perf_counter() - t))
        out["seq_read"] = round(best)
        # Random 4 KB reads, one at a time (QD1): measures latency, which is what you feel when opening programs
        with _opened(path, 0x80000000, 3, RANDOM) as h:
            blocks = size_mb * 256
            lat = []
            end = time.perf_counter() + random_seconds
            while time.perf_counter() < end:
                _checked(_k32.SetFilePointerEx(h, random.randrange(blocks) * 4096, None, 0))
                t = time.perf_counter()
                _transfer(_k32.ReadFile, h, buf, 4096)
                lat.append(time.perf_counter() - t)
        out["rand4k_iops"] = round(len(lat) / sum(lat)) if lat else 0
        out["rand4k_us"] = round(statistics.median(lat) * 1e6) if lat else 0
    except OSError as e:
        return {"error": str(e)}
    finally:
        _k32.VirtualFree(buf, 0, 0x8000)
        try:
            os.remove(path)
        except OSError:
            pass
    return out


def net_test():
    rows = network.stability_test(pings=10, interval=0.1)
    public = [r for r in rows if r["label"] != "Home router"]
    inet = [r for r in public if r["avg"] is not None]
    dns = [ip for ip in network.system_dns() if ":" not in ip]
    dtimes = []
    if dns:
        for n in network.DNS_NAMES[:5]:
            network.dns_query(dns[0], n)  # warms up the DNS server cache
            t = network.dns_query(dns[0], n)
            if t is not None:
                dtimes.append(t)
    return {"latency": min((r["avg"] for r in inet), default=None), "jitter": max((r["jitter"] for r in inet), default=None),
            "lost": sum(r["lost"] for r in public), "dns": round(statistics.median(dtimes), 1) if dtimes else None}


# ---------------------------------------------------------------- running and storage

METRICS = [  # key, label, unit, higher is better
    ("cpu.single", "CPU, single core", "MB/s", True), ("cpu.multi", "CPU, all cores", "MB/s", True),
    ("mem.copy_gbs", "Memory (copy)", "GB/s", True),
    ("disk.seq_read", "Disk, sequential read", "MB/s", True), ("disk.seq_write", "Disk, sequential write", "MB/s", True),
    ("disk.rand4k_iops", "Disk, random 4K reads", "IOPS", True), ("disk.rand4k_us", "Disk, 4K latency", "µs", False),
    ("net.latency", "Network, internet latency", "ms", False), ("net.jitter", "Network, jitter", "ms", False), ("net.dns", "DNS, response time", "ms", False),
]


def _load():
    """Raises OSError if the archive exists but cannot be read, so that it is never replaced by an empty one."""
    try:
        with as_user(), open(FILE, encoding="utf-8-sig") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict) and "id" in r and "ts" in r]
    except FileNotFoundError:
        return []
    except ValueError:
        pass
    with as_user():
        os.replace(FILE, f"{os.path.splitext(FILE)[0]}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.json")
    return []


class Bench:
    def __init__(self):
        self.lock = threading.Lock()
        self.archive = threading.Lock()  # one read-and-rewrite of the results at a time
        self.status = None

    def start(self, label):
        with self.lock:
            if self.status and self.status.get("state") == "running":
                return {"ok": False, "msg": "A benchmark is already running."}
            self.status = {"state": "running", "step": "CPU", "started": time.time()}
        threading.Thread(target=self._run, args=(label,), daemon=True).start()
        return {"ok": True}

    def _step(self, s):
        with self.lock:
            self.status["step"] = s

    def _run(self, label):
        res = {"id": uuid.uuid4().hex[:10], "ts": time.time(), "label": label or time.strftime("%d/%m/%Y %H:%M"),
               "load_cpu": psutil.cpu_percent(1.0)}
        try:
            res["cpu"] = cpu_test()
            self._step("memory")
            res["mem"] = mem_test()
            self._step("disk")
            with as_user():
                res["disk"] = disk_test()
            self._step("network")
            res["net"] = net_test()
            res["duration"] = round(time.time() - res["ts"])
            with self.archive:
                _write(_load() + [res])
            journal.add("bench", f"Benchmark: {res['label']}", f"CPU {res['cpu']['single']}/{res['cpu']['multi']} MB/s · disk {res['disk'].get('seq_read', '?')} MB/s",
                        after={"bench_id": res["id"]})
            with self.lock:
                self.status = {"state": "done", "id": res["id"]}
        except Exception as e:
            with self.lock:
                self.status = {"state": "error", "msg": str(e)}

    def results(self):
        try:
            with self.archive:
                return sorted(_load(), key=lambda r: r["ts"], reverse=True)
        except OSError:
            return []

    def delete(self, rid):
        with self.archive:
            try:
                data = [r for r in _load() if r["id"] != rid]  # first: nothing is touched if it cannot be read
                journal.remove_where(lambda e: e["kind"] == "bench" and (e.get("after") or {}).get("bench_id") == rid)
                _write(data)
            except OSError as e:  # the error the server already reports to the page
                raise journal.JournalError(f"Benchmark results not available: {e}") from e


bench = Bench()

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in (("cpu", cpu_test), ("mem", mem_test), ("disk", disk_test), ("net", net_test)):
        t = time.time()
        print(name, fn(), f"({time.time() - t:.1f} s)")
