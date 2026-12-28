"""Where the user's data lives: Journal, settings, benchmarks and Crash Analyzer reports.

Run from its source, the program keeps them in its own folder. The packaged program (Tweakatoo.exe) is installed in
Program Files, where nothing can be written without administrator rights: there they go in %LOCALAPPDATA%\\Tweakatoo.
"""
import ctypes
import os
import sys
from ctypes import wintypes

import winsafe

PACKAGED = bool(getattr(sys, "frozen", False))  # set by PyInstaller


def _local_appdata():
    """Of the user of the desktop, even when Tweakatoo was started with the password of another administrator."""
    folder = ctypes.windll.shell32.SHGetFolderPathW
    folder.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR]
    buf = ctypes.create_unicode_buffer(260)
    token = None
    if winsafe.is_admin():
        try:
            token = winsafe._shell_token()
        except OSError:
            pass  # File Explorer is not running: the folder of this account
    try:
        if folder(None, 0x1C, token, 0, buf) != 0:  # CSIDL_LOCAL_APPDATA
            raise OSError("The folder for the user's data was not found")
    finally:
        if token:
            winsafe._kernel32.CloseHandle(token)
    return buf.value


USER = os.path.join(_local_appdata(), "Tweakatoo") if PACKAGED else os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(USER, "data")
REPORTS = os.path.join(USER, "crash_reports")
