"""js/legal-notice.js: what the terms banner says and links to, run under Node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = str(Path(__file__).resolve().parents[2] / "js" / "legal-notice.js")
NODE = shutil.which("node")

pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const [src, status] = process.argv.slice(1);
const el = () => ({ hidden: true, classList: { remove() { this.owner.hidden = false; } } });
const byId = {};
for (const id of ['legalNotice', 'legalNoticeMsg', 'legalViewTerms', 'legalViewPrivacy']) {
  byId[id] = el();
  byId[id].classList.owner = byId[id];
}
const ctx = vm.createContext({ window: {}, T: s => s, document: { getElementById: id => byId[id] || null } });
vm.runInContext(fs.readFileSync(src, 'utf8'), ctx);
ctx.window.KestrelLegalNotice.show(JSON.parse(status));
const link = id => [byId[id].textContent, byId[id].href];
process.stdout.write(JSON.stringify({
  hidden: byId.legalNotice.hidden, terms: link('legalViewTerms'), privacy: link('legalViewPrivacy'),
}));
"""

TERMS = "https://projectkestrel.org/terms-of-use"
PRIVACY = "https://projectkestrel.org/privacy-policy"


def _show(status):
    out = subprocess.run([NODE, "-e", _HARNESS, JS, json.dumps(status)], capture_output=True, text=True,
                         check=True, encoding="utf-8", timeout=30)
    return json.loads(out.stdout)


def test_after_an_update_the_links_go_to_what_changed():
    shown = _show({"reason": "terms_updated", "terms_url": TERMS, "privacy_url": PRIVACY})
    assert shown["hidden"] is False
    assert shown["terms"] == ["See what changed in the Terms of Use", TERMS + "#what-changed"]
    assert shown["privacy"] == ["See what changed in the Privacy Policy", PRIVACY + "#what-changed"]


@pytest.mark.parametrize("status", [{"reason": "new_user"}, None])
def test_new_users_get_the_full_documents(status):
    shown = _show(status)
    assert shown["terms"] == ["View Terms of Use", TERMS]
    assert shown["privacy"] == ["View Privacy Policy", PRIVACY]


def test_a_url_that_already_has_an_anchor_is_kept():
    shown = _show({"reason": "terms_updated", "privacy_url": PRIVACY + "#stats"})
    assert shown["privacy"][1] == PRIVACY + "#stats"
