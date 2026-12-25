"""Rebalancing maths: the proposed trades must really leave the book within policy."""
import random

import pytest

from alpha import advice, config, corpus
from alpha.data import synth
from alpha.rag.graphrag import KnowledgeGraph

SECTORS = ("Equity", "Energy", "Fixed Income")


def make_graph(holdings, profile="Balanced", restricted=()):
    """holdings: {security_id: (issuer, sector, weight)} for one client, C."""
    kg = KnowledgeGraph()
    kg.add_node("C", kind="Client", name="Client")
    kg.add_node("profile", kind="RiskProfile", name=profile)
    kg.add_edge("C", "HAS_PROFILE", "profile")
    kg.add_node("policy", kind="Policy", name="Restricted List", reason="test")
    for sid, (issuer, sector, weight) in holdings.items():
        kg.add_node(sid, kind="Security", name=f"Security {sid}")
        kg.add_node(issuer, kind="Issuer", name=issuer)
        kg.add_node(f"sector:{sector}", kind="Sector", name=sector)
        kg.add_edge(sid, "ISSUED_BY", issuer)
        kg.add_edge(sid, "IN_SECTOR", f"sector:{sector}")
        kg.add_edge("C", "HOLDS", sid, weight=weight)
        if sid in restricted:
            kg.add_edge(sid, "RESTRICTED_BY", "policy")
    return kg


def after_trades(kg, client_id, plan):
    """Apply the trades to the holdings. Returns ({security name: weight}, core weight)."""
    weights = {h["security"]: h["weight"] for h in kg.holdings(client_id)}
    core = 0.0
    for trade in plan["trades"]:
        if trade["action"] == "BUY":
            core += trade["delta"]
        else:
            weights[trade["security"]] += trade["delta"]
    return weights, core


def check_plan(kg, client_id, plan):
    weights, core = after_trades(kg, client_id, plan)
    assert sum(weights.values()) + core == pytest.approx(1.0, abs=0.006)
    assert all(w >= -1e-3 for w in weights.values())
    for hit in kg.restricted_hits(client_id):
        assert weights[hit["security"]] == pytest.approx(0.0, abs=1e-3)
    issuers = {}
    for h in kg.holdings(client_id):
        issuers[h["issuer"]] = issuers.get(h["issuer"], 0.0) + weights[h["security"]]
    assert max(issuers.values()) <= config.CONCENTRATION_LIMIT + 1e-3


@pytest.mark.parametrize("client_id", sorted(synth.CLIENTS))
def test_demo_clients_end_within_policy(client_id):
    plan = advice.propose_rebalance(client_id)
    check_plan(corpus.knowledge_graph(), client_id, plan)
    assert plan["compliant_after"]


@pytest.mark.parametrize("seed", range(200))
def test_random_portfolios_end_within_the_hard_limits(monkeypatch, seed):
    rng = random.Random(seed)
    raw = [rng.random() + 0.01 for _ in range(rng.randint(1, 8))]
    holdings = {f"S{i}": (f"Issuer {rng.randint(0, 3)}", rng.choice(SECTORS), w / sum(raw))
                for i, w in enumerate(raw)}
    restricted = {sid for sid in holdings if rng.random() < 0.2}
    kg = make_graph(holdings, rng.choice(("Balanced", "Growth")), restricted)
    monkeypatch.setattr(corpus, "knowledge_graph", lambda: kg)
    check_plan(kg, "C", advice.propose_rebalance("C"))


def test_mandate_drift_alone_is_not_reported_as_fixed(monkeypatch):
    # Five issuers at 20% each, all equity: no issuer or restricted breach, so no trades,
    # but the balanced mandate (60% equity) is still broken.
    kg = make_graph({f"S{i}": (f"Issuer {i}", "Equity", 0.2) for i in range(5)})
    monkeypatch.setattr(corpus, "knowledge_graph", lambda: kg)
    _, status, _ = advice.assess("C")
    plan = advice.propose_rebalance("C")
    assert status == "warn"
    assert plan["trades"] == []
    assert not plan["compliant_after"]
