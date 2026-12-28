import os
import re

import build_app
import monitor

ROOT = os.path.dirname(os.path.abspath(build_app.__file__))


def installer():
    with open(os.path.join(ROOT, "installer", "installer.nsi"), encoding="utf-8-sig") as f:
        return f.read()


def test_version_is_the_one_of_the_program():
    assert build_app.program_version() == monitor.__version__


def test_notices_contain_every_license_text():
    text = build_app.notices()
    for name in build_app.LIBRARIES:
        assert re.search(rf"^{name} \d", text, re.M)
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text and "PYTHON SOFTWARE FOUNDATION LICENSE" in text


def test_given_nsis_path_that_does_not_exist_is_not_replaced(tmp_path):
    assert build_app.find_makensis(str(tmp_path / "makensis.exe")) is None


def test_installer_texts_exist_in_both_languages():
    found = re.findall(r"^LangString (\w+) \$\{LANG_(\w+)\}", installer(), re.M)
    names = {n for n, _ in found}
    assert {(n, lang) for n in names for lang in ("ENGLISH", "ITALIAN")} == set(found)


def test_installer_only_uses_the_protected_folder():
    code = installer()
    assert "MUI_PAGE_DIRECTORY" not in code and code.count("!insertmacro COMMON") == 2


def test_uninstaller_never_deletes_the_data_of_the_user():
    code = installer()[installer().index("Section Uninstall"):]
    assert "LOCALAPPDATA" not in code and re.findall(r"RMDir /r (.+)", code) == ['"$INSTDIR\\_internal"']


def test_uninstaller_recognizes_the_automatic_start_written_by_the_program(monkeypatch):
    import paths
    import sys
    import tray
    monkeypatch.setattr(paths, "PACKAGED", True)
    monkeypatch.setattr(sys, "executable", r"$INSTDIR\Tweakatoo.exe")
    assert f"$0 == '{tray.autostart_command()}'" in installer() and f'"{tray.RUN_NAME}"' in installer()


def test_uninstaller_removes_every_shortcut_the_installer_creates():
    code = installer()
    removed = set(re.findall(r'Delete "(\$(?:DESKTOP|SMPROGRAMS)\\[^"]+)"', code))
    names = dict(re.findall(r'LangString ADMINLINK \$\{LANG_(\w+)\} "([^"]+)"', code))
    created = set()
    for link in re.findall(r'CreateShortcut "([^"]+)"', code):
        created |= {link.replace("$(ADMINLINK)", n) for n in names.values()}
    assert created == removed and r"$DESKTOP\Tweakatoo.lnk" in created
