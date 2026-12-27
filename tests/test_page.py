"""Checks that can be made on the text of index.html, without a browser."""
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
    PAGE = f.read()
SCRIPT = PAGE.split("<script>", 1)[1].split("</script>", 1)[0]


def _colors(block):
    return dict(re.findall(r"--([\w-]+):(#[0-9a-fA-F]{3,6})", block))


DARK = _colors(PAGE.split(":root{", 1)[1].split("}", 1)[0])
LIGHT = _colors(PAGE.split(":root[data-theme=light]{", 1)[1].split("}", 1)[0])


def _luminance(color):
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("text,background", [
    ("muted", "bg"), ("muted", "panel2"), ("accent", "accent-soft"), ("accent", "panel2"), ("ok", "bg"),
    ("warn", "panel"), ("bad", "panel2"), ("on", "accent"), ("on", "bad"), ("on", "warn"), ("on", "muted"),
    ("text", "accent-soft"), ("muted", "panel"), ("info", "panel2"), ("warn", "panel2"), ("ok", "panel2"),
])
def test_theme_colors_text_contrast_is_at_least_aa(theme, text, background):
    assert _contrast(theme[text], theme[background]) >= 4.5


def test_page_markup_has_no_inline_handlers():
    assert not re.search(r"<[a-zA-Z][^<>]*\son[a-z]+\s*=\s*[\"'$]", PAGE)


def test_page_resources_are_all_local():
    assert not re.search(r"(src\s*=|url\(|@import|<link)\s*[\"']?https?:", PAGE)


def test_script_calls_fetch_only_inside_api():
    assert len(re.findall(r"\bfetch\(", SCRIPT)) == 1
    assert "await fetch(" in SCRIPT.split("async function api(", 1)[1].split("\n}", 1)[0]


def test_saved_report_lists_are_normalised_before_use():
    for name in ("findings", "events", "kpis", "gpuLinks", "whea", "windbg"):
        assert f"asList(r.{name})" in SCRIPT
        assert f"(r.{name}||[])" not in SCRIPT


def test_report_links_have_their_scheme_checked():
    for value in ("f.url", "e.url"):
        assert "${safeUrl(%s)?" % value in SCRIPT


def test_dialog_is_native_and_starts_on_cancel():
    assert "bg.showModal()" in SCRIPT
    assert 'bg.querySelector(cancelLabel?"[data-r=\'0\']"' in SCRIPT


def test_tabs_have_roles_and_matching_panels():
    tabs = re.findall(r'id="tab-(\w+)" role="tab" aria-controls="view-(\w+)"', PAGE)
    assert len(tabs) == 6
    for tab, panel in tabs:
        assert tab == panel
        assert re.search(rf'id="view-{tab}"[^>]*role="tabpanel"', PAGE)


def test_table_headers_are_buttons():
    head = PAGE.split("<tbody id=\"rows\">", 1)[0].split('aria-label="Running processes"', 1)[1]
    assert len(re.findall(r'<th data-k="\w+"[^>]*><button', head)) == 9


def test_dark_theme_is_the_default_whatever_windows_uses():
    assert "prefers-color-scheme" not in PAGE
    assert _luminance(DARK["bg"]) < 0.05 < _luminance(LIGHT["bg"])
    assert set(DARK) == set(LIGHT)


def test_title_font_is_inside_the_page():
    assert re.findall(r"url\((?!#)([^,)]{0,30})", PAGE) == ["data:font/woff;base64"]


def test_suspicious_programs_stay_at_the_top_even_while_the_order_is_frozen():
    body = SCRIPT.split("function render(){", 1)[1].split("lastOrder = rows.map(keyOf)", 1)[0]
    assert body.rindex("b.warning-!!a.warning") > body.index("(hoverTable||keyboard)")


def test_bird_does_not_move_with_reduced_motion():
    for name in ("react(p, ms = 650) {", "look(x, y) {", "blink() {"):
        assert SCRIPT.split(name, 1)[1].lstrip().startswith("if (calm.matches")


def test_failed_check_up_and_unreadable_journal_have_their_own_headline():
    assert "The check-up failed" in SCRIPT and "The journal cannot be read" in SCRIPT


def test_page_has_one_script_block_so_it_gets_the_nonce():
    assert PAGE.count("<script") == 1


def test_page_respects_reduced_motion():
    assert "prefers-reduced-motion:reduce" in PAGE
