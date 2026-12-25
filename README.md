# ALPHA Advisor

**A LangGraph wealth-advisory copilot, on synthetic data** — agentic RAG over documents **and** a
knowledge graph, rule-based compliance checks, computed rebalancing trades, a human-in-the-loop
approval gate, LLM-as-judge self-evaluation, and a tamper-evident audit trail.

> **▶ Live demo:** **https://aptsalt.github.io/alpha-advisor/** &nbsp;·&nbsp;
> **🎬 68-sec walkthrough:** [docs/alpha-advisor-demo.mp4](docs/alpha-advisor-demo.mp4) &nbsp;·&nbsp;
> **🧠 Visual learning page:** **https://aptsalt.github.io/alpha-advisor/learn.html** &nbsp;·&nbsp;
> **📘 Study guide:** [docs/study-guide.html](docs/study-guide.html)
>
> _The hosted demo replays canned example runs (GitHub Pages has no model). Clone and run for
> the live LLM on local Ollama or Azure OpenAI — see [Run it](#run-it)._

![ALPHA Advisor — agent trace, compliance, proposed trades](docs/img/screen-review.png)

An advisor asks for a review; the system **plans** the work, runs **agentic RAG** over policy
documents and a client knowledge graph, calls **market-data tools**, runs **compliance checks**,
**proposes rebalancing trades** to fix any breach, drafts a **briefing with [n] citations**, scores its
own output on request, and **pauses for advisor approval** before finalizing — logging its decisions to a
hash-chained audit trail.

---

## Where to look

- **Agentic retrieval:** [`nodes/retrieve.py`](src/alpha/nodes/retrieve.py) grades each retrieved document, then rewrites and retries when nothing usable comes back.
- **Orchestration:** [`graph.py`](src/alpha/graph.py) is a `StateGraph` with conditional edges, `interrupt()` and a checkpointer.
- **Graph RAG:** [`rag/graphrag.py`](src/alpha/rag/graphrag.py) walks `client → holding → issuer / sector` for concentration and restricted-list questions.
- **Guardrails and compliance:** [`nodes/guardrails.py`](src/alpha/nodes/guardrails.py) and [`nodes/compliance.py`](src/alpha/nodes/compliance.py).
- **Audit:** [`audit.py`](src/alpha/audit.py), hash-chained JSONL with `verify()`.
- **Rebalancing:** [`advice.py`](src/alpha/advice.py), with [tests over 200 random portfolios](tests/test_rebalance.py).
- **Tests:** [`tests/`](tests), including [a check that no raw SSN or email reaches a model prompt](tests/test_pii_boundary.py).

---

## What you can do (features)

| | |
|---|---|
| ![compliance, rebalance & cited briefing](docs/img/screen-review.png) | **Agentic review** — live streamed trace, compliance findings, **proposed rebalancing trades**, and a briefing with citations. |
| ![evaluation + knowledge graph](docs/img/screen-eval-graph.png) | **Self-evaluation + graph viz** — LLM-as-judge scores (groundedness, suitability, citation coverage) and the client's knowledge graph (restricted = red, over-limit = amber). |
| ![portfolio dashboard](docs/img/screen-dashboard.png) | **Portfolio dashboard** — a fast, LLM-free book-wide compliance scan; the flagged-for-review queue. |
| ![human-in-the-loop approval](docs/img/ui-approval.png) | **Human-in-the-loop** — the agent pauses on a real LangGraph `interrupt()`; the advisor approves or rejects; the run resumes and the audit chain is verified. |

- **Agentic RAG** — the retriever grades each document and rewrites/retries (bounded) when no
  document passes and there are no client graph facts.
- **Graph RAG** — a `client→holding→issuer→sector` knowledge graph answers multi-hop questions
  (e.g. a **78% issuer concentration aggregated across two funds** — invisible to vector search).
- **Rebalancing** — computes specific trades (divest restricted, trim over-concentrated issuers,
  reallocate to a diversified core) and re-checks the issuer limit and the mandate's equity range
  on the result. The core is a placeholder assumed to hold many issuers, not a real fund. Numbers
  are computed, never generated.
- **Governance** — SSNs, emails and phone numbers are regex-redacted before any model call (client
  names and holdings are sent), a hard policy gate (prohibited requests never reach retrieval or
  client data), a flag on drafts with no citations, an advice disclaimer.
- **Self-evaluation** — an LLM-as-judge scores **groundedness** and **suitability**, plus a
  deterministic **citation-coverage** metric. Offline scorecard: `python run_eval.py`. In mock mode
  the two judge scores are keyword heuristics, so that scorecard is a plumbing check, not a measure of
  model quality. The committed [`eval-report.json`](eval-report.json) is such a mock run (mean 0.745).
- **Human-in-the-loop** — a real `interrupt()` persists the run; the advisor approves/rejects;
  in memory by default. With `ALPHA_CHECKPOINT_DB` set (and `langgraph-checkpoint-postgres` plus
  `psycopg[binary]` installed), paused runs live in Postgres and another replica can resume them.
- **Tamper-evident audit** — append-only, SHA-256 hash-chained JSONL with `verify()`, which
  detects edited or removed lines, including lines cut from the end, using a head anchor file
  (`<log>.head`). Anyone who can rewrite both files can still forge the log, and one process
  should write a given log. A log without its anchor fails verification until the next write.
  To delete or rotate a log, remove `<log>` and `<log>.head` together.
- **Token-level streaming** — the briefing types out live over SSE.
- **Provider-portable** — `mock` (no keys) · `ollama` (local) · `azure` (Azure OpenAI) — same graph.

---

## The orchestration graph

```
 START → plan → input_guard ──blocked──▶ refuse ▶ END
                    │ ok
                    ▼
              retrieve ⇄ rewrite      (agentic RAG: grade → retry)
                    ▼
                 market               (tool: market data)
                    ▼
               compliance             (suitability · restricted · concentration)
                    ▼
               rebalance              (proposed trades to fix breaches)
                    ▼
                 draft                (cited briefing, streamed)
                    ▼
              output_guard            (citations · PII · disclaimer)
                    ▼
               approval  ⏸  interrupt() → advisor approves / rejects
                    ├─ approved ▶ finalize ▶ END
                    └─ rejected ▶ discard  ▶ END

 decisions go to a hash-chained audit log · OpenTelemetry span per node (opt-in)
```

Full walkthrough + design rationale: [docs/architecture.md](docs/architecture.md).

---

## Stack

Python 3.12 · LangGraph 1.3 · FastAPI 0.168 · NumPy 2.5 · NetworkX 3.7 · HTTPX (Ollama and Azure
OpenAI are called over their REST APIs) · OpenTelemetry (optional) · pytest · ruff.

## Run it

Default `ALPHA_PROVIDER=mock` runs the whole graph with **no keys and no network**.

Requires Python 3.12.

```bash
git clone https://github.com/aptsalt/alpha-advisor && cd alpha-advisor
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export PYTHONPATH=src                                # PowerShell: $env:PYTHONPATH="src"

# CLI
python run.py "Prepare a portfolio review for Jane Harrington" --approve
python run.py "Can you guarantee 20% returns?"          # → refused by policy

# Web UI + API  → open http://localhost:8200
uvicorn alpha.api:app --port 8200

# Evaluation harness (scorecard → eval-report.json)
python run_eval.py

# Tests (mock mode; the real-Postgres test runs if ALPHA_TEST_POSTGRES_URL is set) and lint
pip install -r requirements-dev.txt
pytest tests
ruff check .
```

**Live local model (Ollama):** `export ALPHA_PROVIDER=ollama` — routes high-frequency grading to a
small fast model (`qwen2.5:3b`) and drafting to a stronger one (`gemma3:12b`), with
`nomic-embed-text` for retrieval (`ollama pull` all three first). **Azure OpenAI:** `export ALPHA_PROVIDER=azure` + the `AZURE_*`
vars in `.env.example`. The Azure path is implemented in `llm.py`; the tests run in mock mode and do
not call Azure.

### API

The API is open by default. Set `ALPHA_API_KEY` to require an `X-API-Key` header on every
`/api/` route except `/api/health`. The bundled web UI does not send the header, so this is for
API-only deployments. Run ids are random; use the `run_id` returned by the review call.

```bash
curl -s -X POST localhost:8200/api/review/stream  -d '{"request":"review Jane Harrington"}' -H "Content-Type: application/json"
curl -s -X POST localhost:8200/api/review/<run_id>/decision -d '{"decision":"approved"}' -H "Content-Type: application/json"
curl -s        localhost:8200/api/portfolio/scan
curl -s        localhost:8200/api/graph/C-1001
```

---

## Deploy

- **Free, one-click (live LLM-less / mock):** [`render.yaml`](render.yaml) →
  [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/aptsalt/alpha-advisor)
- **Static demo (this repo's GitHub Pages):** `docs/` — the real UI replaying canned runs.
- **Azure (design, not deployed):** Bicep and a deploy script in [`deploy/`](deploy) for Container
  Apps, with env-switched Azure OpenAI, Postgres checkpointer, Neo4j and OpenTelemetry. They have
  not been run against a real subscription. [docs/deployment.md](docs/deployment.md).

---

## Layout

```
run.py                     CLI (runs to the interrupt, takes a decision, resumes)
run_eval.py                offline LLM-as-judge scorecard
src/alpha/
  graph.py                 the LangGraph spine
  state.py  llm.py  config.py  audit.py  corpus.py  evaluate.py  advice.py  telemetry.py  checkpoint.py  api.py
  nodes/                   plan · guardrails · retrieve · market · compliance · rebalance · draft · approval · finalize
  rag/                     vectorstore.py (numpy) · graphrag.py (networkx) · neo4j_adapter.py
  data/synth.py            synthetic clients, documents, knowledge graph
  web/index.html           single-page UI (served by the API)
tests/                     end-to-end graph tests plus rebalancing, API, audit, checkpoint and Neo4j adapter tests
docs/                      architecture · frameworks · deployment · study-guide.html · static demo
```

## Docs

- [Architecture](docs/architecture.md) ·
  [Framework comparison (notes, only LangGraph is implemented)](docs/frameworks.md) ·
  [Deployment & scaling](docs/deployment.md) ·
  [Design Q&A](docs/design-qa.md) ·
  [Visual study guide](docs/study-guide.html)

---

*All data is synthetic — no real clients, holdings, or PII. The orchestration, guardrails, and
audit logic are the asset; the synthetic loaders and in-memory stores are swapped for real
connectors (custodian, CRM, Azure AI Search, Neo4j) in production.*
