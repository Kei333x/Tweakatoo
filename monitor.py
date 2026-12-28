"""Tweakatoo: local server that exposes the running processes to a web dashboard.

Start:  python monitor.py   ->  opens http://127.0.0.1:8765
Runs locally only (127.0.0.1): no data leaves the PC.
Dependencies: see requirements.txt. Documentation: README.md, CHANGELOG.md, ROADMAP.md.
"""
import os

# Any program of the user can set these in the registry, and Windows gives them to elevated programs too: they make OpenSSL
# (loaded by hashlib, so this comes before every other import) and the .NET of PowerShell load a DLL of its choice.
for _name in list(os.environ):
    if _name.upper().startswith(("OPENSSL_", "COR_", "COMPLUS_")):
        del os.environ[_name]

import ctypes
import hashlib
import hmac
import json
import re
import secrets
import socket
import struct
import sys
import threading
import time
from collections import namedtuple
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import psutil

import actions
import audit
import bench
import bigfiles
import cleanup
import context
import gamemode
import health
import icons
import journal
import language
import network
import paths
import tray
from gpu import GpuMonitor, ENGINE_NAMES
from knowledge import KNOWN, CATEGORY_BY_PATH, MUST_BE_SYSTEM32
from winsafe import SYSTEM32, WINDIR, confirm, is_admin, notice, open_as_user

__version__ = "3.1.0"
HOST, PORT = "127.0.0.1", 8765
HERE = os.path.dirname(os.path.abspath(__file__))
NCPU = psutil.cpu_count() or 1

# ---------------------------------------------------------------- info file

_ver = ctypes.WinDLL("version")
_ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
_ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
_ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
_file_info_cache = {}


def file_info(path):
    """Reads description, company, product and version from the executable's resources."""
    if not path:
        return {}
    if path in _file_info_cache:
        return _file_info_cache[path]
    info = {}
    try:
        size = _ver.GetFileVersionInfoSizeW(path, None)
        if size:
            buf = ctypes.create_string_buffer(size)
            if _ver.GetFileVersionInfoW(path, 0, size, buf):
                p, n = ctypes.c_void_p(), wintypes.UINT()
                langs = []
                if _ver.VerQueryValueW(buf, r"\VarFileInfo\Translation", ctypes.byref(p), ctypes.byref(n)) and n.value >= 4:
                    raw = ctypes.string_at(p.value, n.value)
                    langs = [struct.unpack_from("<HH", raw, i) for i in range(0, n.value - 3, 4)]
                langs += [(0x0409, 0x04B0), (0x0409, 0x04E4), (0x0410, 0x04B0)]
                for key, out in (("FileDescription", "description"), ("CompanyName", "company"),
                                 ("ProductName", "product"), ("FileVersion", "version")):
                    for lang, cp in langs:
                        q = rf"\StringFileInfo\{lang:04x}{cp:04x}\{key}"
                        if _ver.VerQueryValueW(buf, q, ctypes.byref(p), ctypes.byref(n)) and n.value > 0:
                            val = ctypes.wstring_at(p.value, n.value).split("\x00")[0].strip()
                            if val:
                                info[out] = val
                                break
    except Exception:
        pass
    _file_info_cache[path] = info
    return info


# ---------------------------------------------------------------- services

_services = {}  # pid -> [ {name, display, description} ]
_services_lock = threading.Lock()


def refresh_services_forever():
    while True:
        result = {}
        try:
            for s in psutil.win_service_iter():
                try:
                    pid = s.pid()
                    if not pid:
                        continue
                    try:
                        desc = s.description()
                    except Exception:
                        desc = ""
                    try:
                        start = s.start_type()
                    except Exception:
                        start = ""
                    result.setdefault(pid, []).append(
                        {"name": s.name(), "display": s.display_name(), "description": desc, "start": start})
                except Exception:
                    continue
        except Exception:
            pass
        with _services_lock:
            _services.clear()
            _services.update(result)
        time.sleep(30)


# ---------------------------------------------------------------- process collection

class _ProcessEntry(ctypes.Structure):  # SYSTEM_PROCESS_INFORMATION
    _fields_ = [("next", wintypes.ULONG), ("threads", wintypes.ULONG), ("_1", ctypes.c_longlong), ("_2", wintypes.ULONG * 2),
                ("_3", ctypes.c_ulonglong), ("created", ctypes.c_longlong), ("user", ctypes.c_longlong), ("kernel", ctypes.c_longlong),
                ("name_bytes", wintypes.USHORT), ("_4", wintypes.USHORT), ("name", ctypes.c_void_p), ("_5", wintypes.LONG),
                ("pid", ctypes.c_size_t), ("ppid", ctypes.c_size_t), ("handles", wintypes.ULONG), ("session", wintypes.ULONG),
                ("_7", ctypes.c_size_t * 3), ("_8", wintypes.ULONG), ("_9", ctypes.c_size_t), ("mem", ctypes.c_size_t),
                ("_10", ctypes.c_size_t * 6), ("private", ctypes.c_size_t), ("_11", ctypes.c_longlong * 3),
                ("read", ctypes.c_longlong), ("write", ctypes.c_longlong), ("_12", ctypes.c_longlong)]


_ntdll = ctypes.WinDLL("ntdll")
_ntdll.NtQuerySystemInformation.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
_ntdll.NtQuerySystemInformation.restype = ctypes.c_ulong
SystemProcess = namedtuple("SystemProcess", "pid ppid image created cpu threads handles mem private read write session")


def system_processes():
    """All processes with one request to Windows. psutil repeats this same request for every process it cannot open and
    for every thread count: with 800 processes a collection took more than 10 seconds of CPU."""
    size, needed = 1 << 20, wintypes.ULONG()
    while True:
        buf = ctypes.create_string_buffer(size)
        status = _ntdll.NtQuerySystemInformation(5, buf, size, ctypes.byref(needed))
        if status != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
            break
        size = max(size, needed.value) + (1 << 18)
    if status:
        raise OSError(f"list of processes not available (status {status:#x})")
    out, offset = [], 0
    while True:
        e = _ProcessEntry.from_buffer(buf, offset)
        image = ctypes.wstring_at(e.name, e.name_bytes // 2) if e.name else "System Idle Process"
        created = (e.created - 116444736000000000) / 1e7 if e.created else 0
        out.append(SystemProcess(e.pid, e.ppid, image, created, (e.user + e.kernel) / 1e7, e.threads, e.handles, e.mem, e.private,
                                 e.read, e.write, e.session))
        if not e.next:
            return out
        offset += e.next


def read_identity(pid, image):
    """What does not change during the life of a process."""
    p = psutil.Process(pid)
    def safe(fn, default):
        try:
            return fn() or default
        except Exception:
            return default
    return {"name": safe(p.name, image), "exe": safe(p.exe, ""), "user": safe(p.username, "").split("\\")[-1],
            "cmdline": " ".join(safe(p.cmdline, []))}


_procs = {}  # pid -> {created, identity, last reading}: a different creation time means that Windows reused the PID
_gpu = _ctx = None  # created by start_collectors: importing the module must start nothing
_icon_cache = {}
_exe_paths = set()
_snapshot = {"processes": [], "system": {}, "time": 0, "error": ""}
_snap_lock = threading.Lock()


_SYSTEM_FOLDERS = tuple(p.lower().replace("\\", "/") + "/" for p in (SYSTEM32, os.path.join(WINDIR, "SysWOW64")))


def classify(name, exe):
    key = name.lower()
    known = KNOWN.get(key)
    path = (exe or "").lower().replace("\\", "/")
    category = known[0] if known else None
    if not category:
        for frag, cat in CATEGORY_BY_PATH:
            if frag in path:
                category = cat
                break
    if not category:
        category = "System" if not exe else "Other"
    warning = None
    if key in MUST_BE_SYSTEM32 and path and not path.startswith(_SYSTEM_FOLDERS):
        warning = ("This name belongs to a system process, but the executable is NOT in "
                   "C:\\Windows\\System32: this is typical malware behavior. Run an antivirus scan.")
    return known, category, warning


def location_hint(exe):
    path = (exe or "").lower().replace("\\", "/")
    if not path:
        return "Path not accessible (protected or system process; run as administrator to see it)."
    if path.startswith(_SYSTEM_FOLDERS):
        return "Windows component (system folder)."
    if "/windowsapps/" in path:
        return "App installed from the Microsoft Store."
    if "/program files" in path:
        return "Program installed for all users."
    if "/appdata/local/temp/" in path:
        return "Running from the temporary folder: typical of installers, but keep an eye on it if it stays running."
    if "/appdata/" in path:
        return "Program installed for your user only (AppData folder)."
    if path.startswith(WINDIR.lower().replace("\\", "/") + "/"):
        return "Windows component."
    return "Custom location."


START_TYPES = {"automatic": "automatic (starts with Windows)", "manual": "manual (starts when needed)",
               "disabled": "disabled"}


def build_context(row, parent_name):
    """Gathers concrete facts about the process and, if there is no hand-written description, composes one."""
    facts = []  # (level, text) with level in ok / info / warn / bad
    exe = row.get("exe") or ""
    exe_l = exe.lower()

    if row["role"]:
        facts.append(("info", row["role"]))
    if row["windows"]:
        titles = ", ".join(f"“{t}”" for t in row["windows"][:3])
        facts.append(("info", f"Open window: {titles}" + (" and others" if len(row["windows"]) > 3 else "")))
    elif row["category"] != "System":
        facts.append(("info", "Runs in the background: it has no visible windows."))
    if parent_name:
        facts.append(("info", f"Started by {parent_name} (PID {row['ppid']})."))

    auto = _ctx.autostart.get(exe_l)
    if auto:
        facts.append(("info", f"Starts automatically with Windows — {auto}."))
    for s in row["services"]:
        if s.get("start"):
            facts.append(("info", f"Service “{s['display']}”, startup type: {START_TYPES.get(s['start'], s['start'])}."))
            break

    sig = _ctx.signatures.get(exe) if exe else None
    if exe and sig is None:
        _ctx.request_signature(exe)
    if sig:
        st = sig["status"]
        if st == "Valid":
            facts.append(("ok", f"Digitally signed by {sig['signer'] or 'a verified publisher'}: its origin is verified."))
        elif st == "NotSigned":
            risky = "/appdata/" in exe_l.replace("\\", "/") or "/temp/" in exe_l.replace("\\", "/")
            facts.append(("warn" if risky else "info",
                          "Not digitally signed: there is no way to verify who made it."
                          + (" It is in your user folder: make sure you installed it yourself." if risky else "")))
        elif st in ("HashMismatch", "NotTrusted"):
            facts.append(("bad", "Digital signature NOT valid: the file may have been tampered with. Check it with your antivirus."))

    if row["gpu"] >= 1 and row["gpu_engine"]:
        facts.append(("info", f"Using the GPU for: {ENGINE_NAMES.get(row['gpu_engine'], row['gpu_engine'])}."))

    summary = ""
    if not row["explain"]:
        parts = []
        desc, prod, comp = row["file_desc"], row["product"], row["company"]
        if desc or prod:
            parts.append(f"“{desc or prod}”" + (f", part of {prod}" if prod and desc and prod.lower() != desc.lower() else "")
                         + (f", made by {comp}" if comp and comp.lower() not in ("unknown", desc.lower()) else "") + ".")
        hint = context.name_hint(row["name"])
        if hint and not row["role"]:
            parts.append(hint)
        if row["services"]:
            s = row["services"][0]
            parts.append(f"Hosts the Windows service “{s['display']}”"
                         + (f": {s['description']}" if s.get("description") else "."))
        if not parts and not exe:
            parts.append("Windows does not allow reading the details of this process without administrator rights.")
        if not parts:
            parts.append("The file has no description. Look at its path and at the process that started it to work out which program it belongs to.")
        summary = "\n".join(parts)
    return facts, summary


def _row(s, now, g, windows):
    pid = s.pid
    p = _procs.get(pid)
    if p is None or p["created"] != s.created:
        p = _procs[pid] = {"created": s.created, "identity": read_identity(pid, s.image), "last": None}
    identity, last = p["identity"], p["last"]
    p["last"] = (now, s.cpu, s.read, s.write)
    row = {"pid": pid, "name": identity["name"], "exe": identity["exe"], "cpu": 0.0, "mem": s.mem, "private": s.private,
           "threads": s.threads, "handles": s.handles, "ppid": s.ppid, "user": identity["user"],
           "started": s.created, "io_read": 0, "io_write": 0}
    if last and now > last[0]:
        dt = now - last[0]
        row["cpu"] = round(max(0.0, s.cpu - last[1]) / dt / NCPU * 100, 1)
        row["io_read"], row["io_write"] = max(0, (s.read - last[2]) / dt), max(0, (s.write - last[3]) / dt)
    known, category, warning = classify(row["name"], row["exe"])
    fi = file_info(row["exe"])
    row["category"] = category
    row["file_desc"] = fi.get("description", "")
    row["company"] = fi.get("company", "")
    row["product"] = fi.get("product", "")
    row["version"] = fi.get("version", "")
    row["explain"] = known[1] if known else ""
    row["closable"] = known[2] if known else ("yes" if category in ("App", "Development", "Other") else "caution")
    row["warning"] = warning
    row["location"] = location_hint(row["exe"])
    with _services_lock:
        row["services"] = _services.get(pid, [])
    if pid == 0:  # "System Idle Process" measures idle CPU, not usage
        row["cpu"] = 0.0
    row["gpu"] = g.get("gpu", 0.0)
    row["gpu_engine"] = g.get("engine", "")
    row["gpu_dedicated"] = g.get("dedicated", 0)
    row["gpu_shared"] = g.get("shared", 0)
    row["windows"] = windows
    row["role"] = context.process_role(identity["cmdline"])
    return row


def collect():
    global _exe_paths
    out = []
    gpu_by_pid, gpu_total = _gpu.sample()
    try:
        windows = context.window_titles()
    except Exception:
        windows = {}
    table, now = system_processes(), time.monotonic()
    for s in table:
        try:
            out.append(_row(s, now, gpu_by_pid.get(s.pid, {}), windows.get(s.pid, [])))
        except psutil.NoSuchProcess:
            continue
        except Exception as e:  # one unreadable process must not hide all the others
            print("Process not read:", s.pid, repr(e), file=sys.stderr)

    names = {r["pid"]: r["name"] for r in out}
    for row in out:
        parent = names.get(row["ppid"]) if row["ppid"] and row["ppid"] != row["pid"] else None
        row["parent_name"] = parent or ""
        row["facts"], row["summary"] = build_context(row, parent)

    _exe_paths = paths = {r["exe"] for r in out if r["exe"]}
    for cache, current in ((_procs, {s.pid for s in table}), (_icon_cache, paths), (_file_info_cache, paths)):
        for key in [k for k in list(cache) if k not in current]:
            cache.pop(key, None)

    vm = psutil.virtual_memory()
    du = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    system = {
        "cpu": psutil.cpu_percent(None),
        "cpu_count": NCPU,
        "mem_total": vm.total,
        "mem_used": vm.total - vm.available,
        "mem_percent": vm.percent,
        "disk_total": du.total,
        "disk_used": du.used,
        "boot": psutil.boot_time(),
        "count": len(out),
        "version": __version__,
        "gpu": gpu_total["gpu"],
        "gpu_engines": gpu_total["engines"],
        "gpu_mem": sum(r["gpu_dedicated"] for r in out),
        "gpu_names": [g["name"] for g in _ctx.gpus if "virtual" not in g["name"].lower()],
        "gpu_available": _gpu.ok,
        "net": network.live_rates(),
        "health": health.sentinel.summary(),
        "admin": bool(ctypes.windll.shell32.IsUserAnAdmin()),
    }
    return {"processes": out, "system": system, "time": time.time(), "error": ""}


def start_collectors():
    global _gpu, _ctx
    _gpu, _ctx = GpuMonitor(), context.Context()


def collect_once():
    try:
        snap = collect()
    except Exception as e:  # the last good data stays, with the reason why it no longer changes
        print("Collection error:", repr(e), file=sys.stderr)
        snap = {"error": f"{type(e).__name__}: {e}"}
    with _snap_lock:
        _snapshot.update(snap)


def collect_forever():
    psutil.cpu_percent(None)
    while True:
        if (bench.bench.status or {}).get("state") == "running":
            time.sleep(1)  # during the benchmark the monitor must not weigh on the measurement
            continue
        collect_once()
        time.sleep(2)


def details(pid):
    """Expensive information, computed only when you open the details of a process."""
    d = {"pid": pid}
    try:
        p = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return {"error": "The process has ended."}
    def safe(fn, default=None):
        try:
            return fn()
        except Exception:
            return default
    d["cmdline"] = " ".join(safe(p.cmdline, []) or [])
    d["cwd"] = safe(p.cwd, "")
    d["priority"] = {32: "Normal", 64: "Low", 16384: "Below normal",
                     32768: "Above normal", 128: "High", 256: "Realtime"}.get(safe(p.nice, 0), str(safe(p.nice, "")))
    parent = safe(p.parent)
    d["parent"] = {"pid": parent.pid, "name": safe(parent.name, "?")} if parent else None
    d["children"] = [{"pid": c.pid, "name": safe(c.name, "?")} for c in safe(p.children, []) or [] if c.pid != pid][:50]
    conns = [] if pid == 0 else (safe(lambda: p.net_connections(kind="inet"), []) or [])
    d["connections"] = [{
        "local": f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else "",
        "remote": f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else "",
        "status": c.status,
    } for c in conns][:100]
    d["connection_count"] = len(conns)
    ct = safe(p.cpu_times)
    d["cpu_time"] = round(ct.user + ct.system, 1) if ct else 0
    return d


def kill(pid, name, started):
    """Ends the process only if it is still the one shown on the page: Windows reuses the PIDs of ended processes."""
    if pid in (0, 4, os.getpid()):
        return {"ok": False, "message": "This process cannot be ended."}
    try:
        p = psutil.Process(pid)
        if p.name() != name or not abs(p.create_time() - started) <= 0.01:  # written so that NaN is refused
            return {"ok": False, "message": "This PID now belongs to another process: nothing was ended."}
        known = classify(name, "")[0]
        if known and known[2] == "no":
            return {"ok": False, "message": f"{name} is critical for Windows: the monitor does not end it."}
        p.terminate()
        p.wait(3)
        return {"ok": True, "message": f"{name} (PID {pid}) ended."}
    except psutil.TimeoutExpired:
        return {"ok": True, "message": "Request sent, the process is shutting down."}
    except psutil.AccessDenied:
        return {"ok": False, "message": "Access denied: the monitor needs to run as administrator."}
    except psutil.NoSuchProcess:
        return {"ok": False, "message": "The process no longer exists."}
    except Exception as e:
        return {"ok": False, "message": str(e)}


# ---------------------------------------------------------------- HTTP server

_net_lock = threading.Lock()  # only one network test at a time


# Session key, new at every start: the page receives it and sends it back with every request, so other sites and programs
# that do not read the page cannot use the API. READ_KEY is a weaker key for what the browser loads by address (icons and
# report files): it ends up in the history and opens nothing else.
TOKEN = secrets.token_urlsafe(32)
READ_KEY = hmac.new(TOKEN.encode(), b"read", hashlib.sha256).hexdigest()
MAX_BODY = 1_000_000
_open_keys = {}  # single-use key -> expiry
_open_keys_lock = threading.Lock()


with open(os.path.join(HERE, "index.html"), encoding="utf-8") as _f:
    PAGE = _f.read()  # read once: a page modified while the monitor runs must not receive the key

# Programs that forward connections coming from containers and virtual machines
_FORWARDERS = {"com.docker.backend.exe", "vpnkit.exe", "wslrelay.exe", "wslhost.exe", "svchost.exe", "system"}


def _same_user(client):
    """True if the connection comes from a program of this user: other users of the PC can reach 127.0.0.1 too."""
    try:
        for c in psutil.net_connections("tcp"):
            if c.pid and c.laddr and c.raddr and tuple(c.laddr) == client[:2] and tuple(c.raddr) == (HOST, PORT):
                p = psutil.Process(c.pid)
                return p.username() == psutil.Process().username() and p.name().lower() not in _FORWARDERS
    except (psutil.Error, OSError):
        pass
    return False


def dashboard_url():
    """Single-use address that opens the dashboard with the session key. The plain address also works, but only for programs
    of the same user and only if the server is not elevated: otherwise any program could ask for the key."""
    key = secrets.token_urlsafe(32)
    with _open_keys_lock:
        for old in [k for k, expiry in _open_keys.items() if expiry <= time.monotonic()]:
            del _open_keys[old]
        _open_keys[key] = time.monotonic() + 60
    return f"http://{HOST}:{PORT}/open/{key}"


def open_dashboard():
    open_as_user(dashboard_url())


def _use_open_key(key):
    with _open_keys_lock:
        return _open_keys.pop(key, float("-inf")) > time.monotonic()


class _Declined(Exception):
    pass


# Characters that could hide or reorder the text of the dialog: NUL ends it, line breaks push the rest off the screen
_HIDING = re.compile(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]")
_SHOWN_LINES, _SHOWN_CHARS = 15, 160


def _approve(title, lines=()):
    """With an elevated monitor no UAC prompt appears: each change is confirmed in a dialog that shows what will really happen.
    The session key alone, which a program could read from the browser, is therefore not enough to use administrator rights."""
    if not is_admin():
        return
    text = [_HIDING.sub("?", str(line)) for line in [language.tr(title), *lines[:_SHOWN_LINES]]]
    text = [t if len(t) <= _SHOWN_CHARS else f"{t[:_SHOWN_CHARS // 2]}…{t[-_SHOWN_CHARS // 2:]}" for t in text]
    if len(lines) > _SHOWN_LINES:
        text.append(language.tr(f"…and {len(lines) - _SHOWN_LINES} more, not shown here"))
    if not confirm("\n\n".join([language.tr("The dashboard asks to use administrator rights for:"), "\n".join(text), language.tr("Continue?")])):
        raise _Declined


def _still(approved, current):
    """The files behind these requests can be edited while the dialog is open: only what was shown may run."""
    if approved != current:
        raise _BadRequest(409, "Nothing was changed: the request changed while it was being confirmed. Try again.")


def _game_mode_plan(s):
    return s["apps"] + ["Docker Desktop"] * s["docker"] + [language.tr("WSL (all distributions are shut down)")] * s["wsl"], s["force"]


class _BadRequest(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


_changes = 0  # requests that can change something, being carried out now
_changes_lock = threading.Lock()
_closing = False


@contextmanager
def _change():
    global _changes
    with _changes_lock:
        if _closing:
            raise _BadRequest(503, "Nothing was changed: the monitor is closing.")
        _changes += 1
    try:
        yield
    finally:
        with _changes_lock:
            _changes -= 1


def changes_running():
    return _changes > 0


def close_to_changes():
    """From now on nothing new starts. A change interrupted halfway would stay applied without its entry in the Journal,
    so whoever closes the monitor waits for changes_running() to become false."""
    global _closing
    with _changes_lock:
        _closing = True


def _port_owner():
    """(is it a monitor of this Windows session?, program name) for the program that listens on our port."""
    try:
        for c in psutil.net_connections("tcp"):
            if c.pid and c.status == psutil.CONN_LISTEN and tuple(c.laddr) == (HOST, PORT):
                procs = {p.pid: p for p in system_processes()}  # the user name of an elevated monitor cannot be read, its session can
                owner, me = procs[c.pid], procs[os.getpid()]
                return (owner.image.lower().startswith("python") or owner.image.lower() == "tweakatoo.exe") and owner.session == me.session, owner.image
    except (psutil.Error, OSError, KeyError):
        pass
    return False, "another program"


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows it would let a second program listen on the same port

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # seconds without data before an idle connection is closed

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def _send(self, code, body, ctype="application/json; charset=utf-8", csp="default-src 'none'; frame-ancestors 'none'"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, answer):
        self._send(code, json.dumps(language.translate(answer)))

    def _page(self, with_key):
        nonce = secrets.token_urlsafe(16)
        page = PAGE.replace("<script>", f'<script nonce="{nonce}">', 1)
        page = page.replace('<html lang="en">', f'<html lang="{language.current()}">', 1).replace("const TEXTS=null;", f"const TEXTS={language.page_texts()};", 1)
        if with_key:
            page = page.replace('<meta name="session-key" content="">', f'<meta name="session-key" content="{TOKEN} {READ_KEY}">', 1)
        self._send(200, page, "text/html; charset=utf-8",
                   f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self' data:; font-src data:; connect-src 'self'; "
                   "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

    def _allowed(self, url):
        """Host (against DNS rebinding), Origin (other sites) and session key."""
        hosts = (f"{HOST}:{PORT}", f"localhost:{PORT}")
        if self.headers.get("Host", "").lower() not in hosts:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() not in [f"http://{h}" for h in hosts]:
            return False
        if self.command == "GET" and not url.path.startswith("/api/"):
            return True  # the page itself; the key is added only when it is due
        if self.command == "GET" and url.path in ("/api/icon", "/api/health/file"):
            given, expected = parse_qs(url.query).get("k", [""])[0], READ_KEY
        else:
            given, expected = self.headers.get("X-Session-Key", ""), TOKEN
        return hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode())

    def _handle(self, method):
        try:
            try:
                url = urlparse(self.path)
            except ValueError:
                raise _BadRequest(400, "Invalid request.")
            if not self._allowed(url):
                self._discard_body()
                return self._json(403, {"ok": False, "message": "Request not allowed."})
            method(url)
        except _Declined:
            msg = "Nothing was changed: not confirmed in the Windows dialog."
            self._json(200, {"ok": False, "message": msg, "msg": msg})
        except _BadRequest as e:
            self._json(e.code, {"ok": False, "message": str(e), "msg": str(e)})
        except (ConnectionError, TimeoutError):
            pass  # the browser closed the page
        except Exception as e:
            print("Request error:", self.path.split("?")[0], repr(e), file=sys.stderr)
            try:
                self._json(500, {"ok": False, "message": "Internal error.", "msg": "Internal error."})
            except OSError:
                pass

    def do_GET(self):
        self._handle(self._get)

    def do_POST(self):
        self._handle(self._post)

    def _number(self, url, name, default):
        try:
            return int(parse_qs(url.query).get(name, [default])[0])
        except ValueError:
            raise _BadRequest(400, "Invalid parameters.")

    def _get(self, url):
        if url.path in ("/", "/index.html"):
            self._page(with_key=not is_admin() and _same_user(self.client_address))
        elif url.path.startswith("/open/"):
            self._page(with_key=_use_open_key(url.path[len("/open/"):]))
        elif url.path == "/api/processes":
            with _snap_lock:
                snapshot = dict(_snapshot)
            self._json(200, snapshot)
        elif url.path == "/api/icon":
            path = parse_qs(url.query).get("path", [""])[0]
            if path not in _exe_paths:  # only executables of running processes
                return self._send(404, b"", "image/png")
            png = _icon_cache.get(path, False)
            if png is False:
                try:
                    png = icons.extract_png(path)
                except Exception:
                    png = None
                _icon_cache[path] = png
            if png:
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png)))
                self.send_header("Cache-Control", "max-age=3600")
                self.end_headers()
                self.wfile.write(png)
            else:
                self._send(404, b"", "image/png")
        elif url.path == "/api/details":
            self._json(200, details(self._number(url, "pid", 0)))
        elif url.path == "/api/network":
            pings = max(5, min(60, self._number(url, "pings", 20)))
            with _net_lock:
                self._json(200, network.run_test(pings))
        elif url.path == "/api/health":
            self._json(200, {"sentinel": health.sentinel.full(), "job": health.analyzer.status(),
                             "reports": health.analyzer.list_reports(), "admin": health.is_admin()})
        elif url.path == "/api/health/report":
            rep = health.analyzer.report(parse_qs(url.query).get("id", [""])[0])
            self._send(200 if rep else 404, json.dumps(rep or {}))
        elif url.path == "/api/health/file":
            q = parse_qs(url.query)
            data, ctype = health.analyzer.file(q.get("id", [""])[0], q.get("name", [""])[0])
            if data is None:
                return self._send(404, b"", "text/plain")
            # The report has its own scripts and text from the event log: isolated, it cannot act on the dashboard
            self._send(200, data, ctype, "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox; default-src 'none'; "
                                         "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")
        elif url.path == "/api/health/history":
            days = max(7, min(180, self._number(url, "days", 90)))
            try:
                h = health.sentinel.history(days)
            except Exception as e:
                return self._json(200, {"error": str(e) or type(e).__name__})
            try:
                entries = journal.entries()
            except journal.JournalError:
                entries = []
            h["markers"] = [{"ts": e["ts"], "title": e["title"], "kind": e["kind"]} for e in entries
                            if e["kind"] in ("action", "note", "settings") and e.get("ok", True) and e["ts"] >= time.time() - days * 86400]
            self._json(200, h)
        elif url.path == "/api/audit":
            st = audit.auditor.state()
            if not st["updated"] and not st["running"]:
                audit.auditor.refresh_async()
                st["running"] = True
            self._json(200, st)
        elif url.path == "/api/cleanup":
            st = cleanup.cleaner.state()
            if not st["updated"] and not st["scanning"]:
                cleanup.cleaner.scan_async()
                st["scanning"] = True
            self._json(200, st)
        elif url.path == "/api/bigfiles":
            self._json(200, bigfiles.scanner.state())
        elif url.path == "/api/journal":
            try:
                self._json(200, {"entries": journal.entries(), "problems": journal.problems()})
            except journal.JournalError as e:
                self._json(200, {"entries": [], "error": str(e)})
        elif url.path == "/api/gamemode":
            with _snap_lock:
                procs = list(_snapshot.get("processes", []))
            self._json(200, {"settings": gamemode.settings(), "state": gamemode.state(), "candidates": gamemode.candidates(procs)})
        elif url.path == "/api/bench":
            self._send(200, json.dumps({"status": language.translate(bench.bench.status), "results": bench.bench.results(),  # labels written by the user
                                        "metrics": language.translate([{"key": k, "label": l, "unit": u, "higher": h} for k, l, u, h in bench.METRICS])}))
        elif url.path == "/api/settings":
            self._json(200, {"autostart": tray.autostart_enabled(), "tray": _tray_running, "command": tray.autostart_command(),
                             "admin": health.is_admin()})
        else:
            self._send(404, "{}")

    def _discard_body(self):
        """Closing a connection with unread data makes Windows drop the answer too."""
        length = self.headers.get("Content-Length") or "0"
        if length.isascii() and length.isdigit() and len(length) < 9 and int(length) <= MAX_BODY:
            self.rfile.read(int(length))

    def _body(self):
        length = self.headers.get("Content-Length") or "0"
        if not (length.isascii() and length.isdigit()):
            raise _BadRequest(400, "Invalid request.")
        if len(length) > 9 or int(length) > MAX_BODY:
            raise _BadRequest(413, "Request too large.")
        if int(length) == 0:
            return {}
        try:
            body = json.loads(self.rfile.read(int(length)).decode("utf-8"))
        except (ValueError, RecursionError):
            raise _BadRequest(400, "Invalid request.")
        if not isinstance(body, dict):
            raise _BadRequest(400, "Invalid request.")
        return body

    def _list(self, body, key):
        value = body.get(key, [])
        if not isinstance(value, list):
            raise _BadRequest(400, "Invalid parameters.")
        return value

    def _post(self, url):
        with _change():
            self._run_post(url)

    def _run_post(self, url):
        q = parse_qs(url.query)
        if url.path == "/api/audit/refresh":
            audit.auditor.refresh_async()
            return self._json(200, {"ok": True})
        if url.path == "/api/actions/run":
            # The page only says which proposals to apply: settings and values are the ones decided by the server
            uids = [str(u) for u in self._list(self._body(), "uids")]
            items = audit.auditor.resolve(uids)
            if not items or None in items:
                return self._json(200, {"results": [{"id": "", "ok": False, "msg": "Nothing was changed: the check-up has changed in the meantime. Refresh it and try again."}]})
            _approve(f"Apply {len(items)} change(s):", [language.tr(actions.describe(i["id"], i["params"])) for i in items])
            res = actions.run(items)
            audit.auditor.refresh_async()
            return self._json(200, {"results": res})
        if url.path == "/api/journal/undo":
            eid = q.get("id", [""])[0]
            spec = actions.undo_spec(eid)
            _approve("Undo:", [actions.describe_undo(spec)])
            _still(spec, actions.undo_spec(eid))
            res = actions.undo(eid, spec)
            audit.auditor.refresh_async()
            return self._json(200, res)
        if url.path == "/api/journal/note":
            text = str(self._body().get("text", "")).strip()[:500]
            if not text:
                return self._json(400, {"ok": False, "msg": "Empty note."})
            entry = journal.add("note", text)
            return self._json(200, {"ok": bool(entry), "entry": entry, "msg": "" if entry else "Note not saved: the Journal cannot be read or written."})
        if url.path == "/api/journal/delete":
            try:
                return self._json(200, {"ok": journal.delete(q.get("id", [""])[0])})
            except journal.JournalError as e:
                return self._json(200, {"ok": False, "msg": str(e)})
        if url.path == "/api/open":
            return self._json(200, {"ok": actions.open_target(str(self._body().get("uri", "")))})
        if url.path == "/api/cleanup/scan":
            cleanup.cleaner.scan_async()
            return self._json(200, {"ok": True})
        if url.path == "/api/cleanup/run":
            ids = [str(i) for i in self._list(self._body(), "ids")]
            _approve("Cleanup:", [language.tr(t["title"]) for t in cleanup.TARGETS if t["id"] in ids])
            return self._json(200, cleanup.cleaner.clean(ids))
        if url.path == "/api/cleanup/open":
            return self._json(200, {"ok": cleanup.cleaner.open_folder(q.get("id", [""])[0])})
        if url.path == "/api/bigfiles/scan":
            try:
                threshold = int(self._body().get("min", bigfiles.DEFAULT_MIN))
            except (TypeError, ValueError, OverflowError):
                threshold = bigfiles.DEFAULT_MIN
            return self._json(200, bigfiles.scanner.scan_async(threshold))
        if url.path == "/api/bigfiles/cancel":
            return self._json(200, {"ok": bigfiles.scanner.cancel()})
        if url.path == "/api/bigfiles/reveal":
            return self._json(200, {"ok": bigfiles.scanner.reveal(str(self._body().get("path", "")))})
        if url.path == "/api/bigfiles/delete":
            b = self._body()
            paths = [str(p) for p in self._list(b, "paths") if isinstance(p, str)]
            permanent = b.get("permanent") is True
            _approve(f"Delete {len(paths)} items" + (" permanently:" if permanent else ":"), paths)
            return self._json(200, bigfiles.scanner.delete(paths, permanent=permanent))
        if url.path == "/api/gamemode/settings":
            return self._json(200, {"ok": True, "settings": gamemode.save_settings(self._body())})
        if url.path == "/api/gamemode/on":
            chosen = gamemode.settings()
            plan = _game_mode_plan(chosen)
            _approve("Game mode, closes" + (" (force: unsaved data is lost):" if plan[1] else ":"), plan[0])
            _still(chosen, gamemode.settings())
            return self._json(200, gamemode.activate(chosen))
        if url.path == "/api/gamemode/off":
            return self._json(200, gamemode.deactivate())
        if url.path == "/api/bench/run":
            return self._json(200, bench.bench.start(str(self._body().get("label", ""))[:80]))
        if url.path == "/api/bench/delete":
            try:
                bench.bench.delete(q.get("id", [""])[0])
            except journal.JournalError as e:
                return self._json(200, {"ok": False, "msg": str(e)})
            return self._json(200, {"ok": True})
        if url.path == "/api/settings/autostart":
            try:
                return self._json(200, {"ok": True, "autostart": tray.set_autostart(self._body().get("enable") is True)})
            except journal.JournalError as e:
                return self._json(200, {"ok": False, "autostart": tray.autostart_enabled(), "msg": f"Nothing was changed. {e}"})
        if url.path == "/api/settings/language":
            code = self._body().get("language")
            if code not in language.available():  # a list: the value can be of any type
                raise _BadRequest(400, "Invalid parameters.")
            try:
                language.choose(code)
            except OSError as e:
                return self._json(200, {"ok": False, "msg": f"Language not saved: {e}"})
            if _icon:
                _icon.refresh()
            # The page has to be loaded again, and with an elevated monitor its plain address would not receive the key
            return self._json(200, {"ok": True, "url": urlparse(dashboard_url()).path})
        if url.path == "/api/kill":
            b = self._body()
            if type(b.get("pid")) is not int or not isinstance(b.get("name"), str) or type(b.get("started")) not in (int, float):
                raise _BadRequest(400, "Invalid parameters.")
            _approve(f"End process {b['name'][:200]} (PID {b['pid']})")
            self._json(200, kill(b["pid"], b["name"], b["started"]))
        elif url.path == "/api/health/run":
            q = parse_qs(url.query)
            mode = q.get("mode", ["quick"])[0]
            lang = q.get("lang", ["en"])[0]
            windbg = q.get("windbg", ["skip"])[0]
            try:
                days = max(1, min(365, int(q.get("days", ["90"])[0])))
            except ValueError:
                days = 90
            if mode not in ("quick", "full") or lang not in ("it", "en") or windbg not in ("install", "skip"):
                return self._json(400, {"ok": False, "message": "Invalid parameters."})
            _approve(f"Crash Analyzer, {mode} analysis" + (" with WinDbg installation" if windbg == "install" else ""))
            self._json(200, health.analyzer.start(mode, lang, days, windbg))
        elif url.path == "/api/health/cancel":
            self._json(200, health.analyzer.cancel())
        elif url.path == "/api/health/open":
            ok = health.analyzer.open_folder(parse_qs(url.query).get("id", [""])[0])
            self._json(200, {"ok": ok})
        else:
            self._send(404, "{}")


_tray_running = False
_icon = None


def main():
    global _tray_running, _icon
    if paths.PACKAGED:
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # set by PyInstaller and inherited: other programs would load our DLLs
    try:
        server = Server((HOST, PORT), Handler)
    except OSError:
        # Already running: just open the browser. If that monitor is elevated, the page explains how to open it
        ours, name = _port_owner()
        if not ours:
            text = f"Tweakatoo cannot start: port {PORT} is already used by {name}. Close it and start Tweakatoo again."
            print(text, file=sys.stderr)
            if "--no-browser" not in sys.argv or sys.stderr is None:  # pythonw, at logon: nobody would see the text
                notice(language.tr(text))
        elif "--no-browser" not in sys.argv:
            open_as_user(f"http://{HOST}:{PORT}")
        return
    start_collectors()
    threading.Thread(target=refresh_services_forever, daemon=True).start()
    threading.Thread(target=collect_forever, daemon=True).start()
    health.start_background()
    # Prepared ahead of time so the tab opens immediately. The cache sizes are not: they take many seconds of CPU, so only when Cleanup is opened
    threading.Timer(15, audit.auditor.refresh_async).start()
    print(f"Tweakatoo running at http://{HOST}:{PORT}  (Ctrl+C to quit)")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, open_dashboard).start()
    icon = tray.Tray(open_dashboard, health.sentinel, lambda: os._exit(0), changes_running, close_to_changes) if "--tray" in sys.argv or paths.PACKAGED else None
    if icon and icon.available():
        # The icon must run on the main thread; the server moves to a secondary thread
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()
        _tray_running, _icon = True, icon
        try:
            icon.run()
        except Exception as e:  # the dashboard must not disappear because the icon could not be shown
            print("Icon not available:", repr(e), file=sys.stderr)
            _tray_running = False
            serving.join()
        return
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        close_to_changes()
        if changes_running():
            print("Waiting for the change in progress to finish (Ctrl+C again to quit now)")
        while changes_running():
            time.sleep(0.2)


if __name__ == "__main__":
    main()
