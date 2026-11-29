#!/usr/bin/env python3
"""Check the interface translations against the English text in the app.

The English text is the key (see analyzer/js/i18n.js). This script collects
every marked string from visualizer.html and analyzer/js/*.js, then compares
each analyzer/i18n/<lang>.json with that list. Standard library only.

    python tools/i18n_check.py               # summary for every language
    python tools/i18n_check.py --lang de     # list what German is missing
    python tools/i18n_check.py --lang de --write-missing
                                             # add missing keys to de.json as ""

A missing translation is not an error (the UI shows English), so this report
never fails. What fails a test is a broken translation: a placeholder that is
not in the English text, or a plural entry without an "other" form.

untranslated_text() estimates the English left in the UI that is not marked
for translation yet. tools/quality_ratchet.py counts it so it can only go down.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANALYZER = ROOT / "analyzer"
HTML_FILE = ANALYZER / "visualizer.html"
JS_DIR = ANALYZER / "js"
I18N_DIR = ANALYZER / "i18n"

PLACEHOLDER = re.compile(r"\{(\w+)\}")
# Markup a translation must keep exactly (some strings carry <b>, <br />, <kbd>).
TAG = re.compile(r"</?[a-z][^>]*>")
_STR = r"""'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\$]|\\.)*)`"""
# T('…') but not foo.T('…'); T.n(count, '…', '…').
T_CALL = re.compile(r"(?<![\w.$])T\(\s*(?:" + _STR + r")")
T_PLURAL = re.compile(r"(?<![\w.$])T\.n\([^,()]*(?:\([^()]*\))?[^,()]*,\s*(?:" + _STR + r")\s*,\s*(?:" + _STR + r")")
# Markup inside JS template strings: <span data-i18n>Text</span>.
JS_MARKUP = re.compile(r"data-i18n(?=[\s>])[^<>]*>([^<>${}]+)<")
JS_RICH = re.compile(r"<([a-z]+) data-i18n-rich[^<>]*>(.*?)</\1>")
LETTERS = re.compile(r"[A-Za-z]{2,}")
TRANSLATABLE_ATTRS = ("title", "aria-label", "placeholder", "data-tip", "alt")
# JS that puts a literal English string straight into the UI.
JS_UNMARKED = [
    re.compile(r"\.(?:textContent|innerText|title|placeholder)\s*=\s*(['\"`])[^'\"`]*[A-Za-z]{2,}"),
    re.compile(r"setAttribute\(\s*['\"](?:title|aria-label|placeholder)['\"]\s*,\s*(['\"`])[^'\"`]*[A-Za-z]{2,}"),
    re.compile(r"showToast\(\s*(['\"`])[^'\"`]*[A-Za-z]{2,}"),
]


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}


def _unescape(s: str) -> str:
    """Undo JS string escapes so a key matches the runtime string."""
    def one(m):
        c = m.group(1)
        if c == "u":
            return chr(int(m.group(2), 16))
        return _ESCAPES.get(c, c)
    return re.sub(r"\\(u)([0-9a-fA-F]{4})|\\(.)", lambda m: one(m) if m.group(1) else _ESCAPES.get(m.group(3), m.group(3)), s)


def _first(groups) -> str:
    return next((g for g in groups if g is not None), "")


class _MarkupScan(HTMLParser):
    """Collects marked keys and counts unmarked text in one pass over the HTML.

    Mirrors js/i18n.js: ``data-i18n="Key"`` is one key; a bare ``data-i18n``
    makes each of the element's own text runs a key.
    """

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.keys: set[str] = set()
        self.unmarked = 0
        self.unmarked_at: list[tuple[int, str]] = []
        self._stack: list[str | None] = []   # per open element: None, "" (bare) or the key
        self._skip = 0                         # depth inside <script>/<style>
        self._rich: list | None = None         # [depth, parts] while inside data-i18n-rich

    def _unmarked(self, text: str) -> None:
        self.unmarked += 1
        self.unmarked_at.append((self.getpos()[0], text.strip()[:60]))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "title"):
            self._skip += 1
            return
        marked_attrs = set((a.get("data-i18n-attr") or "").split())
        for name in TRANSLATABLE_ATTRS:
            val = a.get(name)
            if val and LETTERS.search(val):
                if name in marked_attrs:
                    self.keys.add(val.strip())
                else:
                    self._unmarked(f"{name}={val}")
        if self._rich is not None:
            if self._rich[0] == 1:
                self._rich[1].append("<br>" if tag == "br" else f"<{tag}>")
            if tag not in self.VOID:
                self._rich[0] += 1
            return
        if "data-i18n-rich" in a and tag not in self.VOID:
            self._rich = [1, []]
            return
        if tag in self.VOID:
            return
        mark = (a["data-i18n"] or "") if "data-i18n" in a else None
        if mark:
            self.keys.add(mark)
        self._stack.append(mark or ("" if mark == "" else None))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID and tag not in ("script", "style") and self._stack:
            self._stack.pop()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self._skip = max(0, self._skip - 1)
            return
        if self._rich is not None:
            if tag in self.VOID:
                return
            self._rich[0] -= 1
            if self._rich[0] == 1:
                self._rich[1].append(f"</{tag}>")
            elif self._rich[0] == 0:
                self.keys.add(re.sub(r"\s+", " ", "".join(self._rich[1])).strip())
                self._rich = None
            return
        if tag not in self.VOID and self._stack:
            self._stack.pop()

    def handle_data(self, data):
        if self._rich is not None:
            self._rich[1].append(data)
            return
        if self._skip or not LETTERS.search(data):
            return
        mark = self._stack[-1] if self._stack else None
        if mark == "":
            self.keys.add(re.sub(r"\s+", " ", data).strip())
        elif mark is None:
            self._unmarked(data)


def _scan_html(path: Path = HTML_FILE) -> _MarkupScan:
    scan = _MarkupScan()
    scan.feed(path.read_text(encoding="utf-8"))
    return scan


def js_keys(text: str) -> set[str]:
    """Keys used by T() / T.n() calls and data-i18n markup in one JS source."""
    keys = {_unescape(_first(m.groups())) for m in T_CALL.finditer(text)}
    for m in T_PLURAL.finditer(text):
        g = m.groups()
        keys.add(_unescape(_first(g[3:6])))   # the "other" form is the key
    keys.update(html.unescape(re.sub(r"\s+", " ", m.group(1)).strip()) for m in JS_MARKUP.finditer(text))
    keys.update(rich_key(m.group(2)) for m in JS_RICH.finditer(text))
    return {k for k in keys if k}


def rich_key(inner_html: str) -> str:
    """The key js/i18n.js builds for a data-i18n-rich element: children as bare tags."""
    s = re.sub(r"<br\s*/?>", "<br>", inner_html)
    s = re.sub(r"<([a-z]+)\s[^>]*>", r"<\1>", s)
    return html.unescape(re.sub(r"\s+", " ", s)).strip()


def used_keys() -> set[str]:
    """Every English string the UI marks for translation."""
    keys = set(_scan_html().keys)
    for p in sorted(JS_DIR.glob("*.js")):
        if p.name == "i18n.js":
            continue
        keys |= js_keys(p.read_text(encoding="utf-8"))
    return keys


def untranslated_text() -> int:
    """Estimated count of English UI strings not yet marked for translation."""
    n = _scan_html().unmarked
    for p in sorted(JS_DIR.glob("*.js")):
        if p.name == "i18n.js":
            continue
        text = p.read_text(encoding="utf-8")
        n += sum(len(rx.findall(text)) for rx in JS_UNMARKED)
    return n


def load_language(code: str) -> dict:
    data = json.loads((I18N_DIR / f"{code}.json").read_text(encoding="utf-8"))
    return data.get("strings", {}) if isinstance(data, dict) else {}


def shipped_languages() -> list[str]:
    return sorted(p.stem for p in I18N_DIR.glob("*.json"))


def problems(key: str, value) -> list[str]:
    """Ways a translation of ``key`` is broken (empty values are just missing)."""
    want = set(PLACEHOLDER.findall(key))
    out = []
    forms = value if isinstance(value, dict) else {"": value}
    if isinstance(value, dict) and "other" not in value:
        out.append("plural entry has no 'other' form")
    for form, text in forms.items():
        if not isinstance(text, str):
            out.append(f"form {form!r} is not text")
            continue
        extra = set(PLACEHOLDER.findall(text)) - want - {"n"}
        if text and extra:
            out.append(f"unknown placeholder {sorted(extra)} in {form or 'text'}")
        if text and sorted(TAG.findall(text)) != sorted(TAG.findall(key)):
            out.append(f"markup differs from the English in {form or 'text'}")
    return out


def report(code: str, keys: set[str]) -> dict:
    strings = load_language(code)
    filled = {k for k, v in strings.items() if v}
    broken = {k: p for k, v in strings.items() if (p := problems(k, v))}
    return {
        "missing": sorted(keys - filled),
        "unused": sorted(set(strings) - keys),
        "broken": broken,
        "done": len(keys & filled),
        "total": len(keys),
    }


def _write_missing(code: str, missing: list[str]) -> None:
    path = I18N_DIR / f"{code}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    strings = data.setdefault("strings", {})
    for k in missing:
        strings.setdefault(k, "")
    data["strings"] = dict(sorted(strings.items(), key=lambda kv: kv[0].lower()))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lang", help="show details for one language")
    ap.add_argument("--write-missing", action="store_true",
                    help="add the language's missing keys as empty strings")
    args = ap.parse_args(argv)
    keys = used_keys()
    print(f"{len(keys)} marked strings; about {untranslated_text()} English strings not marked yet")
    for code in ([args.lang] if args.lang else shipped_languages()):
        r = report(code, keys)
        print(f"{code}: {r['done']}/{r['total']} translated, {len(r['missing'])} missing, "
              f"{len(r['unused'])} unused, {len(r['broken'])} broken")
        if args.lang:
            for k in r["missing"]:
                print(f"  missing: {k}")
            for k in r["unused"]:
                print(f"  unused:  {k}")
            for k, p in r["broken"].items():
                print(f"  broken:  {k}: {'; '.join(p)}")
            if args.write_missing:
                _write_missing(code, r["missing"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
