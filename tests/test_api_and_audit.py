"""API key, run ids, approval default and the audit head anchor."""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alpha import audit, config
from alpha.api import app
from alpha.nodes import approval

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def log_path(monkeypatch, tmp_path):
    path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(config, "AUDIT_PATH", str(path))
    monkeypatch.setattr(audit, "_initialized", False)
    monkeypatch.setattr(audit, "_last_hash", "GENESIS")
    return path


def test_no_key_configured_means_open(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "")
    assert client.get("/api/clients").status_code == 200


def test_key_is_required_when_configured(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "s3cret")
    assert client.get("/api/clients").status_code == 401
    assert client.get("/api/clients", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.post("/api/review", json={"request": "review Jane"}).status_code == 401
    assert client.get("/api/clients", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200


def test_run_ids_do_not_repeat():
    ids = {client.post("/api/review", json={"request": "review Jane Harrington"}).json()["run_id"] for _ in range(2)}
    assert len(ids) == 2
    assert "run-1" not in ids


def test_unknown_client_graph_is_404():
    assert client.get("/api/graph/nobody").status_code == 404


def test_missing_decision_does_not_release(monkeypatch):
    monkeypatch.setattr(approval, "interrupt", lambda request: {})
    assert approval.approval_node({"draft": "x"})["decision"] == "rejected"


def write_three():
    for i in range(3):
        audit.log("event", {"i": i})


def test_truncating_the_end_is_detected(log_path):
    write_three()
    assert audit.verify()
    lines = log_path.read_text().splitlines(keepends=True)
    log_path.write_text("".join(lines[:-1]))
    assert not audit.verify()


def test_truncation_stays_detected_after_restart(log_path, monkeypatch):
    write_three()
    lines = log_path.read_text().splitlines(keepends=True)
    log_path.write_text("".join(lines[:-1]))
    monkeypatch.setattr(audit, "_initialized", False)  # new process
    audit.log("event", {"i": 3})
    assert not audit.verify()


@pytest.mark.parametrize("damage", ["delete_log", "delete_anchor", "empty_log"])
def test_removing_log_or_anchor_is_detected(log_path, damage):
    write_three()
    if damage == "delete_log":
        log_path.unlink()
    elif damage == "delete_anchor":
        log_path.with_name(log_path.name + ".head").unlink()
    else:
        log_path.write_text("")
    assert not audit.verify()


def test_concurrent_writes_keep_one_chain(log_path):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: audit.log("event", {"i": i}), range(200)))
    assert audit.verify()


def test_cli_verifies_on_a_second_run_over_the_same_log(tmp_path):
    # run.py starts a fresh log each time; the anchor has to be reset with it.
    env = {**os.environ, "ALPHA_AUDIT_PATH": str(tmp_path / "cli.jsonl"), "PYTHONPATH": str(ROOT / "src")}
    for _ in range(2):
        done = subprocess.run(
            [sys.executable, str(ROOT / "run.py"), "review Jane Harrington", "--approve"],
            env=env, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert "PASS" in done.stdout.split("tamper-check")[-1]
