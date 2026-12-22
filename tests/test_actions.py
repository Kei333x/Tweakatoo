import re
import threading
import uuid
import winreg
from types import SimpleNamespace

import pytest

import actions
import audit
import runner

GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"
DOH = r"HKLM:\SYSTEM\CurrentControlSet\Services\Dnscache\InterfaceSpecificParameters\{%s}\DohInterfaceSettings\Doh\1.1.1.1" % GUID
TELEMETRY = {"path": r"HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection", "name": "AllowTelemetry", "type": "DWord"}
NIC = {"name": "Ethernet 2", "pnp": r"PCI\VEN_8086&DEV_15F3\1", "classKey": "0001"}


@pytest.mark.parametrize("aid, params", [
    ("power.plan", {}), ("defender.rt", {}), ("smb1.off", {}),
    ("power.restore", {"scheme": GUID, "overlay": None}),
    ("power.settings", {"items": [{"sub": "SUB_SLEEP", "set": "STANDBYIDLE", "ac": 0, "dc": None}]}),
    ("reg.set", {"items": [{**TELEMETRY, "value": 1}]}),
    ("reg.restore", {"items": [{**TELEMETRY, "exists": False, "value": None}]}),
    ("reg.restore", {"items": [{"path": DOH, "name": "DohFlags", "type": "QWord", "exists": True, "value": 1}]}),
    ("startup.restore", {"items": [{"scope": "HKCU", "name": "App (beta).lnk", "folder": True, "hex": "030000"}]}),
    ("svc.start", {"name": "SysMain", "start": "auto"}),
    ("nic.power", {**NIC, "keywords": ["*EEE", "EnableGreenEthernet"]}),
    ("nic.restore", {**NIC, "before": {"kw": {"*EEE": "1"}, "allowOff": True, "pnpCap": {"exists": False, "value": None}}}),
    ("dns.doh", {"guid": "{%s}" % GUID, "servers": ["1.1.1.1", "2606:4700:4700::1111"]}),
    ("fw.on", {"profiles": ["Public"]}), ("wsl.config", {"memory": 8}), ("wsl.restore", {"content": None}),
])
def test_allowed_legitimate_action_passes(aid, params):
    assert actions.allowed(aid, params)


@pytest.mark.parametrize("aid, params", [
    ("reg.set", {"items": [{"path": r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "name": "x", "type": "String", "value": "evil.exe"}]}),
    ("reg.set", {"items": [{**TELEMETRY, "type": "String", "value": "x"}]}),
    ("reg.restore", {"items": [{"path": DOH + r"\..\..\x", "name": "DohFlags", "type": "QWord", "exists": True, "value": 1}]}),
    ("reg.restore", {"items": [{"path": DOH, "name": "ImagePath", "type": "QWord", "exists": True, "value": 1}]}),
    ("reg.restore", {"items": []}), ("reg.set", {}),
    ("reg.restore", {"items": [{**TELEMETRY, "exists": {}, "value": "x"}]}),
    ("power.restore", {"scheme": "/import"}), ("power.settings", {"items": [{"sub": "SUB_SLEEP", "set": "OTHER", "ac": 0}]}),
    ("startup.toggle", {"scope": "HKCU", "name": "*"}), ("startup.restore", {"items": [{"scope": "HKCU", "name": "a[b]", "hex": None}]}),
    ("startup.toggle", {"scope": "HKCR", "name": "x"}),
    ("svc.start", {"name": "WinDefend", "start": "disabled"}), ("svc.start", {"name": "SysMain' or '1'='1", "start": "auto"}),
    ("nic.power", {**NIC, "name": "*", "keywords": []}), ("nic.power", {**NIC, "classKey": r"0001\..\x", "keywords": []}),
    ("dns.doh", {"guid": GUID + r"\x", "servers": ["1.1.1.1"]}), ("dns.doh", {"guid": GUID, "servers": [r"1.1.1.1\x"]}),
    ("fw.restore", {"profiles": ["*"]}), ("wsl.config", {"memory": "8\nkernel=x"}), ("unknown", {}), ("reg.set", None),
])
def test_allowed_anything_else_is_refused(aid, params):
    assert not actions.allowed(aid, params)


def test_every_setting_proposed_by_the_checkup_is_allowed():
    with open(audit.__file__, encoding="utf-8") as f:
        source = f.read()
    pairs = re.findall(r'"path": r"(HK[^"]+)", "name": "([^"]+)"', source) + re.findall(r'r"(HKCU:[^"]+)", "([^"]+)", \d', source)
    assert len(pairs) == 15
    assert {(p.lower(), n.lower()) for p, n in pairs} == actions.REG_ALLOWED


def test_undo_of_a_tampered_journal_runs_nothing(journal, monkeypatch):
    monkeypatch.setattr(runner, "run", lambda *a, **k: pytest.fail("PowerShell started"))
    bad = {"action": "svc.start", "params": {"name": "WinDefend", "start": "disabled"}}
    entry = journal.add("action", "x", undo=bad)
    assert actions.undo(entry["id"])["ok"] is False


@pytest.fixture
def auditor(monkeypatch):
    a = audit.Auditor()
    raw = {"startup": [{"scope": "HKCU", "name": "App", "command": "app.exe", "enabled": True, "exeExists": True}],
           "security": {"firewall": [{"name": "Public", "on": False}]}}
    monkeypatch.setattr(audit.runner, "run", lambda *a, **k: {"data": raw})
    a.refresh()
    return a


def test_resolve_returns_only_proposed_actions(auditor):
    st = auditor.state()
    uids = [x["uid"] for i in st["items"] for x in i["actions"]] + [s["uid"] for s in st["startup"]]
    resolved = auditor.resolve(uids)
    assert {"id": "startup.toggle", "params": {"scope": "HKCU", "name": "App", "folder": False, "enable": False}} in resolved
    assert all(actions.allowed(r["id"], r["params"]) for r in resolved)
    assert auditor.resolve(["reg.set", ""]) == [None, None]


@pytest.mark.parametrize("uri", ["https://example.com", "ms-settings:x&calc", "ms-settings:../x", "cmd.exe", r"C:\x.exe", "windowsdefender://x/../y", "file:///c:/x", ""])
def test_open_target_refuses_everything_else(monkeypatch, uri):
    monkeypatch.setattr(actions, "open_as_user", lambda u: pytest.fail("opened"))
    monkeypatch.setattr(actions.os, "startfile", lambda u: pytest.fail("opened"), raising=False)
    assert actions.open_target(uri) is False


def test_open_target_accepts_every_link_of_the_checkup(monkeypatch):
    opened = []
    monkeypatch.setattr(actions, "open_as_user", opened.append)
    monkeypatch.setattr(actions.os, "startfile", opened.append, raising=False)
    with open(audit.__file__, encoding="utf-8") as f:
        uris = [u for u in re.findall(r'"uri": "([^"]+)"', f.read()) if not u.startswith("https://")]
    assert uris and all(actions.open_target(u) for u in uris)
    assert all(u.startswith(("ms-settings:", "windowsdefender:", "C:\\")) for u in opened)


# ---------------------------------------------------------------- blocks run for real, against fakes or a throwaway key

@pytest.fixture
def ps(tmp_path, monkeypatch, journal):
    """Real PowerShell, never elevated. Returns a function that adds definitions which replace commands and variables."""
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(actions, "needs_admin", lambda aid, params: False)
    monkeypatch.setattr(actions, "allowed", lambda aid, params: True)
    return lambda code: monkeypatch.setattr(actions, "_PRELUDE", actions._PRELUDE + "\n" + code)


@pytest.fixture
def key():
    sub = "Software\\PC-control-test-" + uuid.uuid4().hex
    winreg.CloseKey(winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub))
    try:
        yield SimpleNamespace(ps="HKCU:\\" + sub, sub=sub)
    finally:
        for name in ("child", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub + ("\\" + name if name else ""))
            except FileNotFoundError:
                pass


def values(key):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key.sub) as k:
        return {n: (v, t) for n, v, t in (winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1]))}


def set_value(key, name, value, kind):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key.sub, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, kind, value)


def reg_item(key, name, value=7):
    return {"path": key.ps, "name": name, "type": "DWord", "value": value}


def test_every_block_is_valid_powershell(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    code = {"prelude": actions._PRELUDE, **actions.PS}
    res = runner.run("$PSVersionTable.PSVersion.Major; foreach ($c in $In.PSObject.Properties) { $e = $null; [void][Management.Automation.Language.Parser]::ParseInput($c.Value, [ref]$null, [ref]$e); $Results[$c.Name] = @($e | ForEach-Object { \"$_\" }) }", code)
    assert set(res) == set(code) and not any(res.values())


def test_reg_set_and_undo_restore_value_type_and_absence(ps, key):
    set_value(key, "number", 4294967295, winreg.REG_DWORD)
    set_value(key, "text", "%TEMP%\\x", winreg.REG_EXPAND_SZ)
    set_value(key, "big", 5, winreg.REG_QWORD)
    before = values(key)
    res = actions.run([{"id": "reg.set", "params": {"items": [reg_item(key, n) for n in ("number", "text", "big", "new")]}}])[0]
    assert res["ok"], res["msg"]
    assert values(key) == {n: (7, winreg.REG_DWORD) for n in ("number", "text", "big", "new")}
    assert actions.undo(res["journal"])["ok"]
    assert values(key) == before
    assert actions.undo(res["journal"])["ok"] is False


def test_reg_set_failure_halfway_can_be_undone(ps, key, journal):
    ps("$realSet = ${function:RegSet}; function RegSet($p, $n, $type, $v) { if ($n -eq 'second') { throw 'access denied' }; & $realSet $p $n $type $v }")
    set_value(key, "first", 1, winreg.REG_DWORD)
    res = actions.run([{"id": "reg.set", "params": {"items": [reg_item(key, "first"), reg_item(key, "second")]}}])[0]
    assert not res["ok"] and "access denied" in res["msg"] and "Journal" in res["msg"]
    assert values(key)["first"][0] == 7
    entry = journal.get(res["journal"])
    assert entry["ok"] is False and entry["undo"]["action"] == "reg.restore"
    assert actions.undo(entry["id"])["ok"]
    assert values(key) == {"first": (1, winreg.REG_DWORD)}


def test_reg_set_interrupted_can_be_undone(ps, key, journal):
    ps("$realSet = ${function:RegSet}; function RegSet($p, $n, $type, $v) { & $realSet $p $n $type $v; [Environment]::Exit(1) }")
    set_value(key, "first", 1, winreg.REG_DWORD)
    res = actions.run([{"id": "reg.set", "params": {"items": [reg_item(key, "first")]}}, {"id": "reg.set", "params": {"items": [reg_item(key, "other")]}}])
    assert values(key) == {"first": (7, winreg.REG_DWORD)}
    assert journal.get(res[0]["journal"])["undo"]["params"]["items"][0]["value"] == 1
    assert journal.get(res[1]["journal"])["undo"] is None


def test_reg_set_unreadable_or_unknown_value_changes_nothing(ps, key):
    set_value(key, "odd", b"\1\2", winreg.REG_BINARY)
    set_value(key, "first", 1, winreg.REG_DWORD)
    before = values(key)
    res = actions.run([{"id": "reg.set", "params": {"items": [reg_item(key, "first"), reg_item(key, "odd")]}}])[0]
    assert not res["ok"] and "unexpected type" in res["msg"] and values(key) == before


def test_reg_restore_failure_is_reported_and_does_not_stop_the_others(ps, key, journal):
    ps("function RegDel { throw 'access denied' }")
    items = [{**reg_item(key, "a"), "exists": False, "value": None}, {**reg_item(key, "b", 3), "exists": True}]
    entry = journal.add("action", "x", undo={"action": "reg.restore", "params": {"items": items}})
    assert "access denied" in actions.undo(entry["id"])["msg"]
    assert values(key)["b"][0] == 3 and journal.get(entry["id"])["undone"] is None


def test_startup_toggle_restores_the_bytes_and_ignores_a_repeat(ps, key, journal):
    ps(f"$ApprPath['HKCU'] = '{key.ps}'")
    set_value(key, "App", b"\2\0\0\0\1", winreg.REG_BINARY)
    off = {"id": "startup.toggle", "params": {"scope": "HKCU", "name": "App", "folder": False, "enable": False}}
    first, again = actions.run([off])[0], actions.run([off])[0]
    assert first["ok"] and again["ok"] and "already" in again["msg"]
    assert journal.get(again["journal"])["undo"] is None
    assert values(key)["App"][0][0] == 3
    assert actions.undo(first["journal"])["ok"] and values(key)["App"] == (b"\2\0\0\0\1", winreg.REG_BINARY)


POWERCFG = """
$log = [Collections.ArrayList]@()
function powercfg { $global:LASTEXITCODE = 0; $line = $args -join ' '; [void]$log.Add($line); $Results['log'] = @($log)
  if ($line -like '/getactivescheme*') { 'GUID: ACTIVE (Plan)' }
  elseif ($line -like '/q*') { QUERY }
  elseif ($line -like 'FAIL*') { $global:LASTEXITCODE = 1; 'refused' } }
"""
QUERY = "'min: 0x00000000', 'AC: 0x00000384', 'DC: 0x0000012c'"
SLEEP = {"items": [{"sub": "SUB_SLEEP", "set": s, "ac": 0, "dc": 0} for s in ("STANDBYIDLE", "HIBERNATEIDLE")]}
OTHER = "a1841308-3541-4fab-bc81-f71556f20b4a"


def fake_powercfg(fail="none", active=GUID, query=QUERY):
    return POWERCFG.replace("QUERY", query).replace("FAIL", fail).replace("ACTIVE", active)


def test_power_settings_only_on_ac_can_be_undone(ps, journal):
    ps(fake_powercfg())
    items = [{"sub": "SUB_SLEEP", "set": "STANDBYIDLE", "ac": 0, "dc": None}]
    res = actions.run([{"id": "power.settings", "params": {"items": items}}])[0]
    assert res["ok"] and journal.get(res["journal"])["undo"]["params"]["items"] == [{**items[0], "ac": 900}]
    assert actions.undo(res["journal"])["ok"]


def test_undo_changed_after_the_confirmation_is_refused(journal, monkeypatch):
    monkeypatch.setattr(actions.runner, "run", lambda *a, **k: pytest.fail("executed"))
    entry = journal.add("action", "x", undo={"action": "defender.rt.off", "params": {}})
    assert actions.undo(entry["id"], expected={"action": "power.plan", "params": {}})["ok"] is False


def test_describe_undo_shows_the_values_that_will_be_written():
    nic = {"name": "Ethernet", "pnp": "PCI", "before": {"kw": {"*EEE": "7"}}}
    assert "*EEE" in actions.describe_undo({"action": "nic.restore", "params": nic})
    assert OTHER in actions.describe_undo({"action": "power.restore", "params": {"scheme": OTHER}})
    assert actions.describe_undo(None) == "unknown"


def test_power_settings_failure_halfway_keeps_plan_and_previous_values(ps, journal):
    ps(fake_powercfg(fail="/setacvalueindex * HIBERNATEIDLE"))
    res = actions.run([{"id": "power.settings", "params": SLEEP}])[0]
    params = journal.get(res["journal"])["undo"]["params"]
    assert not res["ok"] and params["scheme"] == GUID
    assert params["items"] == [{"sub": "SUB_SLEEP", "set": s, "ac": 900, "dc": 300} for s in ("STANDBYIDLE", "HIBERNATEIDLE")]


def test_power_settings_unreadable_value_changes_nothing(ps, journal):
    ps(fake_powercfg(query="'nothing here'"))
    res = actions.run([{"id": "power.settings", "params": SLEEP}])[0]
    assert not res["ok"] and "not readable" in res["msg"] and journal.get(res["journal"])["undo"] is None


def test_power_settings_undo_goes_to_the_plan_that_was_changed(ps, monkeypatch):
    ps(fake_powercfg(active=OTHER))
    seen, real = [], runner.run
    monkeypatch.setattr(runner, "run", lambda *a, **k: seen.append(real(*a, **k)) or seen[-1])
    assert actions._run_ps_batch([("power.settings", {**SLEEP, "scheme": GUID})])[0]["ok"]
    changes = [c for c in seen[0]["log"] if c.startswith("/set")]
    assert len(changes) == 4 and all(GUID in c for c in changes)


def test_power_restore_without_overlay_goes_back_to_the_default_one(ps, monkeypatch):
    ps(fake_powercfg())
    seen, real = [], runner.run
    monkeypatch.setattr(runner, "run", lambda *a, **k: seen.append(real(*a, **k)) or seen[-1])
    actions._run_ps_batch([("power.restore", {"scheme": GUID, "overlay": None})])
    assert seen[0]["log"][-1] == "/overlaysetactive 00000000-0000-0000-0000-000000000000"


FAKE_NIC = """
$ck = @{ v = 'none' }
function Get-NetAdapterAdvancedProperty { [pscustomobject]@{ RegistryValue = '1' } }
function Set-NetAdapterAdvancedProperty { param($Name, $RegistryKeyword, $RegistryValue, [switch]$NoRestart) if ($RegistryKeyword -eq 'FAIL') { throw 'refused' } }
function Get-CimInstance { }
function RegGet { [ordered]@{ exists = $false; type = $null; value = $null } }
function RegSet { }
function RegDel { }
function Restart-NetAdapter { throw 'no restart' }
"""


def test_nic_failures_do_not_lose_the_previous_state(ps, journal):
    ps(FAKE_NIC)
    ok, half = [actions.run([{"id": "nic.power", "params": {**NIC, "keywords": k}}])[0] for k in (["*EEE"], ["*EEE", "FAIL"])]
    assert ok["ok"] and "did not restart" in ok["msg"]
    assert not half["ok"] and journal.get(half["journal"])["undo"]["params"]["before"]["kw"] == {"*EEE": "1", "FAIL": "1"}
    undone = actions.undo(ok["journal"])
    assert undone["ok"] and "did not restart" in undone["msg"]


def test_firewall_undo_turns_off_only_what_was_off(ps, journal):
    ps("function Get-NetFirewallProfile { [pscustomobject]@{ Name = 'Public'; Enabled = 'True' }, [pscustomobject]@{ Name = 'Private'; Enabled = 'False' } }; function Set-NetFirewallProfile { }")
    res = actions.run([{"id": "fw.on", "params": {"profiles": ["Public", "Private"]}}])[0]
    assert journal.get(res["journal"])["undo"]["params"] == {"profiles": ["Private"]}


def test_protections_already_as_requested_leave_no_undo(ps, journal):
    ps("function Get-MpPreference { @{ DisableRealtimeMonitoring = $false } }; function Get-WindowsOptionalFeature { }; function Set-MpPreference { throw 'x' }; function Disable-WindowsOptionalFeature { throw 'x' }")
    for r in actions.run([{"id": "defender.rt"}, {"id": "smb1.off"}]):
        assert r["ok"] and "already" in r["msg"] and journal.get(r["journal"])["undo"] is None


def test_uac_undo_that_hides_its_effect_still_asks(ps):
    ps("function Confirm-Risk($what) { throw \"asked: $what\" }; function RegSet { throw 'changed' }; function RegDel { throw 'changed' }")
    uac = {"path": r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System", "name": "EnableLUA", "value": 1}
    batch = [("reg.restore", {"items": [{**uac, **x}]}) for x in ({"type": "DWord", "exists": False}, {"type": "String", "exists": True, "value": "1"})]
    assert all(r["msg"].startswith("asked: ") for r in actions._run_ps_batch(batch))


# ---------------------------------------------------------------- run and undo

def test_two_undos_at_the_same_time_run_once(journal, monkeypatch):
    entry = journal.add("action", "x", undo={"action": "defender.rt.off", "params": {}})
    started, go, runs = threading.Event(), threading.Event(), []

    def slow(batch):
        runs.append(batch)
        started.set()
        go.wait(10)
        return [{"ok": True, "msg": ""}]
    monkeypatch.setattr(actions, "_run_ps_batch", slow)
    first = []
    t = threading.Thread(target=lambda: first.append(actions.undo(entry["id"])))
    t.start()
    assert started.wait(10)
    second = actions.undo(entry["id"]), actions.run([{"id": "defender.rt"}])[0]
    go.set()
    t.join()
    assert first[0]["ok"] and not any(r["ok"] for r in second) and len(runs) == 1
    assert actions.undo(entry["id"])["ok"] is False and len(runs) == 1


def test_change_with_an_unexpected_answer_is_still_in_the_journal(journal, monkeypatch):
    monkeypatch.setattr(actions, "_run_ps_batch", lambda batch: [{"ok": True, "msg": "", "before": {"state": "Running"}}])
    res = actions.run([{"id": "svc.start", "params": {"name": "SysMain", "start": "auto"}}])[0]
    assert res["journal"] and journal.get(res["journal"])["undo"] is None


@pytest.fixture
def home(tmp_path, monkeypatch, journal):
    monkeypatch.setattr(actions.os.path, "expanduser", lambda p: str(tmp_path))
    return tmp_path / ".wslconfig"


@pytest.mark.parametrize("content", [None, b"[wsl2]\nmemory=4GB\n", b"\xef\xbb\xbf[wsl2]\r\nmemory=4GB\r\n"])
def test_wslconfig_undo_restores_the_same_bytes(home, content):
    if content is not None:
        home.write_bytes(content)
    res = actions.run([{"id": "wsl.config", "params": {"memory": 8}}])[0]
    assert b"memory=8GB" in home.read_bytes()
    assert actions.undo(res["journal"])["ok"]
    assert (home.read_bytes() if home.exists() else None) == content


def test_wslconfig_undo_does_not_delete_later_edits(home):
    res = actions.run([{"id": "wsl.config", "params": {"memory": 8}}])[0]
    home.write_text("[wsl2]\nmemory=12GB\n")
    assert actions.undo(res["journal"])["ok"] is False and "12GB" in home.read_text()
