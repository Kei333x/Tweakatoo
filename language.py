"""Language of the interface.

The program works, keeps its caches and writes the Journal in English. Texts are translated only on their way out: the answers
of the API, the page, the notification area icon and the Windows dialogs. Changing language therefore translates past
entries too, and a missing translation shows up in English instead of failing.

languages\\<code>.json holds "server" (texts of the Python modules) and "page" (texts of index.html): English text -> translation.
{0}, {1}... stand for what is known only at run time; {0~} in a translation means that the value is a text to translate too.
tests\\test_language.py checks that no text is missing.
"""
import json
import os
import re
import sys

import journal
import paths

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(paths.DATA, "language.json")
LANGUAGES = {"en": "English", "it": "Italiano"}
MAX_LENGTH, MAX_CACHE, MAX_DEPTH = 1500, 20000, 5

# Fields that are not texts of the program: names, paths, and identifiers that the page compares
RAW = {"id", "uid", "uri", "kind", "state", "status", "mode", "step", "category", "group", "groups", "closable", "signature", "scope", "name",
       "exe", "path", "paths", "dir", "cwd", "cmdline", "command", "user", "company", "product", "version", "file_desc", "windows", "services",
       "parent_name", "gpu_engine", "gpu_names", "iface", "ip", "provider", "drives", "apps", "candidates", "reports", "before", "after", "undo",
       "status_file", "key", "params"}
_HOLE = re.compile(r"\{(\d+)(~?)\}")
_JOINTS = ("\n", " · ", "; ")
_NUMBER = re.compile(r"\d+\.\d+")
_UNIT = re.compile(r" ?(?:[KMGT]?B|GHz|MHz|ms|s|h|%)(?!\w)")


def _values(text, literals, whole):
    """The values between the fixed parts of a text, or None if the text is a different one. Each part is searched once from
    left to right, so the time stays proportional to the length: the text can come from other programs (window titles)."""
    first, last = literals[0], literals[-1]
    if not text.startswith(first) or not text.endswith(last):
        return None
    position, end, values = len(first), len(text) - len(last), []
    for literal in literals[1:-1]:
        found = text.find(literal, position + 1, end)
        if found < 0:
            return None
        values.append(text[position:found])
        position = found + len(literal)
    if position >= end:
        return None
    values.append(text[position:end])
    # A value that is not a text of ours cannot swallow the text that follows it
    return None if any(j in v for v, w in zip(values, whole) if not w for j in _JOINTS) else values


class Catalog:
    def __init__(self, texts):
        self.exact, self.patterns, self.cache = {}, {}, {}
        for source, target in texts.items():
            if not _HOLE.search(source):
                self.exact[source] = target
                continue
            nested = {h[1] for h in _HOLE.finditer(target) if h[2]}
            parts = _HOLE.split(source)  # text, number, "", text, number, "", ... text
            literals = parts[::3]
            first = parts[0].split(" ", 1)[0] if " " in parts[0] else ""
            self.patterns.setdefault(first, []).append((sum(map(len, literals)), literals, [n in nested for n in parts[1::3]], target))
        for group in self.patterns.values():
            group.sort(key=lambda p: -p[0])  # the most specific first

    def tr(self, text, depth=0):
        if text in self.exact:
            return self.exact[text]
        if depth > MAX_DEPTH or len(text) > MAX_LENGTH:
            return text
        if depth:
            return self._find(text, depth)
        found = self.cache.get(text)
        if found is None:
            if len(self.cache) >= MAX_CACHE:
                self.cache.clear()
            found = self.cache[text] = self._find(text, 0)
        return found

    def _find(self, text, depth):
        for _, literals, whole, target in self.patterns.get(text.split(" ", 1)[0], []) + self.patterns.get("", []):
            values = _values(text, literals, whole)
            if values:
                return self._fill(target, values, depth)
        for joint in _JOINTS:  # several texts in a row
            if joint in text:
                return joint.join(self.tr(p, depth + 1) for p in text.split(joint))
        parts = text.split(", ")  # a comma is common in names too: only if everything is known
        return ", ".join(self.exact[p] for p in parts) if all(p in self.exact for p in parts) else text

    def _fill(self, target, values, depth):
        def value(hole):
            v = values[int(hole[1])]
            if hole[2]:
                return self.tr(v, depth + 1)
            # Only a measure gets the decimal comma: names and versions stay as they are
            return v.replace(".", ",") if _NUMBER.fullmatch(v) and _UNIT.match(target, hole.end()) else v
        return _HOLE.sub(value, target)


def _load():
    files = {}
    for code in LANGUAGES:
        if code != "en":
            try:
                with open(os.path.join(HERE, "languages", f"{code}.json"), encoding="utf-8") as f:
                    texts = json.load(f)
                files[code] = {"server": dict(texts["server"]), "page": dict(texts["page"])}
            except (OSError, ValueError, TypeError, KeyError) as e:
                print("Language not available:", code, repr(e), file=sys.stderr)  # the program works in English
    return files


# Read once, like the page: a file modified while the monitor runs has no effect
_files = _load()
_catalogs = {code: Catalog(texts["server"]) for code, texts in _files.items()}


def _saved():
    try:
        with open(FILE, encoding="utf-8") as f:
            code = json.load(f)["language"]
        return code if code in _files else "en"
    except (OSError, ValueError, TypeError, KeyError):
        return "en"


_current = _saved()


def available():
    return ["en", *_files]


def current():
    return _current


def choose(code):
    """Raises OSError if the choice cannot be saved: the language stays the one in use."""
    global _current
    journal.write_json(FILE, {"language": code})
    _current = code


def tr(text):
    catalog = _catalogs.get(_current)
    return catalog.tr(text) if catalog else text


def translate(value):
    """A copy of an answer of the API with its texts translated."""
    if _current == "en":
        return value
    if isinstance(value, str):
        return tr(value)
    if isinstance(value, (list, tuple)):
        return [translate(v) for v in value]
    if isinstance(value, dict):
        if value.get("kind") == "note":  # written by the user
            return value
        return {k: v if k in RAW and not isinstance(v, dict) else translate(v) for k, v in value.items()}
    return value


def page_texts():
    """Texts of the page as JavaScript, or null in English."""
    if _current == "en":
        return "null"
    return json.dumps(_files[_current]["page"], ensure_ascii=False).replace("<", "\\u003c")
