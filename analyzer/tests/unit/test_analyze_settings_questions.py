"""Static wiring tests for the question-and-answer analysis settings column.

The critical settings block in the Analyze Folders dialog is phrased as
questions about the shoot. Each answer pair is the visible control for a
hidden checkbox (``#analyzeWildlife`` / ``#analyzeSpeciesDetection``) that
``event-wiring.js`` reads when Start is clicked.

The repo has no JS test runner, so these are source-level lints in the same
spirit as ``test_raw_warn_banner.py``. They catch the failure modes that would
silently analyze with the wrong scope: a renamed radio id, a dropped hidden
checkbox, or the mirror wiring being moved back behind the dialog-open path.

Behavioural coverage (mirroring in both directions, defaults, responsive
wrapping) was verified in a headless Chromium harness; see the PR description.
"""

from __future__ import annotations

import os
import re
import unittest
from html.parser import HTMLParser

import pytest

pytestmark = pytest.mark.unit

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_ANALYZER_DIR = os.path.dirname(os.path.dirname(_THIS_DIR))

# Radio id -> the hidden checkbox it mirrors onto.
ANSWER_MIRRORS = {
    "adlgSubjectScopeWildlife": "analyzeWildlife",
    "adlgSpeciesScopeYes": "analyzeSpeciesDetection",
}
# The "negative" half of each pair; present so the group has two answers.
ANSWER_ALTERNATES = ("adlgSubjectScopeBirds", "adlgSpeciesScopeNo")

QUESTIONS = (
    "What subjects does this shoot contain?",
    "Should Kestrel identify the bird species?",
)

# The Start handler in event-wiring.js reads these; they must survive the
# rephrasing or analysis silently runs with the wrong options.
START_HANDLER_IDS = ("analyzeWildlife", "analyzeSpeciesDetection", "adlgWildlifeModelMode")


def _read(*parts: str) -> str:
    with open(os.path.join(_ANALYZER_DIR, *parts), "r", encoding="utf-8") as f:
        return f.read()


def _options_by_select(html: str) -> dict:
    """Option attributes keyed by select id. Attribute order is not significant."""
    found: dict = {}
    open_id = {"id": None}

    class _Parser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            parsed = dict(attrs)
            if tag == "select":
                open_id["id"] = parsed.get("id")
                found.setdefault(open_id["id"], [])
            elif tag == "option" and open_id["id"] is not None:
                found[open_id["id"]].append(parsed)

        def handle_endtag(self, tag):
            if tag == "select":
                open_id["id"] = None

    _Parser().feed(html)
    return found


class TestQuestionMarkup(unittest.TestCase):
    def setUp(self):
        self.html = _read("visualizer.html")

    def test_questions_are_present(self):
        for q in QUESTIONS:
            with self.subTest(question=q):
                self.assertIn(q, self.html)

    def test_species_help_text_describes_the_world_list_and_region(self):
        # The NA-only CNN is gone: BioCLIP 2 names birds worldwide, geofenced by region.
        self.assertNotIn("only recognizes North American birds", self.html)
        self.assertIn("names each bird from the world's", self.html)
        self.assertIn("narrowed to the region below", self.html)

    def test_wildlife_help_does_not_claim_a_per_image_cost(self):
        """wildlife_enabled is a post-classification routing gate, not a model switch.

        Since pipeline 3.0 every MegaDetector animal box is segmented and
        embedded with BioCLIP *before* the bird/wildlife routing
        (``BioClipSpeciesClassifier.route``) decides whether a wildlife crop is
        kept. Turning it off skips no detector/SAM/BioCLIP inference -- it only
        discards non-bird crops, so the extra cost is the SigLIP + quality work
        on wildlife crops that would otherwise have been dropped, and it is zero
        on a shoot with no non-bird animals. Claiming a flat per-image
        cost tells users to disable it for a speedup they will not get.
        """
        help_texts = re.findall(r'class="adlg-help"[^>]*data-tip="([^"]*)"', self.html)
        wildlife_help = next((h for h in help_texts if "non-bird species" in h), None)
        self.assertIsNotNone(wildlife_help, "wildlife help text not found")
        self.assertNotIn("per image", wildlife_help.lower())
        self.assertIn("small impact on total processing time", wildlife_help)

    def test_every_answer_radio_exists(self):
        for rid in list(ANSWER_MIRRORS) + list(ANSWER_ALTERNATES):
            with self.subTest(radio=rid):
                self.assertRegex(self.html, rf'id="{rid}"')

    def test_answer_pairs_share_a_radio_group_name(self):
        for name, count in (("adlgSubjectScope", 2), ("adlgSpeciesScope", 2)):
            with self.subTest(group=name):
                self.assertEqual(len(re.findall(rf'name="{name}"', self.html)), count)

    def test_start_handler_ids_survive(self):
        for eid in START_HANDLER_IDS:
            with self.subTest(element=eid):
                self.assertRegex(self.html, rf'id="{eid}"')

    def test_mirrored_checkboxes_are_hidden_and_unfocusable(self):
        """A visible duplicate control would let the two drift apart."""
        for box in ANSWER_MIRRORS.values():
            with self.subTest(checkbox=box):
                tag = re.search(rf'<input id="{box}"[^>]*>', self.html)
                self.assertIsNotNone(tag, f"{box} input tag not found")
                self.assertIn('class="hidden"', tag.group(0))
                self.assertIn('tabindex="-1"', tag.group(0))

    def test_experimental_badge_is_retired(self):
        """The owner asked for the badge to go when wildlife became an answer."""
        critical = re.search(r'<div class="adlg-settings-scroll">(.*?)<div id="adlgAllSettings"', self.html, re.S)
        self.assertIsNotNone(critical, "questions block not found")
        self.assertNotIn("adlg-tag", critical.group(1))
        self.assertNotIn("experimental", critical.group(1).lower())


class TestDetectionModelIsBuried(unittest.TestCase):
    def setUp(self):
        self.html = _read("visualizer.html")

    def test_old_fast_accurate_radio_pair_is_gone(self):
        for rid in ("adlgWildlifeModelModeAccurate", "adlgWildlifeModelModeFast"):
            with self.subTest(radio=rid):
                self.assertNotIn(rid, self.html)

    def test_model_select_defaults_to_accurate(self):
        opts = _options_by_select(self.html).get("adlgWildlifeModelMode")
        self.assertTrue(opts, "model select not found")
        accurate = [o for o in opts if o.get("value") == "accurate"]
        self.assertTrue(accurate, "accurate option not found")
        self.assertIn("selected", accurate[0])

    def test_model_select_is_visible_and_inside_all_settings(self):
        sel = re.search(r'<select id="adlgWildlifeModelMode"[^>]*>', self.html)
        self.assertIsNotNone(sel)
        self.assertNotIn("hidden", sel.group(0))

        more = self.html.index('<div id="adlgAllSettings"')
        self.assertGreater(
            self.html.index('id="adlgWildlifeModelMode"'),
            more,
            "detection model should sit under All settings, not with the questions",
        )


class TestMirrorWiring(unittest.TestCase):
    def setUp(self):
        self.js = _read("js", "analyze-dialog.js")

    def test_pairs_table_maps_each_radio_to_its_checkbox(self):
        table = re.search(r"const _ANSWER_PAIRS = \[(.*?)\];", self.js, re.S)
        self.assertIsNotNone(table, "_ANSWER_PAIRS table not found")
        for radio, box in ANSWER_MIRRORS.items():
            with self.subTest(radio=radio):
                self.assertRegex(table.group(1), rf"'{radio}'.*?'{box}'")

    def test_mirrors_are_wired_at_load_not_on_dialog_open(self):
        """Wiring inside openAnalyzeDialog would break if that path throws first."""
        self.assertIn("DOMContentLoaded", self.js)
        wire_at = self.js.index("wireAnalyzeAnswerMirrors()")
        open_at = self.js.index("async function openAnalyzeDialog()")
        self.assertLess(wire_at, open_at, "mirror wiring must run before/independently of dialog open")

    def test_dialog_open_still_pushes_saved_settings_into_the_answers(self):
        self.assertIn("syncAnalyzeAnswersFromSettings()", self.js)

    def test_stale_radio_sync_removed(self):
        self.assertNotIn("_syncModeRadios", self.js)


class TestQuestionStyles(unittest.TestCase):
    def setUp(self):
        self.css = _read("css", "dialogs", "analyze-steps.css")

    def test_question_classes_are_styled(self):
        for cls in (".adlg-question", ".adlg-question-text", ".adlg-answer-pair", ".adlg-help"):
            with self.subTest(css_class=cls):
                self.assertIn(cls, self.css)

    def test_answers_wrap_when_narrow(self):
        """Both answer labels cannot sit side by side in a narrow dialog."""
        rule = re.search(r"\.adlg-answer-pair \{(.*?)\}", self.css, re.S)
        self.assertIsNotNone(rule)
        self.assertIn("flex-wrap: wrap", rule.group(1))


if __name__ == "__main__":
    unittest.main()
