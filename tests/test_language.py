"""Every text of the program must have a translation. The texts are found in the source: nothing has to be marked by hand,
except the texts of the page's script, written as tt`...`."""
import ast
import html.parser
import itertools
import json
import os
import re
import time

import pytest

import audit
import cleanup
import language

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = ["actions", "audit", "bench", "bigfiles", "cleanup", "context", "gamemode", "gpu", "health", "journal", "knowledge",
           "monitor", "network", "runner", "tray", "winsafe"]
TRANSLATIONS = [c for c in language.LANGUAGES if c != "en"]
HOLE = "\0"

# Found by the search below, but never shown to the user
NOT_SHOWN = re.compile(r"""[$\\]|://|--|=\"|'none'|charset|HKLM|HKCU|^[\w\ .-]+\.exe$|TEXTS=|^[-<#/&^.%]|^\[|^[a-z_]+$
    |^(advanced\ micro|system\ volume\ information|system\ idle\ process|memory\ compression|secure\ system|Program\ Manager|elevated\ process
      |System\ Idle\ Process|Package\ Cache.*|Program\ Files|Process\ not\ read:|Request\ error:|Icon\ not\ available:|Collection\ error:
      |pid\ ppid.*|"\{0\}"\ /select,.*)$""", re.X)
# Shown although they look like code
SHOWN = re.compile(r"\.wslconfig|wsl --shutdown|WINDOWS\.~BT|\$Windows|^\.NET|System32: this|kept in data")


def source(name):
    with open(os.path.join(ROOT, name), encoding="utf-8-sig") as f:
        return f.read()


def variants(node):
    """All the texts an expression can produce; HOLE is what is known only at run time."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else [HOLE]
    if isinstance(node, ast.JoinedStr):
        return ["".join(p) for p in itertools.product(*map(variants, node.values))]
    if isinstance(node, ast.FormattedValue):
        return variants(node.value) if isinstance(node.value, (ast.IfExp, ast.JoinedStr, ast.BoolOp)) and not node.format_spec else [HOLE]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [a + b for a in variants(node.left) for b in variants(node.right)]
    if isinstance(node, ast.IfExp):
        return variants(node.body) + variants(node.orelse)
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        return [v for n in node.values for v in variants(n)]
    return [HOLE]


def numbered(text):
    count = itertools.count()
    return re.sub(HOLE + "+", lambda m: "{%d}" % next(count), text)


TEXT_NODES = (ast.Constant, ast.JoinedStr, ast.BinOp, ast.IfExp, ast.BoolOp)


def python_texts(code):
    tree = ast.parse(code)
    tree.body = [n for n in tree.body if not (isinstance(n, ast.If) and "__main__" in ast.unparse(n.test))]
    out = []

    def visit(node, inside=False):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            return  # docstring
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "print":
            return  # terminal and error log: English
        if isinstance(node, TEXT_NODES) and not inside:
            out.extend(variants(node))
        joined = isinstance(node, (*TEXT_NODES, ast.FormattedValue))
        for child in ast.iter_child_nodes(node):
            test = isinstance(node, ast.IfExp) and child is node.test
            visit(child, joined and not test and isinstance(child, (*TEXT_NODES, ast.FormattedValue)))

    visit(tree)
    return {numbered(t) for t in out}


def powershell_texts(script):
    """Messages of the PowerShell code inside the Python modules."""
    out = set()
    for m in re.finditer(r"(?:throw|msg \+?=|msg = \()\s*\(?(\"(?:[^\"`]|`.)*\"|'[^']*')", script):
        text = m[1][1:-1]
        if m[1][0] == '"':
            text = re.sub(r"\$\((?:[^()]|\([^()]*\))*\)|\$\{?[\w.]+\}?(?:\.\w+)*", HOLE, text)
        out.add(numbered(re.sub(rf"{HOLE}[ \\]+(?={HOLE})", "", text)))
    return {t for t in out if re.search("[a-z]{3}", t)}


def is_text(text):
    words = re.sub(r"\{\d+\}", "", text)
    several = " " in words.strip() or re.search(r"^[A-Za-z]{2,}:? \{|\} [a-z]{2,}$", text)
    return bool(re.search(r"[A-Za-z]{2}", words) and several) and (not NOT_SHOWN.search(text) or bool(SHOWN.search(text))) and "\n$" not in text


def server_texts():
    out = {}
    for name in MODULES:
        code = source(name + ".py")
        for text in python_texts(code):
            if "\n" in text and re.search(r"\$|\bthrow\b", text) or "throw" in text or "$r.msg" in text:
                for t in powershell_texts(text):
                    out.setdefault(t, name)
            elif is_text(text):
                out.setdefault(text.strip(" ·\n"), name)
    return out


def page_texts(page):
    """Texts of the markup, texts of the script written as tt`...`, and the other strings of the script."""
    markup, script = page.split("<script>", 1)
    static, marked, strings = [], [], []

    class Markup(html.parser.HTMLParser):
        code = False

        def handle_starttag(self, tag, attrs):
            self.code = tag in ("style", "title")
            static.extend(v for k, v in attrs if k in ("title", "placeholder", "aria-label") and v)

        def handle_endtag(self, tag):
            self.code = False

        def handle_data(self, data):
            if not self.code and re.search("[A-Za-z]{2}", data):
                static.append(" ".join(data.split()))

    Markup().feed(markup)
    js = script.split("</script>")[0] + "}"

    def template(i):
        parts = [""]
        while js[i] != "`":
            if js[i] == "\\":
                parts[-1] += js[i + 1]
                i += 2
            elif js.startswith("${", i):
                i = code(i + 2)
                parts.append("")
            else:
                parts[-1] += js[i]
                i += 1
        return HOLE.join(parts), i + 1

    def code(i):
        depth = 0
        while js[i] != "}" or depth:
            if js.startswith("tt`", i) and not js[i - 1].isalnum():
                text, i = template(i + 3)
                count = itertools.count()
                marked.append(re.sub(HOLE, lambda m: "{%d}" % next(count), text))
            elif js[i] == "`":
                text, i = template(i + 1)
                strings.append(text)
            elif js[i] in "\"'":
                end = i + 1
                while js[end] != js[i]:
                    end += 2 if js[end] == "\\" else 1
                strings.append(js[i + 1:end])
                i = end + 1
            elif js.startswith("//", i):
                i = js.index("\n", i)
            elif js[i] == "/" and re.search(r"[=(,:!&|?]\s*$|return $", js[max(0, i - 8):i]):  # regular expression
                m = re.compile(r"/(?:\\.|\[(?:\\.|[^\]])*\]|[^/\\])+/").match(js, i)
                i = m.end()
            else:
                depth += (js[i] == "{") - (js[i] == "}")
                i += 1
        return i + 1

    code(0)
    return set(static), set(marked), strings


STATIC, MARKED, STRINGS = page_texts(source("index.html"))
# Values that the server sends in English because the page compares them, and that the page translates when it shows them
IDENTIFIERS = {"All", "App", "System", "Service", "Security", "Driver", "Development", "Other", "memory", "disk", "network", *audit.GROUPS,
               *(t["group"] for t in cleanup.TARGETS)}


def holes(text):
    return sorted(re.findall(r"\{(\d+)~?\}", text))


@pytest.fixture
def italian(monkeypatch, tmp_path):
    monkeypatch.setattr(language, "_current", "it")
    monkeypatch.setattr(language, "FILE", str(tmp_path / "language.json"))


@pytest.mark.parametrize("code", TRANSLATIONS)
def test_every_text_of_the_server_is_translated(code):
    missing = {t: m for t, m in server_texts().items() if t not in language._files[code]["server"]}
    assert not missing


@pytest.mark.parametrize("code", TRANSLATIONS)
def test_page_catalog_has_exactly_the_texts_of_the_page(code):
    assert set(language._files[code]["page"]) == STATIC | MARKED | IDENTIFIERS


@pytest.mark.parametrize("code", TRANSLATIONS)
@pytest.mark.parametrize("part", ["server", "page"])
def test_translations_keep_placeholders_and_tags(code, part):
    tags = re.compile(r"</?\w+[^>]*>")
    wrong = [k for k, v in language._files[code][part].items()
             if holes(k) != holes(v) or sorted(tags.findall(k)) != sorted(tags.findall(v)) or not v.strip()]
    assert not wrong


@pytest.mark.parametrize("code", TRANSLATIONS)
def test_page_translations_bring_no_code_into_the_page(code):
    assert not [v for v in language._files[code]["page"].values() if re.search(r"<(?!/?b>)", v)]


def test_script_has_no_text_outside_the_marker():
    loose = [s for s in STRINGS if re.search(r">[^<\0]*[A-Za-z]{4,}[^<\0]*(?:<|$)", s) and "Google" not in s and "</style>" not in s
             or re.fullmatch(r"[A-Z][a-z]+(?: [\w’',-]+)+[.…?:]?", s)]
    assert loose == ["Docker Desktop"]


def test_english_changes_nothing(monkeypatch):
    monkeypatch.setattr(language, "_current", "en")
    answer = {"title": "Startup", "n": (1, None)}
    assert language.translate(answer) is answer
    assert language.page_texts() == "null"


def test_translate_leaves_names_and_notes_alone(italian):
    answer = {"name": "Startup", "category": "System", "note": "Internal error.", "n": 3,
              "entries": [{"kind": "note", "title": "Startup"}, {"kind": "action", "title": "Internal error."}]}
    assert language.translate(answer) == {"name": "Startup", "category": "System", "note": "Errore interno.", "n": 3,
                                          "entries": [{"kind": "note", "title": "Startup"}, {"kind": "action", "title": "Errore interno."}]}


@pytest.mark.parametrize("text, expected", [
    ("Startup type changed, but the service did not stop: access", "Tipo di avvio cambiato, ma il servizio non si è fermato: access"),
    ("RAM freed 1.2 GB · a.exe: closed", "RAM liberata 1,2 GB · a.exe: chiuso"),
    ("Internal error.\nStarted by a.exe", "Errore interno.\nStarted by a.exe"),
    ("Something nobody wrote", "Something nobody wrote"),
    ("Startup, unknown.exe", "Startup, unknown.exe"),
])
def test_tr_composed_texts(italian, text, expected):
    assert language.tr(text) == expected


def test_tr_long_text_is_not_searched(italian):
    text = "Internal error. " + "x" * language.MAX_LENGTH
    assert language.tr(text) == text


def test_choose_is_saved_and_read_back(italian):
    language.choose("en")
    assert language.current() == "en"
    language.choose("it")
    assert (language.current(), language._saved()) == ("it", "it")


def test_choose_not_saved_keeps_the_language(italian, monkeypatch):
    def fail(*a):
        raise OSError("disk full")
    monkeypatch.setattr(language.journal, "write_json", fail)
    with pytest.raises(OSError):
        language.choose("en")
    assert language.current() == "it"


@pytest.mark.parametrize("content", [None, "", "[]", "{}", '{"language": "xx"}', '{"language": ["it"]}', '{"language": "it"'])
def test_damaged_choice_means_english(italian, content):
    if content is not None:
        with open(language.FILE, "w", encoding="utf-8") as f:
            f.write(content)
    assert language._saved() == "en"


def test_page_texts_cannot_close_the_script(italian, monkeypatch):
    monkeypatch.setattr(language, "_files", {"it": {"page": {"a": "</script><b>"}}})
    assert "<" not in language.page_texts()
    assert json.loads(language.page_texts()) == {"a": "</script><b>"}


@pytest.mark.parametrize("text", [
    "Open window: “" + " (1) responds in 2 ms versus 3 ms for the current DNS. The gain of 4 ms" * 20 + " · x”",
    "Open window: “x · " + "on: " * 340 + "y · z”",
    "; ".join(["a"] * 490),
    " · ".join(["{0} ({1})"] * 120),
])
def test_tr_hostile_text_is_quick_and_harmless(italian, text):
    catalog = language.Catalog(language._files["it"]["server"])
    start = time.perf_counter()
    assert isinstance(catalog.tr(text), str)
    assert time.perf_counter() - start < 0.5


@pytest.mark.parametrize("text, expected", [
    ("End process tool 1.5 MB.exe (PID 12)", "tool 1.5 MB.exe"), ("Cleanup: Backup 2.5 GB.zip", "Backup 2.5 GB.zip"),
    ("Disabled at startup: Tool 1.5 GHz", "Tool 1.5 GHz"), ("Disabled at startup: 1.5", "1.5"),
])
def test_tr_leaves_numbers_in_names_alone(italian, text, expected):
    assert expected in language.tr(text)


def test_missing_or_damaged_file_leaves_english(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(language, "HERE", str(tmp_path))
    assert language._load() == {}
    (tmp_path / "languages").mkdir()
    for content in ("", "[]", '{"server": {}}'):
        (tmp_path / "languages" / "it.json").write_text(content, encoding="utf-8")
        assert language._load() == {}
    monkeypatch.setattr(language, "_files", {})
    assert language.available() == ["en"]


def test_leftover_folders_are_translated(italian):
    item = language.translate({"name": "Previous Windows installation", "title": "Previous Windows installation"})
    assert item == {"name": "Previous Windows installation", "title": "Installazione precedente di Windows"}
