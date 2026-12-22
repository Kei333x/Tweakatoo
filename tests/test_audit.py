import copy
import json
import os
import subprocess
import sys
import threading

import pytest

import audit

GOOD = {
    "ramGB": 16, "battery": False, "uptimeDays": 1,
    "scheme": {"guid": audit.GUID_BALANCED, "name": "Balanced"},
    "power": {k: {"ac": 0, "dc": 0} for k in ("sleep", "disk", "usb", "aspm", "wifi")},
    "startup": [],
    "services": {n: {"start": "Auto", "delayed": False, "state": "Running"} for n in ("SysMain", "WSearch")},
    "pagefile": ["C:\\pagefile.sys"], "crashDump": 3, "sysDisk": {"free": 500 * 2**30, "size": 1000 * 2**30},
    "nics": [{"name": "Ethernet", "desc": "Test adapter", "guid": "g", "pnp": "PCI\\X", "speed": "1 Gbps", "bps": 10**9,
              "wifi": False, "props": [], "allowOff": False, "dns": []}],
    "privacy": {"telemetryPolicy": 1},
    "security": {"defender": {"rt": True, "sigAge": 0, "tamper": True}, "av": [{"name": "Windows Defender", "state": 397568}],
                 "firewall": [{"name": "Public", "on": True}], "secureBoot": 1, "vbs": 2, "hvci": True,
                 "tpm": {"name": "TPM 2.0", "ok": True}, "tpmRead": True},
    "bios": {"date": "2099-01-01", "vendor": "V", "version": "1", "board": "Board", "model": "Model"},
    "cpu": {"name": "Intel(R) Core(TM) i5-14600K", "microcode": 0x12F},
    "gpus": [{"name": "Card", "version": "1.0", "date": "2099-01-01", "pnp": "PCI\\VEN_10DE"}],
}


def _with(path, value):
    raw = copy.deepcopy(GOOD)
    node = raw
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return raw


def _by_key(raw):
    return {i["key"]: i for i in audit.evaluate(raw)}


@pytest.mark.parametrize("path, value, key", [
    (("scheme",), None, "plan"),
    (("power", "sleep"), None, "sleep"),
    (("power", "disk"), None, "disk"),
    (("startup",), None, "count"),
    (("services",), {}, "sysmain"),
    (("services",), {}, "wsearch"),
    (("pagefile",), None, "pagefile"),
    (("crashDump",), None, "dump"),
    (("sysDisk",), {"free": None, "size": None}, "space"),
    (("nics",), None, "nics"),
    (("nics", 0, "props"), None, "nicpower-g"),
    (("privacy",), None, "telemetry"),
    (("privacy",), None, "user"),
    (("security", "defender", "rt"), None, "av"),
    (("security", "firewall"), [], "fw"),
    (("security", "secureBoot"), None, "sb"),
    (("security", "vbs"), None, "vbs"),
    (("bios",), {}, "bios"),
    (("cpu", "microcode"), None, "microcode"),
    (("gpus", 0, "date"), None, "gpu-Card"),
])
def test_evaluate_unread_value_is_neutral_item_without_actions(path, value, key):
    item = _by_key(_with(path, value))[key]

    assert item["status"] == "info"
    assert "could not be read" in item["value"]
    assert item["actions"] == []


def test_evaluate_complete_data_reports_nothing_unreadable():
    items = audit.evaluate(GOOD)

    assert not [i for i in items if "could not be read" in i["value"] or i["status"] in ("warn", "bad")]


def test_evaluate_unread_tpm_is_not_reported_missing():
    raw = _with(("security", "tpm"), None)
    raw["security"]["tpmRead"] = False

    assert _by_key(raw)["tpm"]["status"] == "info"


def test_evaluate_absent_tpm_is_still_a_warning():
    assert _by_key(_with(("security", "tpm"), None))["tpm"]["value"] == "not found"


def test_evaluate_disabled_third_party_antivirus_is_not_ok():
    raw = _with(("security", "av"), [{"name": "Other AV", "state": 0x060000}])
    raw["security"]["defender"] = {"rt": False}

    av = _by_key(raw)["av"]

    assert av["status"] == "bad"
    assert av["actions"] == []


def test_evaluate_enabled_third_party_antivirus_is_ok():
    raw = _with(("security", "av"), [{"name": "Other AV", "state": 0x061000}])

    assert _by_key(raw)["av"]["status"] == "ok"


def test_evaluate_third_party_antivirus_without_state_is_unread():
    raw = _with(("security", "av"), [{"name": "Other AV", "state": None}])
    raw["security"]["defender"] = None

    assert _by_key(raw)["av"]["status"] == "info"


def test_evaluate_startup_target_that_cannot_be_resolved_is_not_missing():
    entry = {"scope": "HKCU", "name": "tool", "command": "tool /x", "exe": "tool", "exeExists": None, "enabled": True}

    assert "broken" not in _by_key(_with(("startup",), [entry]))


def test_evaluate_bios_search_link_encodes_the_board_name():
    link = _by_key(_with(("bios", "board"), "A&B #1"))["bios"]["links"][0]["uri"]

    assert link.endswith("q=A%26B+%231+BIOS+download")


def test_resolve_repeated_code_runs_the_action_once():
    auditor = audit.Auditor()
    action = audit._act("smb1.off", "x")
    auditor.items = [{"actions": [action]}]

    assert len(auditor.resolve([action["uid"], action["uid"]])) == 1


def test_refresh_failure_is_not_restarted_by_the_next_poll(monkeypatch):
    def fail(*a, **k):
        raise audit.runner.RunError("boom")

    monkeypatch.setattr(audit.runner, "run", fail)
    auditor = audit.Auditor()

    auditor.refresh()
    state = auditor.state()

    assert state["updated"] and state["error"] == "boom"


def test_refresh_failure_is_retried_after_the_pause(monkeypatch):
    monkeypatch.setattr(audit.runner, "run", lambda *a, **k: {})
    now = [1000.0]
    monkeypatch.setattr(audit.time, "time", lambda: now[0])
    auditor = audit.Auditor()

    auditor.refresh()
    assert auditor.state()["error"]
    now[0] += audit.RETRY_PAUSE + 1

    assert auditor.state()["updated"] == 0


def test_refresh_requested_while_running_runs_once_more(monkeypatch):
    calls, started, release = [], threading.Event(), threading.Event()

    def collect(*a, **k):
        calls.append(1)
        started.set()
        release.wait(5)
        return {"data": copy.deepcopy(GOOD)}

    monkeypatch.setattr(audit.runner, "run", collect)
    auditor = audit.Auditor()
    worker = threading.Thread(target=auditor.refresh)
    worker.start()
    assert started.wait(5)

    auditor.refresh()
    auditor.refresh()
    release.set()
    worker.join(5)

    assert len(calls) == 2
    assert not auditor.running


def test_remote_access_pattern_matches_whole_names_only():
    import re
    pattern = re.search(r"\$remote = '(.+)'", audit._PS_GATHER).group(1)

    assert not re.search(pattern, "Collateral Viewer", re.I)
    assert re.search(pattern, "AteraAgent", re.I)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_startup_command_resolution(tmp_path):
    folder = tmp_path / "My App"
    folder.mkdir()
    (folder / "app.exe").write_bytes(b"")
    start = audit._PS_GATHER.index("function ExeOf")
    functions = audit._PS_GATHER[start:audit._PS_GATHER.index("$R = [ordered]@{}", start)]
    commands = [f"{folder}\\app -x", f"{folder}\\app.exe /s", "cmd /c echo", "no-such-tool-mp /x", f"{tmp_path}\\gone.exe"]
    script = functions + "\n$in = [Console]::In.ReadToEnd() | ConvertFrom-Json\n" \
        "$r = @($in | ForEach-Object { $e = ExeOf $_; @{ exe = $e; exists = (ExeState $e) } }); ConvertTo-Json -Compress -InputObject $r"
    ps = os.path.join(os.environ["SystemRoot"], r"System32\WindowsPowerShell\v1.0\powershell.exe")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}

    out = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", script], input=json.dumps(commands),
                         capture_output=True, text=True, env=env, timeout=60)
    res = json.loads(out.stdout)

    assert [r["exists"] for r in res] == [True, True, True, None, False]


def test_orphan_removal_leaves_out_names_the_server_would_refuse():
    entries = [{"scope": "HKCU", "name": n, "command": "", "folder": False} for n in ("good", "bad [1]")]

    action = _by_key(_with(("startup",), entries))["orphans"]["actions"][0]

    assert [i["name"] for i in action["params"]["items"]] == ["good"]
