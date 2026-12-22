"""Runs PowerShell scripts, normally or with administrator rights (a single UAC prompt per group).

The script receives the $Results variable (ordered dictionary) and the $In variable (parameters passed from Python);
whatever it puts in $Results comes back to Python as a dictionary. Each block can handle its own errors.
Save-Results writes what is in $Results so far: if the script is interrupted, it arrives in RunError.partial.
"""
import base64
import json
import os
import secrets
import subprocess
import tempfile

from health import ElevatedProcess, is_admin
from winsafe import CREATE_NO_WINDOW, POWERSHELL, PS_SAFE_ENV, PS_WORK_CLOSE, PS_WORK_OPEN, ps_quote, verified_script

_WRAPPER = """{safe_env}$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Results = [ordered]@{{}}
# CreateNew: with administrator rights, a file somebody else put there must not be overwritten. Opened first: without a
# place for the answer nothing runs
$mpOut = [IO.File]::Open({out}, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
function Write-Results {{ $mpBytes = [Text.Encoding]::UTF8.GetBytes(($Results | ConvertTo-Json -Depth 6 -Compress) + "`n"); $mpOut.Write($mpBytes, 0, $mpBytes.Length); $mpOut.Flush($true) }}
function Save-Results {{ $Results['__partial'] = $true; Write-Results; $Results.Remove('__partial') }}
$In = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{params}')) | ConvertFrom-Json
try {{
{work_open}
{body}
}} catch {{
  $Results['__error'] = "$_"
}} finally {{
  {work_close}
}}
try {{ Write-Results }} finally {{ $mpOut.Dispose() }}
"""


class RunError(Exception):
    """partial: what the script had saved with Save-Results before it was interrupted."""

    def __init__(self, message, partial=None):
        super().__init__(message)
        self.partial = partial or {}


def _answer(path):
    """Last complete line written by the script, or None. The last line can be cut short if the script was stopped."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().split("\n")
    except OSError:
        return None
    for line in reversed(lines):
        try:
            res = json.loads(line)
        except ValueError:
            continue
        if isinstance(res, dict):
            return res
    return None


def _wait(proc, timeout):
    """Waits for the elevated script; returns the error to report, or None."""
    try:
        proc.wait(timeout)
        return None
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.terminate()
        proc.wait(5)
        return TOO_LONG
    except (OSError, subprocess.TimeoutExpired):
        return "The script took too long and may still be running."


TOO_LONG = "The script took too long and was stopped."


def run(body, params=None, admin=False, timeout=900):
    """Runs `body` (PowerShell code) and returns $Results as a dictionary.
    With admin=True the UAC prompt appears (unless the monitor is already running as administrator).
    Raises RunError("cancelled") if the user declines the prompt."""
    error, stderr = None, b""
    tmp = tempfile.gettempdir()
    script = os.path.join(tmp, f"mp-run-{secrets.token_hex(16)}.ps1")
    out = os.path.join(tmp, f"mp-run-{secrets.token_hex(16)}-out.json")  # another name: the script's one must not reveal it
    # Parameters travel inside the script as Base64 data: one fingerprint covers the code and the values
    data = base64.b64encode(json.dumps(params or {}).encode("utf-8")).decode("ascii")
    text = _WRAPPER.format(safe_env=PS_SAFE_ENV, params=data, out=ps_quote(out), body=body,
                           work_open=PS_WORK_OPEN, work_close=PS_WORK_CLOSE)
    try:
        with open(script, "x", encoding="utf-8", newline="") as f:
            f.write(text)
        args = verified_script(script, text.encode("utf-8"))
        if admin and not is_admin():
            try:
                proc = ElevatedProcess(POWERSHELL, args)
            except PermissionError as e:
                raise RunError("cancelled" if str(e) == "cancelled" else str(e))
            error = _wait(proc, timeout)
        else:
            env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
            try:
                stderr = subprocess.run([POWERSHELL] + args, env=env, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW).stderr
            except subprocess.TimeoutExpired:
                error = TOO_LONG
        res = _answer(out)
        if res is None:
            detail = " ".join((stderr or b"").decode("oem", "replace").split())[:300]
            raise RunError(error or "The script produced no results." + (f" {detail}" if detail else ""))
        if res.pop("__partial", None):
            raise RunError(error or "The script was interrupted.", res)
        if res.get("__error"):
            raise RunError(res.pop("__error"), res)
        return res
    except OSError as e:
        raise RunError(f"The script could not be started: {e}") from e
    finally:
        for p in (script, out):
            try:
                os.remove(p)
            except OSError:
                pass
