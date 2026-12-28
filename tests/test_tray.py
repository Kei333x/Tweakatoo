import pytest

import tray


class Icon:
    def __init__(self):
        self.stopped, self.messages = False, []

    def stop(self):
        self.stopped = True

    def notify(self, text, title):
        self.messages.append(text)


def test_registry_error_is_shown_by_the_icon(monkeypatch):
    def refused(_enable):
        raise PermissionError("access denied")
    monkeypatch.setattr(tray, "autostart_enabled", lambda: False)
    monkeypatch.setattr(tray, "set_autostart", refused)
    icon = Icon()
    tray._toggle_autostart(icon)
    assert "Nothing was changed" in icon.messages[0]


def test_exit_waits_for_the_change_in_progress():
    icon, left, events = Icon(), [True, True, False], []
    t = tray.Tray(None, None, lambda: events.append("exit"), busy=lambda: left.pop(0))
    t.icon = icon
    t._exit(pause=lambda _s: events.append("wait"))
    assert events[0] == "wait" and events[-1] == "exit" and icon.stopped
    assert len(icon.messages) == 1 and "change" in icon.messages[0]


def test_exit_without_changes_shows_no_message():
    icon, events = Icon(), []
    t = tray.Tray(None, None, lambda: events.append("exit"), busy=lambda: False)
    t.icon = icon
    t._exit(pause=lambda _s: None)
    assert events == ["exit"] and not icon.messages


def test_icon_changes_when_something_needs_attention():
    calm, alert = tray._icon_image(False), tray._icon_image(True)
    assert calm.size == alert.size == (64, 64) and calm.mode == "RGBA"
    assert calm.getpixel((0, 0))[3] == 0 and calm.getpixel((27, 30))[:3] == (252, 251, 247)
    assert calm.tobytes() != alert.tobytes()


def test_automatic_start_keeps_its_registry_name():
    assert tray.RUN_NAME == "MonitorProcessi"  # another name would leave the old entry behind


@pytest.mark.parametrize("count, text", [(0, "no critical errors"), (1, "1 critical event since"), (2, "2 critical events since")])
def test_status_text(count, text):
    sentinel = type("S", (), {"summary": lambda self: {"ok": True, "error": "", "since_boot": count}})()
    assert text in tray.Tray(None, sentinel, None)._status_text()


def test_exit_happens_even_if_the_icon_cannot_be_removed(monkeypatch):
    icon, events = Icon(), []
    monkeypatch.setattr(icon, "stop", lambda: 1 / 0)
    t = tray.Tray(None, None, lambda: events.append("exit"))
    t.icon = icon
    t._exit(pause=lambda _s: None)
    assert events == ["exit"]


def test_menu_and_status_follow_the_language(monkeypatch):
    sentinel = type("S", (), {"summary": lambda self: {"ok": True, "error": "", "since_boot": 2}})()
    t = tray.Tray(None, sentinel, None)
    t.refresh()  # no icon yet: nothing to draw
    monkeypatch.setattr(tray.language, "_current", "it")
    assert t._status_text() == "Salute: 2 eventi critici dall'avvio"
