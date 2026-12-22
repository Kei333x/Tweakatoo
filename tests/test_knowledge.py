import knowledge


def _category(path):
    return next(c for fragment, c in knowledge.CATEGORY_BY_PATH if fragment in path)


def test_category_of_an_app_data_folder_named_windows_is_app():
    assert _category("c:/users/u/appdata/local/vendor/windows/tool.exe") == "App"


def test_category_of_windows_folders_is_unchanged():
    assert _category("c:/windows/system32/x.exe") == "System"
    assert _category("c:/windows/system32/drivers/x.sys") == "Driver"
    assert _category("c:/windows/explorer.exe") == "System"


def test_every_entry_is_named_like_a_process():
    bare = {"system", "system idle process", "registry", "memory compression", "secure system", "vmmem", "vmmemwsl"}

    assert not [k for k in knowledge.KNOWN if k != k.lower() or not (k.endswith(".exe") or k in bare)]
