import ctypes

import pytest

import icons
from winsafe import EXPLORER


def test_failed_bitmap_releases_the_drawing_context(monkeypatch):
    released = []

    class Gdi:
        CreateCompatibleDC = staticmethod(lambda dc: 7)
        CreateDIBSection = staticmethod(lambda *a: None)
        SelectObject = staticmethod(lambda *a: None)
        DeleteObject = staticmethod(lambda *a: None)
        DeleteDC = staticmethod(released.append)
    monkeypatch.setattr(icons, "_gdi32", Gdi)
    monkeypatch.setattr(ctypes, "memset", lambda *a: pytest.fail("wrote to a bitmap that does not exist"))
    with pytest.raises(OSError):
        icons._render(1, 32, icons.DI_NORMAL)
    assert released == [7]


def test_icon_of_a_windows_program_is_a_png():
    assert icons.extract_png(EXPLORER).startswith(b"\x89PNG")
