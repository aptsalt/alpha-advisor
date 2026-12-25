"""Regression tests for the bugs found in the independent review of 2026-12-25."""
import pytest
from fastapi.testclient import TestClient

from alpha import audit, config
from alpha.api import app
from alpha.nodes.guardrails import redact

client = TestClient(app)


@pytest.fixture
def log_path(monkeypatch, tmp_path):
    path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(config, "AUDIT_PATH", str(path))
    monkeypatch.setattr(audit, "_initialized", False)
    monkeypatch.setattr(audit, "_last_hash", "GENESIS")
    return path


def start_review() -> dict:
    return client.post("/api/review", json={"request": "review Jane Harrington"}).json()


# ── a paused run cannot be replaced by a second review call ──────────────────
@pytest.mark.parametrize("endpoint", ["/api/review", "/api/review/stream"])
def test_existing_run_id_cannot_be_started_again(endpoint):
    first = start_review()
    again = client.post(endpoint, json={"request": "what is the restricted list policy",
                                        "run_id": first["run_id"]})
    assert again.status_code == 409

    # The advisor still approves the briefing they were shown.
    done = client.post(f"/api/review/{first['run_id']}/decision", json={"decision": "approved"}).json()
    assert done["final"] == first["draft"]


def test_caller_can_still_name_a_new_run():
    body = client.post("/api/review", json={"request": "review Jane Harrington",
                                            "run_id": "named-by-caller"}).json()
    assert body["run_id"] == "named-by-caller"
    assert body["status"] == "awaiting_approval"


# ── a mistyped decision does not use up the pause ────────────────────────────
@pytest.mark.parametrize("decision", ["APPROVED", "approve", "", "yes"])
def test_unknown_decision_is_rejected_and_the_run_stays_paused(decision):
    run = start_review()
    url = f"/api/review/{run['run_id']}/decision"
    assert client.post(url, json={"decision": decision}).status_code == 422
    done = client.post(url, json={"decision": "approved"})
    assert done.status_code == 200
    assert done.json()["decision"] == "approved"


def test_decision_on_unknown_run_is_404_and_on_finished_run_409():
    assert client.post("/api/review/never-started/decision", json={"decision": "approved"}).status_code == 404
    run = start_review()
    url = f"/api/review/{run['run_id']}/decision"
    assert client.post(url, json={"decision": "rejected"}).status_code == 200
    assert client.post(url, json={"decision": "approved"}).status_code == 409


# ── a damaged audit log fails verification instead of raising ────────────────
@pytest.mark.parametrize("damage", ["garbage_line", "blank_line", "hash_key_removed", "not_a_record"])
def test_malformed_audit_log_fails_verification(log_path, damage):
    for i in range(3):
        audit.log("event", {"i": i})
    assert audit.verify()
    text = log_path.read_text(encoding="utf-8")
    log_path.write_text({
        "garbage_line": text + "not json\n",
        "blank_line": text + "\n",
        "hash_key_removed": text.replace('"hash"', '"hsh"', 1),
        "not_a_record": "[]\n" + text,
    }[damage], encoding="utf-8")
    assert audit.verify() is False


def test_decision_reports_a_damaged_log_instead_of_500(log_path):
    run = start_review()
    with open(log_path, "a", encoding="utf-8") as f:
        f.write("not json\n")
    done = client.post(f"/api/review/{run['run_id']}/decision", json={"decision": "approved"})
    assert done.status_code == 200
    assert done.json()["audit_ok"] is False


# ── phone redaction leaves dates and amounts alone ───────────────────────────
@pytest.mark.parametrize("text", [
    "Review Jane Harrington as of 2026-12-25",
    "performance over the 2024-2026 period",
    "portfolio value 1 250 000.00 dollars",
    "YTD return 12.5% on 31.12.2026",
])
def test_dates_and_amounts_are_not_redacted_as_phone_numbers(text):
    assert redact(text) == (text, [])


@pytest.mark.parametrize("text", [
    "call 416-555-0199",
    "call (416) 555-0199",
    "call +1 416 555 0199",
    "call +1 (416) 555-0199",
    "call 416.555.0199",
    "call 4165550199",
])
def test_phone_numbers_are_still_redacted(text):
    out, found = redact(text)
    assert found == ["phone"]
    assert out == "call [REDACTED_PHONE]"


def test_ssn_and_email_still_redacted():
    out, found = redact("SSN 123-45-6789, email jane.h@example.com")
    assert out == "SSN [REDACTED_SSN], email [REDACTED_EMAIL]"
    assert found == ["ssn", "email"]
