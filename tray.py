"""Icon in the notification area (next to the clock) and automatic start at sign-in.

- Icon: opens the dashboard, shows the Sentinel status, closes the monitor. When a new critical event appears
  (graphics driver reset, WHEA error, unexpected shutdown, blue screen) it shows a notification.
  Requires the pystray library; without it the monitor still works, just without the icon.
- Automatic start: "MonitorProcessi" value in HKCU\\...\\Run that launches the monitor with --no-browser --tray.
"""
import os
import re
import sys
import threading
import time
import winreg

import journal
import language
import paths

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "MonitorProcessi"


def _pythonw():
    exe = sys.executable
    cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return cand if os.path.isfile(cand) else exe


def autostart_command():
    if paths.PACKAGED:
        return f'"{sys.executable}" --no-browser --tray'
    return f'"{_pythonw()}" "{os.path.join(HERE, "monitor.py")}" --no-browser --tray'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v, _ = winreg.QueryValueEx(k, RUN_NAME)
            return bool(v)
    except OSError:
        return False


def set_autostart(enable):
    journal.check()  # raises before touching the registry if the change could not be recorded
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enable:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass
    journal.add("settings", "Monitor automatic start " + ("enabled" if enable else "disabled"),
                autostart_command() if enable else "")
    return autostart_enabled()


# The bird's head on a 32 x 32 grid: SVG paths with absolute commands only
_BODY = "M6.4,20C5.6,25 4.4,28.4 2,32H19.6L19,26Z"
_CREST = "M17.4,11C13.4,4.6 8.5,2.4 2.6,1.6C5.2,4.2 6.4,6 7.2,8C4.8,7.2 2.8,7.2 .6,7.8C4.4,9.6 7.2,12 9.4,16Z"
_CREST_UP = "M8.2,13.5C6,9 5.6,5 6,1C8.2,3.4 9.4,5.4 10.4,7.6C10.8,4.6 11.8,2.4 13.6,.4C14.8,3.2 15.2,5.4 15,7.8C16.2,5.8 17.6,4.4 19.6,3.4C19.8,7 19,10 18,13Z"
_WRENCH = "M20,20.4H26.2C26.6,17.6 28.6,16.2 31.6,16.6L28.4,20.6V23.6L31.6,27.6C28.6,28 26.6,26.6 26.2,24H20Z"
_BEAK = "M19.6,12.4C25.4,12.8 28,18 25.6,25.4C24.4,22.8 22.8,22 20.4,22Z"


def _outline(path, scale):
    """Points of a closed SVG path (M, L, H, V, C, Z), with curves split into short segments."""
    points, x, y = [], 0.0, 0.0
    for command, text in re.findall(r"([MLHVC])([^MLHVCZ]*)", path):
        v = [float(n) for n in re.findall(r"-?\d*\.?\d+", text)]
        if command == "H":
            x = v[0]
        elif command == "V":
            y = v[0]
        elif command == "C":
            for i in range(0, len(v), 6):
                x1, y1, x2, y2, x3, y3 = v[i:i + 6]
                for t in (s / 12 for s in range(1, 13)):
                    a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                    points.append(((a * x + b * x1 + c * x2 + d * x3) * scale, (a * y + b * y1 + c * y2 + d * y3) * scale))
                x, y = x3, y3
            continue
        else:
            for i in range(0, len(v), 2):
                x, y = v[i], v[i + 1]
                points.append((x * scale, y * scale))
            continue
        points.append((x * scale, y * scale))
    return points


def _icon_image(alert=False, side=64):
    """The cockatoo with the wrench: its crest is up when something needs attention."""
    from PIL import Image, ImageDraw
    size, scale = 256, 8
    img = Image.new("RGB", (size, size), "#5B2F25")
    d = ImageDraw.Draw(img)
    for path, color in ((_BODY, "#D5DBE1"), (_CREST_UP if alert else _CREST, "#FFDC55"), (_WRENCH, "#DDE4EA"), (_BEAK, "#17191C")):
        d.polygon(_outline(path, scale), fill=color)
    for x, y, r, color in ((13.6, 19, 9, "#FCFBF7"), (11.8, 22, 3.4, "#F2641C"), (17.4, 16.6, 2.2, "#12181F")):
        d.ellipse([(x - r) * scale, (y - r) * scale, (x + r) * scale, (y + r) * scale], fill=color)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), 7 * scale, fill=255)
    img.putalpha(mask)
    return img.resize((side, side), Image.LANCZOS)


def _toggle_autostart(icon):
    try:
        set_autostart(not autostart_enabled())
    except (journal.JournalError, OSError) as e:
        icon.notify(language.tr(f"Nothing was changed. {e}")[:250], "Tweakatoo")


class Tray:
    def __init__(self, open_dashboard, sentinel, on_exit, busy=lambda: False, refuse_changes=lambda: None):
        self.open_dashboard = open_dashboard
        self.sentinel = sentinel
        self.on_exit = on_exit
        self.busy = busy  # True while a change to the system is being carried out
        self.refuse_changes = refuse_changes
        self.icon = None
        self.alert = False
        self.closing = False

    def available(self):
        try:
            import pystray  # noqa: F401
            return True
        except ImportError:
            return False

    def _status_text(self, _item=None):
        s = self.sentinel.summary()
        if not s["ok"]:
            return language.tr("Health: event log not readable" if s["error"] else "Health: reading…")
        n = s["since_boot"]
        return language.tr("Health: no critical errors since startup" if not n else f"Health: {n} critical event{'' if n == 1 else 's'} since startup")

    def _notify(self, new):
        self.alert = True
        if self.icon:
            self.icon.icon = _icon_image(True)
            labels = sorted({e["label"] for e in new})
            try:
                self.icon.notify(language.tr(f"{len(new)} new event{'' if len(new) == 1 else 's'}: {', '.join(labels)}. Open the System health tab."),
                                 "Tweakatoo")
            except Exception:
                pass

    def run(self):
        """Blocks the calling thread (must run on the main thread)."""
        import pystray
        open_dash = lambda *_: (setattr(self, "alert", False), self.icon and setattr(self.icon, "icon", _icon_image(False)), self.open_dashboard())
        menu = pystray.Menu(
            pystray.MenuItem(lambda _i: language.tr("Open Tweakatoo"), open_dash, default=True),
            pystray.MenuItem(self._status_text, None, enabled=False),
            pystray.MenuItem(lambda _i: language.tr("Start with Windows"), lambda *_: _toggle_autostart(self.icon), checked=lambda _i: autostart_enabled()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda _i: language.tr("Exit"), lambda *_: self._quit()),
        )
        self.icon = pystray.Icon("MonitorProcessi", _icon_image(False), "Tweakatoo", menu)
        self.sentinel.listeners.append(self._notify)
        self.icon.run()

    def refresh(self):
        """Draws the menu again: its texts depend on the language."""
        if self.icon:
            self.icon.update_menu()

    def _quit(self):
        if not self.closing:
            self.closing = True
            threading.Thread(target=self._exit).start()

    def _exit(self, pause=time.sleep):
        """Closing halfway through a change would leave it applied but not recorded in the Journal."""
        self.refuse_changes()
        if self.busy():
            try:
                self.icon.notify(language.tr("A change is still being carried out: the monitor closes by itself as soon as it ends."), "Tweakatoo")
            except Exception:
                pass
            while self.busy():
                pause(0.5)
        try:
            if self.icon:
                self.icon.stop()
        except Exception:
            pass  # the monitor closes even if the icon cannot be removed
        pause(0.3)
        self.on_exit()
