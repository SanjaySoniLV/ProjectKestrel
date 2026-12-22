"""Bird crops shared by earlier releases: the local list and deleting them."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import api_bridge  # noqa: E402
import settings_bridge  # noqa: E402
import settings_utils  # noqa: E402
import quality_feedback_client as qfc  # noqa: E402

pytestmark = pytest.mark.unit

IID = "qfi_" + "a" * 32


@pytest.fixture
def server():
    """Answers every DELETE with ``{"deleted": 3}`` and records its path."""
    calls = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_DELETE(self):
            calls.append(self.path)
            data = b'{"deleted": 3}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    httpd.calls = calls
    httpd.base = f"http://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    store = {}
    for mod in (api_bridge, settings_bridge):
        monkeypatch.setattr(mod, "load_persisted_settings", lambda: dict(store))
        monkeypatch.setattr(mod, "save_persisted_settings", lambda d: (store.clear(), store.update(d)))
    log = tmp_path / "qf_log.jsonl"
    monkeypatch.setattr(qfc, "default_log_path", lambda: str(log))
    return api_bridge.Api(), store, log


def test_api_base_env_override(monkeypatch):
    monkeypatch.delenv(qfc.API_BASE_ENV, raising=False)
    assert qfc.api_base() == "https://perchapi.projectkestrel.org"
    monkeypatch.setenv(qfc.API_BASE_ENV, "http://127.0.0.1:8787/")
    assert qfc.api_base() == "http://127.0.0.1:8787"


def test_log_is_newest_first_and_skips_broken_lines(bridge):
    api, _, log = bridge
    assert api.get_quality_feedback_log() == {"success": True, "entries": [], "shared": False}
    log.write_text('{"submission_id": "one"}\nnot json\n{"submission_id": "two"}\n', encoding="utf-8")
    assert [e["submission_id"] for e in api.get_quality_feedback_log()["entries"]] == ["two", "one"]


def test_forget_deletes_on_the_server_then_clears_id_and_log(bridge, server, monkeypatch):
    api, store, log = bridge
    monkeypatch.setenv(qfc.API_BASE_ENV, server.base)
    store["quality_feedback_install_id"] = IID
    log.write_text(json.dumps({"submission_id": "x"}) + "\n", encoding="utf-8")
    assert api.forget_quality_feedback() == {"success": True, "deleted": 3}
    assert server.calls == [f"/v1/feedback/quality/installs/{IID}"]
    assert store["quality_feedback_install_id"] == ""
    assert not log.exists()


def test_forget_failure_keeps_id_and_log(bridge, monkeypatch):
    api, store, log = bridge
    monkeypatch.setenv(qfc.API_BASE_ENV, "http://127.0.0.1:9")
    store["quality_feedback_install_id"] = IID
    log.write_text('{"submission_id": "x"}\n', encoding="utf-8")
    assert api.forget_quality_feedback() == {"success": False, "error": "network"}
    assert store["quality_feedback_install_id"] == IID and log.exists()


def test_forget_without_an_id_keeps_the_log_and_reports_failure(bridge):
    api, _, log = bridge
    log.write_text('{"submission_id": "x"}\n', encoding="utf-8")
    assert api.forget_quality_feedback() == {"success": False, "error": "no_install_id"}
    assert log.exists()


def test_an_id_without_a_log_still_counts_as_shared(bridge):
    api, store, _ = bridge
    store["quality_feedback_install_id"] = IID
    assert api.get_quality_feedback_log() == {"success": True, "entries": [], "shared": True}


def test_install_id_never_round_trips_through_js(bridge):
    api, store, _ = bridge
    store["quality_feedback_install_id"] = IID
    assert "quality_feedback_install_id" not in api.get_settings()["settings"]
    api.save_settings_data({"quality_feedback_install_id": "qfi_" + "c" * 32, "editor": "gimp"})
    assert store["quality_feedback_install_id"] == IID and store["editor"] == "gimp"


def test_sanitizer_drops_a_malformed_install_id():
    clean = settings_utils._sanitize_settings_payload
    assert clean({"quality_feedback_install_id": "qfi_NOTHEX"}) == {"quality_feedback_install_id": ""}
    assert clean({"quality_feedback_install_id": IID}) == {"quality_feedback_install_id": IID}
