"""No raw PII in any prompt sent to the model, from the first node to the last."""
from langgraph.types import Command

from alpha import llm
from alpha.graph import build_graph

SSN = "123-45-6789"
EMAIL = "jane.h@example.com"


def test_model_never_sees_raw_pii(monkeypatch):
    prompts: list[str] = []

    def record(fn):
        def wrapper(system, user, *args, **kwargs):
            prompts.append(user)
            return fn(system, user, *args, **kwargs)

        return wrapper

    monkeypatch.setattr(llm, "chat", record(llm.chat))
    monkeypatch.setattr(llm, "chat_stream", record(llm.chat_stream))

    app = build_graph()
    thread = {"configurable": {"thread_id": "pii-boundary"}}
    app.invoke({"request": f"Review Jane Harrington, SSN {SSN}, email {EMAIL}"}, thread)
    app.invoke(Command(resume={"decision": "approved", "note": ""}), thread)

    assert any("[REDACTED_SSN]" in p for p in prompts)
    for prompt in prompts:
        assert SSN not in prompt
        assert EMAIL not in prompt
