"""Game mode: with one click it closes the chosen apps, stops Docker and WSL and frees RAM and CPU; when you are done it reopens everything.

Apps are closed with a normal request (like the X button); only when the "force" option is on are the ones
that do not respond within a few seconds terminated. The state lives in data\\gamemode.json, so
reopening works even after the monitor restarts.
"""
import json
import os
import re
import subprocess
import threading
import time

import psutil

import journal
from winsafe import CREATE_NO_WINDOW, start_app, system_exe

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STATE = os.path.join(DATA, "gamemode.json")
SETTINGS = os.path.join(DATA, "settings.json")

# Programs that must never be suggested or closed
PROTECTED = {"explorer.exe", "dwm.exe", "csrss.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe", "system",
             "python.exe", "pythonw.exe", "nvcontainer.exe", "nvdisplay.container.exe", "audiodg.exe", "msmpeng.exe",
             "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "textinputhost.exe", "ctfmon.exe",
             "sihost.exe", "taskhostw.exe", "runtimebroker.exe", "applicationframehost.exe", "fontdrvhost.exe", "conhost.exe",
             "openrgb.exe", "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "riotclientservices.exe", "vgc.exe",
             "battle.net.exe", "galaxyclient.exe", "eadesktop.exe", "ubisoftconnect.exe", "discord.exe"}
_APP = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,200}\.exe", re.I)
_settings_lock = threading.Lock()
DEFAULTS = {"apps": [], "wsl": True, "docker": True, "force": False}


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, data):
    journal.write_json(path, data)


def _valid(s):
    """Program names only (taskkill accepts wildcards) and never the protected ones, also if the file was edited by hand."""
    apps = s.get("apps") if isinstance(s.get("apps"), list) else []
    return {"apps": sorted({a for a in apps if isinstance(a, str) and _APP.fullmatch(a) and a.lower() not in PROTECTED})[:100],
            **{k: s[k] if isinstance(s.get(k), bool) else DEFAULTS[k] for k in ("wsl", "docker", "force")}}


def settings():
    s = _read(SETTINGS, {})
    s = s.get("gamemode") if isinstance(s, dict) else None
    return _valid({**DEFAULTS, **(s if isinstance(s, dict) else {})})


def save_settings(new):
    with _settings_lock:
        all_s = _read(SETTINGS, {})
        if not isinstance(all_s, dict):
            all_s = {}
        cur = settings()
        cur.update({k: new[k] for k in ("apps", "wsl", "docker", "force") if k in new})
        cur = _valid(cur)
        all_s["gamemode"] = cur
        _write(SETTINGS, all_s)
        return cur


def state():
    s = _read(STATE, {})
    if not isinstance(s, dict) or not s.get("active"):
        return {"active": False}
    closed = s.get("closed") if isinstance(s.get("closed"), list) else []
    return {**s, "closed": [c for c in closed if isinstance(c, dict) and isinstance(c.get("name"), str)]}


def _state_problem():
    """The list of closed apps must never be replaced because the file could not be read for a moment."""
    try:
        with open(STATE, encoding="utf-8") as f:
            f.read(1)
    except FileNotFoundError:
        pass
    except OSError as e:
        return {"ok": False, "msg": f"Nothing was changed: the state of game mode cannot be read ({e})."}
    return None


def candidates(processes):
    """Running programs that can be closed, grouped by name, heaviest first."""
    groups = {}
    for p in processes:
        name = p.get("name") or ""
        if not name or name.lower() in PROTECTED or p.get("category") not in ("App", "Development", "Other") or p.get("closable") == "no":
            continue
        g = groups.setdefault(name.lower(), {"name": name, "mem": 0, "cpu": 0.0, "count": 0, "desc": p.get("file_desc") or p.get("product") or ""})
        g["mem"] += p.get("mem") or 0
        g["cpu"] += p.get("cpu") or 0
        g["count"] += 1
    out = [g for g in groups.values() if g["mem"] > 50 * 2**20]
    return sorted(out, key=lambda g: -g["mem"])[:40]


def _procs(name):
    n = name.lower()
    return [p for p in psutil.process_iter(["name", "exe", "ppid"]) if (p.info["name"] or "").lower() == n]


def _main_exe(procs):
    names = {p.pid: (p.info["name"] or "").lower() for p in procs}
    for p in procs:  # the main process is the one whose parent does not have the same name
        if names.get(p.info["ppid"]) != (p.info["name"] or "").lower() and p.info["exe"]:
            return p.info["exe"]
    return next((p.info["exe"] for p in procs if p.info["exe"]), None)


def _run(args, timeout):
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _close(name, force):
    _run([system_exe("taskkill.exe"), "/IM", name], 15)
    for _ in range(16):
        time.sleep(0.5)
        if not _procs(name):
            return "closed"
    if force:
        _run([system_exe("taskkill.exe"), "/F", "/T", "/IM", name], 15)
        time.sleep(1)
        return "closed (forced)" if not _procs(name) else "will not close"
    return "did not respond to the close request"


def _wsl_running():
    """With nothing running, wsl.exe can answer with a sentence: only a line that can be the name of a distribution counts."""
    r = _run([system_exe("wsl.exe"), "--list", "--running", "--quiet"], 15)
    if r is None or r.returncode != 0:
        return False
    text = r.stdout.decode("utf-16-le" if b"\0" in r.stdout else "utf-8", errors="ignore")
    return any(re.fullmatch(r"[\w.-]+", line.strip("\0\ufeff \t")) for line in text.splitlines())


_lock = threading.Lock()


def activate(expected=None):
    """expected: the settings that were confirmed. If the file has changed since then, nothing is closed."""
    with _lock:
        problem = _state_problem()
        if problem:
            return problem
        if state().get("active"):
            return {"ok": False, "msg": "Game mode is already on."}
        s = settings()
        if expected is not None and s != expected:
            return {"ok": False, "msg": "Nothing was changed: the settings changed while they were being confirmed. Try again."}
        mem_before = psutil.virtual_memory().available
        report, failed = [], []
        st = {"active": True, "ts": time.time(), "closed": [], "docker": None, "wsl": False, "freed": 0, "report": report}
        # Each app is written down before it is closed: if anything stops here, "Turn off" still knows what to reopen
        try:
            _write(STATE, st)
        except OSError as e:
            return {"ok": False, "msg": f"Nothing was changed: the state of game mode cannot be saved ({e})."}
        for name in s["apps"]:
            procs = _procs(name)
            if not procs:
                report.append(f"{name}: not running")
                continue
            exe = _main_exe(procs)
            if exe:
                st["closed"].append({"name": name, "exe": exe})
                _write(STATE, st)
            res = _close(name, s["force"])
            report.append(f"{name}: {res}" + ("" if exe or not res.startswith("closed") else ", to be reopened by hand"))
            if not exe or not res.startswith("closed"):
                failed.append(report[-1])
            if exe and not res.startswith("closed"):
                st["closed"].pop()
            _write(STATE, st)
        if s["docker"]:
            dp = _procs("Docker Desktop.exe")
            if dp:
                st["docker"] = _main_exe(dp)
                _write(STATE, st)
                res = _close("Docker Desktop.exe", True)
                report.append(f"Docker Desktop: {res}")
                if not res.startswith("closed"):
                    st["docker"] = None
                    failed.append(report[-1])
        if s["wsl"] and _wsl_running():
            r = _run([system_exe("wsl.exe"), "--shutdown"], 60)
            st["wsl"] = r is not None and r.returncode == 0
            report.append("WSL: shut down" if st["wsl"] else "WSL: did not shut down")
            if not st["wsl"]:
                failed.append(report[-1])
        time.sleep(2)
        freed = st["freed"] = max(0, psutil.virtual_memory().available - mem_before)
        _write(STATE, st)
        journal.add("gamemode", "Game mode enabled", f"RAM freed {freed / 2**30:.1f} GB · " + "; ".join(report))
        return {"ok": True, "msg": f"RAM freed: {freed / 2**30:.1f} GB", "report": report, "failed": failed, "freed": freed}


def _reopenable(exe, name):
    """The list of closed apps is a file: start only a local .exe with the same name as the app that was closed."""
    return (isinstance(exe, str) and isinstance(name, str) and re.match(r"[A-Za-z]:\\", exe) is not None
            and _APP.fullmatch(name) is not None and os.path.basename(exe).lower() == name.lower() and os.path.isfile(exe))


def deactivate():
    with _lock:
        problem = _state_problem()
        if problem:
            return problem
        st = state()
        if not st.get("active"):
            return {"ok": False, "msg": "Game mode is not on."}
        reopened, failed = [], []
        docker = [{"name": "Docker Desktop.exe", "exe": st["docker"]}] if st.get("docker") else []
        for c in st["closed"] + docker:
            if _procs(c["name"]):
                continue
            try:
                if not _reopenable(c.get("exe"), c["name"]):
                    raise OSError
                start_app(c["exe"])
                reopened.append(c["name"].replace("Docker Desktop.exe", "Docker Desktop"))
            except OSError:
                failed.append(c["name"])
        lost = ["Not reopened, start them by hand: " + ", ".join(failed)] if failed else []
        _write(STATE, {"active": False, "last": st.get("ts")})
        journal.add("gamemode", "Game mode disabled", " · ".join(["Reopened: " + (", ".join(reopened) or "none")] + lost))
        return {"ok": True, "msg": " · ".join(["Reopened: " + (", ".join(reopened) or "no programs")] + lost), "reopened": reopened}
