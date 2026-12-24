"""Neo4jKnowledgeGraph against a fake driver that answers from the synthetic data."""
from alpha.data import synth
from alpha.rag.neo4j_adapter import Neo4jKnowledgeGraph

NX = synth.build_graph()


class Result(list):
    def single(self):
        return self[0] if self else None


class Session:
    def __init__(self, queries):
        self.queries = queries

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query, **params):
        self.queries.append(query)
        cid = params.get("cid")
        if "RETURN c.name" in query:
            return Result([{"name": synth.CLIENTS[cid]["name"]}])
        if "RETURN rp" in query:
            return Result([{"rp": {**NX.risk_profile(cid), "id": cid}}])
        if "RETURN sec.id AS security_id, p.name" in query:
            hit = NX.restricted_hits(cid)
            ids = {h["security"]: h["security_id"] for h in NX.holdings(cid)}
            return Result([{"security_id": ids[r["security"]], "name": r["policy"], "reason": r["reason"]} for r in hit])
        if "RETURN s.id AS security_id" in query:
            return Result(NX.holdings(cid))
        return Result()


class Driver:
    def __init__(self):
        self.queries = []

    def session(self):
        return Session(self.queries)


def adapter() -> Neo4jKnowledgeGraph:
    kg = Neo4jKnowledgeGraph.__new__(Neo4jKnowledgeGraph)
    kg._driver = Driver()
    return kg


def test_subgraph_matches_the_networkx_backend():
    for client_id in synth.CLIENTS:
        assert adapter().subgraph(client_id) == NX.subgraph(client_id)


def test_loading_demo_data_never_deletes():
    kg = adapter()
    kg.load_synthetic()
    assert kg._driver.queries
    assert not any("DELETE" in q.upper() for q in kg._driver.queries)
