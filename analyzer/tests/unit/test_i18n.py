"""Translations: bird-name data, the language settings, the start URL, the
translation engine (js/i18n.js, run under Node) and tools/i18n_check.py.

The bird-name converter tests are adapted from the outside contribution in
PR #230 (spin7ion), which this feature builds on.
"""
from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import settings_utils
import ui_language
from kestrel_analyzer import bird_names

ANALYZER_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = ANALYZER_DIR.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import i18n_check  # noqa: E402

pytestmark = pytest.mark.unit
NODE = shutil.which("node")


def _read_gz(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


# ── Converter (tools/build_bird_names_i18n.py) ──────────────────────────────

def _write_catalog(tmp_path: Path) -> Path:
    catalog = tmp_path / "birds_global.csv"
    catalog.write_text(
        "canonical_common_name,scientific_name,family_sci,family_common,order,regions,alpha_4,aliases,is_model_species\n"
        "Sand Martin,Riparia riparia,Ripariidae,Swallow sp.,Passeriformes,PAL,,Bank Swallow,1\n"
        "Common Ostrich,Struthio camelus,Struthionidae,Ostrich sp.,Struthioniformes,AF,,,0\n",
        encoding="utf-8")
    return catalog


def _write_workbook(tmp_path: Path) -> Path:
    openpyxl = pytest.importorskip("openpyxl", reason="converter tests need openpyxl")
    wb_path = tmp_path / "multiling.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "List"
    ws.append(["seq", "Order", "Family", "IOC_15.2", "English", "German", "Russian", "Malayalam"])
    ws.append([1, "Passeriformes", "Ripariidae", "Riparia riparia", "Sand Martin",
               "Uferschwalbe", "Береговушка", "കരിങ്കോഴി"])
    # Unknown scientific name: the English-name fallback join must find it.
    ws.append([2, "Struthioniformes", "Struthionidae", "Struthio camelus XXX", "Common Ostrich",
               "Strauß", "Африканский страус", None])
    wb.save(wb_path)
    return wb_path


@pytest.fixture()
def build(tmp_path):
    bni = pytest.importorskip("build_bird_names_i18n")
    catalog, wb = _write_catalog(tmp_path), _write_workbook(tmp_path)
    out = tmp_path / "birds" / "names"

    def run(include=frozenset()):
        return out, bni.build(wb, out, catalog, min_coverage=0.75, include=set(include))
    return run


def test_converter_joins_on_scientific_name_and_aliases(build):
    out, _ = build()
    de = _read_gz(out / "de.json.gz")
    assert de["Sand Martin"] == "Uferschwalbe"
    assert de["Bank Swallow"] == "Uferschwalbe"    # AOS alias on older rows
    assert de["Common Ostrich"] == "Strauß"         # English-name fallback


def test_converter_coverage_threshold_and_include(build):
    out, index = build()
    assert not (out / "ml.json.gz").exists()        # 1 of 2 species < 75%
    assert "ml" not in [lang["code"] for lang in index["languages"]]
    out, _ = build(include={"ml"})
    ml = _read_gz(out / "ml.json.gz")
    assert ml == {"Bank Swallow": "കരിങ്കോഴി", "Sand Martin": "കരിങ്കോഴി"}


def test_converter_output_is_reproducible_and_removes_stale_files(build):
    out, _ = build()
    first = (out / "de.json.gz").read_bytes()
    (out / "xx.json.gz").write_bytes(b"")
    out, _ = build()
    assert (out / "de.json.gz").read_bytes() == first
    assert not (out / "xx.json.gz").exists()
    assert "IOC Multiling" in (out.parent / "NOTICES.md").read_text(encoding="utf-8")


# ── Loaders and bridge ──────────────────────────────────────────────────────

@pytest.fixture()
def names_dir(tmp_path):
    d = tmp_path / "names"
    d.mkdir()
    with gzip.open(d / "de.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"Sand Martin": "Uferschwalbe"}, f)
    (d / "index.json").write_text(json.dumps({"languages": [
        {"code": "de", "name_native": "Deutsch", "coverage": 0.5},
        {"code": "../x", "name_native": "bad"},
    ]}), encoding="utf-8")
    return d


def test_load_names(names_dir):
    assert bird_names.load_names("de", names_dir) == {"Sand Martin": "Uferschwalbe"}
    assert bird_names.load_names("fr", names_dir) == {}


@pytest.mark.parametrize("code", ["../de", "DE", "d", "", None, "de/../de"])
def test_invalid_codes_never_open_a_file(names_dir, code):
    assert bird_names.load_names(code, names_dir) == {}


def test_damaged_file_falls_back_to_english(names_dir):
    (names_dir / "fr.json.gz").write_bytes(b"not gzip")
    assert bird_names.load_names("fr", names_dir) == {}


def test_available_languages_skips_bad_codes(names_dir, tmp_path):
    assert [lang["code"] for lang in bird_names.available_languages(names_dir)] == ["de"]
    assert bird_names.available_languages(tmp_path) == []


def test_shipped_bird_names():
    codes = [lang["code"] for lang in bird_names.available_languages()]
    assert {"de", "fr", "es", "ru"} <= set(codes) and "en" not in codes
    assert bird_names.load_names("de")["Barn Swallow"] == "Rauchschwalbe"


def test_bridge_rejects_junk_codes():
    from bird_catalog_bridge import BirdCatalogBridgeMixin
    api = BirdCatalogBridgeMixin()
    res = api.get_bird_name_translations("../../etc/passwd")
    assert res["success"] is False and res["map"] == {}
    assert api.get_bird_name_translations("de")["success"] is True


# ── Settings and start URL ──────────────────────────────────────────────────

@pytest.mark.parametrize("key,raw,want", [
    ("language", "de", "de"), ("language", "pt-pt", "pt-pt"), ("language", "auto", "auto"),
    ("language", "DE", "de"), ("language", "same", "auto"), ("language", "../x", "auto"),
    ("language", None, "auto"), ("language", 12, "auto"),
    ("bird_name_language", "same", "same"), ("bird_name_language", "en", "en"),
    ("bird_name_language", "auto", "same"), ("bird_name_language", "de-DE", "de-de"), ("bird_name_language", "<b>", "same"),
])
def test_language_settings_are_sanitized(key, raw, want):
    assert settings_utils._sanitize_settings_payload({key: raw})[key] == want


def test_language_settings_absent_stay_absent():
    out = settings_utils._sanitize_settings_payload({})
    assert "language" not in out and "bird_name_language" not in out


@pytest.mark.parametrize("settings,want", [
    ({}, "lang=auto&birds=same"),
    ({"language": "de", "bird_name_language": "en"}, "lang=de&birds=en"),
    ({"language": "x&y=1", "bird_name_language": "<b>"}, "lang=auto&birds=same"),
])
def test_language_query(settings, want):
    assert ui_language.language_query(settings) == want


# ── Engine (js/i18n.js) ─────────────────────────────────────────────────────

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const ctx = vm.createContext({ window: {}, URLSearchParams, URL, Intl, console });
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const T = ctx.window.T;
const de = T.create('de', JSON.parse(process.argv[2]));
const ru = T.create('ru', { '{n} photos': { one: '{n} фото', few: '{n} фото', many: '{n} фотографий', other: '{n} фото' } });
process.stdout.write(JSON.stringify({
  plain: de('Open folder'),
  missing: de('Not translated yet'),
  vars: de('{count} scenes in {name}', { count: 3, name: 'Moss' }),
  pluralOne: de.n(1, '{n} photo', '{n} photos'),
  pluralMany: de.n(1200, '{n} photo', '{n} photos'),
  ruMany: ru.n(5, '{n} photo', '{n} photos'),
  enOne: T.create('en', {}).n(1, '{n} photo', '{n} photos'),
  resolve: [
    T.resolveLanguage('auto', ['de-AT', 'en-US'], [{ code: 'en' }, { code: 'de' }]),
    T.resolveLanguage('auto', ['ja-JP'], [{ code: 'en' }, { code: 'de' }]),
    T.resolveLanguage('fr', [], [{ code: 'en' }, { code: 'de' }]),
    T.resolveLanguage('de', [], [{ code: 'en' }, { code: 'de' }]),
  ],
  default: T.lang,
  species: T.species('Barn Swallow'),
}));
"""


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_engine():
    dict_de = {
        "Open folder": "Ordner öffnen",
        "Not translated yet": "",
        "{count} scenes in {name}": "{count} Szenen in {name}",
        "{n} photos": {"one": "{n} Foto", "other": "{n} Fotos"},
    }
    out = subprocess.run([NODE, "-e", _HARNESS, str(ANALYZER_DIR / "js" / "i18n.js"), json.dumps(dict_de)],
                         capture_output=True, text=True, check=True, encoding="utf-8")
    got = json.loads(out.stdout)
    assert got["plain"] == "Ordner öffnen"
    assert got["missing"] == "Not translated yet"
    assert got["vars"] == "3 Szenen in Moss"
    assert got["pluralOne"] == "1 Foto"
    assert got["pluralMany"] == "1.200 Fotos"
    assert got["ruMany"] == "5 фотографий"
    assert got["enOne"] == "1 photo"
    assert got["resolve"] == ["de", "en", "en", "de"]
    assert got["default"] == "en"
    assert got["species"] == "Barn Swallow"     # no bird names loaded: English


# ── tools/i18n_check.py and the shipped language files ──────────────────────

def test_js_keys_finds_calls_plurals_and_markup():
    src = """
      el.textContent = T('Open folder');
      x.title = T("Say \\"hi\\"");
      label = T.n(rows.length, '{n} photo', '{n} photos');
      html = `<span data-i18n>Keep</span>`;
      foo.T('not a call'); setT('nor this');
    """
    assert i18n_check.js_keys(src) == {"Open folder", 'Say "hi"', "{n} photos", "Keep"}


@pytest.mark.parametrize("key,value,ok", [
    ("Open {name}", "Öffne {name}", True),
    ("Open {name}", "Öffne {nmae}", False),
    ("{n} photos", {"one": "{n} Foto", "other": "{n} Fotos"}, True),
    ("{n} photos", {"one": "{n} Foto"}, False),
    ("Open", "", True),
])
def test_problems(key, value, ok):
    assert (i18n_check.problems(key, value) == []) is ok


def test_shipped_language_files_have_no_broken_entries():
    keys = i18n_check.used_keys()
    for code in i18n_check.shipped_languages():
        assert i18n_check.report(code, keys)["broken"] == {}, code


def test_every_shipped_language_is_offered_in_the_menu():
    src = (ANALYZER_DIR / "js" / "i18n.js").read_text(encoding="utf-8")
    for code in i18n_check.shipped_languages():
        assert f"code: '{code}'" in src, f"{code}.json ships but is missing from LANGUAGES in i18n.js"
