"""What's New leaves out bullets marked for it on the Mac App Store build, which hides
in-app prices, and groups the changes users suggested. Runs the real
``welcome.js`` in a Node ``vm`` with a stubbed page and bridge (skipped without Node).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ANALYZER = Path(__file__).resolve().parents[2]
WELCOME_JS = str(ANALYZER / "js" / "welcome.js")
UTIL_JS = str(ANALYZER / "js" / "util.js")

pytestmark = pytest.mark.unit

NODE = shutil.which("node")

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const [utilPath, path, channel, sample] = process.argv.slice(1);
const banner = { innerHTML: '', classList: { remove() {}, add() {} }, querySelector: () => null, querySelectorAll: () => [] };
const ctx = vm.createContext({ T: globalThis.T, 
  console,
  hasPywebviewApi: true,
  window: { pywebview: { api: {
    get_settings: async () => ({ success: true, settings: {} }),
    get_dist_channel: async () => ({ success: true, channel }),
  } } },
  document: { getElementById: (id) => (id === 'welcomeWhatsNew' ? banner : null) },
});
ctx.window.document = ctx.document;
// js/util.js loads first in the page and provides the global escapeHtml.
vm.runInContext(fs.readFileSync(utilPath, 'utf8'), ctx);
ctx.escapeHtml = ctx.window.escapeHtml;
// js/icons.js loads first in the page and provides KestrelIcon.
vm.runInContext(fs.readFileSync(path.replace(/welcome\.js$/, 'icons.js'), 'utf8'), ctx);
ctx.KestrelIcon = ctx.window.KestrelIcon;
// The sanitizer needs a real DOM; this test only checks which bullets are included.
const src = fs.readFileSync(path, 'utf8').replace('var sr = sanitizeRichText;', 'var sr = function (h) { return String(h); };');
if (!src.includes('var sr = function')) throw new Error('sanitizer hook not found');
try { vm.runInContext(src, ctx); } catch (_) { /* later page widgets need more DOM */ }
const note = JSON.parse(sample);
setTimeout(() => process.stdout.write(JSON.stringify({ html: note ? ctx.buildNoteHTML(note, channel) : banner.innerHTML })), 50);
"""

SAMPLE_CARDS = [
    {"name": "First card", "bullets": ["Always shown", {"html": "Mentions a price", "hideOnChannel": "appstore"}]},
    {"name": "Second card", "collapsed": True, "bullets": ["Folded away"]},
]


def _run(channel, sample=None):
    out = subprocess.run([NODE, "-e", _HARNESS, UTIL_JS, WELCOME_JS, channel, json.dumps(sample)],
                         capture_output=True, text=True, check=True, encoding="utf-8")
    return json.loads(out.stdout)["html"]


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_price_bullet_is_left_out_only_on_the_mac_app_store_build():
    assert "Mentions a price" in _run("direct", {"cards": SAMPLE_CARDS})
    html = _run("appstore", {"cards": SAMPLE_CARDS})
    assert "Always shown" in html and "Mentions a price" not in html
    assert "[object Object]" not in html


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_a_collapsed_card_starts_closed():
    html = _run("direct", {"cards": SAMPLE_CARDS})
    assert html.count("<details") == 1
    details = html.split("<details", 1)[1].split("</details>", 1)[0]
    assert "Second card" in details.split("</summary>", 1)[0] and " open" not in details.split(">", 1)[0]


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_suggestions_are_grouped_and_the_feedback_form_is_offered():
    html = _run("direct")
    group = html.split('class="wln-suggested"', 1)[1].split("</ul>", 1)[0]
    assert "Suggested by you" in group and "Reject undecided" in group
    assert "Much faster large libraries" not in group
    assert 'data-wln-feedback="suggestion"' in html and 'data-wln-feedback="story"' in html
