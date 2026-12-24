"""The Postgres saver's connection must outlive make_checkpointer()."""
import gc
import os
import sys
import types
from contextlib import contextmanager

import pytest

from alpha.checkpoint import make_checkpointer


class FakeSaver:
    def __init__(self):
        self.closed = False

    @classmethod
    @contextmanager
    def from_conn_string(cls, url):
        saver = cls()
        try:
            yield saver
        finally:
            saver.closed = True  # what psycopg does when the context exits

    def setup(self):
        pass


def test_postgres_connection_stays_open(monkeypatch):
    module = types.ModuleType("langgraph.checkpoint.postgres")
    module.PostgresSaver = FakeSaver
    monkeypatch.setitem(sys.modules, "langgraph.checkpoint.postgres", module)
    monkeypatch.setenv("ALPHA_CHECKPOINT_DB", "postgresql://unused")

    saver = make_checkpointer()
    gc.collect()

    assert isinstance(saver, FakeSaver)
    assert not saver.closed


@pytest.mark.skipif(not os.getenv("ALPHA_TEST_POSTGRES_URL"), reason="needs a throwaway Postgres")
def test_paused_run_resumes_from_real_postgres(monkeypatch):
    from langgraph.types import Command

    from alpha.graph import build_graph

    monkeypatch.setenv("ALPHA_CHECKPOINT_DB", os.environ["ALPHA_TEST_POSTGRES_URL"])
    thread = {"configurable": {"thread_id": f"test-{os.urandom(6).hex()}"}}
    first = build_graph()
    gc.collect()
    assert type(first.checkpointer).__name__ == "PostgresSaver"
    assert first.invoke({"request": "review Jane Harrington"}, thread)["__interrupt__"]

    second = build_graph()  # a new process or replica
    second.invoke(Command(resume={"decision": "approved"}), thread)
    assert second.get_state(thread).values["final"]
