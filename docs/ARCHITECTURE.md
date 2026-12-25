# ALPHA Advisor: architecture in two minutes

Checked against the code on `master` on 2026-12-25. Paths are relative to the repo root.

## What it does

An advisor types a request such as "prepare a portfolio review for Jane Harrington". A LangGraph
state machine classifies it, pulls policy text from a vector store and the client's holdings from a
knowledge graph, runs three rule-based compliance checks, computes rebalancing trades for any
breach, and drafts a briefing with numbered citations. The run then stops at a LangGraph
`interrupt()` until the advisor approves, edits or rejects it, and the steps are recorded in a
hash-chained audit log.

All data is synthetic: two clients, seven documents and four securities, defined in
`src/alpha/data/synth.py`.

## Request path

This is the graph built in `src/alpha/graph.py`, entered from `POST /api/review/stream` (web UI),
`POST /api/review`, or `run.py` (CLI).

```mermaid
flowchart TD
    A["Advisor request<br/>web UI, API or CLI"] --> P["plan<br/>classify intent, resolve client"]
    P --> IG["input_guard<br/>redact SSN, email, phone; policy regex"]
    IG -- blocked --> RF["refuse"] --> E1(["END"])
    IG -- ok --> RT["retrieve<br/>vector top-k graded by the model<br/>plus the client's graph facts"]
    RT -- "nothing kept, retries left" --> RW["rewrite query"] --> RT
    RT -- proceed --> MK["market<br/>synthetic quote lookup"]
    MK --> CP["compliance<br/>suitability, restricted list, concentration"]
    CP --> RB["rebalance<br/>computed trades when status is not pass"]
    RB --> DR["draft<br/>cited briefing, streamed over SSE"]
    DR --> OG["output_guard<br/>citation check, PII scrub, disclaimer"]
    OG --> AP{{"approval<br/>interrupt(): state saved in the checkpointer"}}
    AP -- "POST /api/review/{run_id}/decision<br/>approved or edited" --> FN["finalize"] --> E2(["END"])
    AP -- rejected --> DC["discard"] --> E2
    P -.-> AU[("audit-log.jsonl<br/>hash chain + .head anchor")]
    CP -.-> AU
    AP -.-> AU
```

Only three of the audit writes are drawn. Every node writes a record when it does work; `market`,
`compliance` and `rebalance` write none when no client was resolved, and `rebalance` writes none
when there is no breach.

## The files that matter

- `src/alpha/graph.py` owns the graph: 13 nodes, three conditional edges (policy block, retrieval
  retry, advisor decision) and the checkpointer that makes the pause possible.
- `src/alpha/api.py` owns the HTTP surface: start a run, stream node events and draft tokens over
  SSE, resume a paused run with a decision, and the model-free book scan (`/api/portfolio/scan`).
- `src/alpha/nodes/retrieve.py` owns retrieval: vector search, a model call to grade each prose
  document, the client's graph facts passed through ungraded, and the rule for when to rewrite.
- `src/alpha/advice.py` owns the compliance numbers: the three compliance checks and the rebalancing trades.
  It is plain Python over graph queries, shared by the compliance node, the rebalance node and the
  book scan.
- `src/alpha/nodes/guardrails.py` owns the model boundary: regex redaction, the prohibited-request
  regex, and the post-draft check.
- `src/alpha/audit.py` owns the audit trail: append-only JSONL where each record's hash covers the
  previous hash, a head anchor file, and `verify()`.

Supporting: `src/alpha/llm.py` (mock, Ollama and Azure OpenAI behind `chat`, `chat_stream` and
`embed`), `src/alpha/checkpoint.py` (in-memory or Postgres checkpointer), `src/alpha/rag/`
(NumPy cosine store, NetworkX graph, Neo4j adapter).

## Design decisions and what each one cost

- **Compliance and trade numbers come from code, not the model.** `advice.py` computes the equity
  weight, issuer concentration and trade sizes from the graph; the model only writes prose around
  them. Cost: only three things are checked (a 25% issuer limit by default, 15 points of drift
  from a 60% or 80% equity target, and the restricted list), and nothing else is assessed.
- **The run pauses on a real `interrupt()` and resumes from a checkpointer.** A decision is
  required to produce a final briefing; a resume with no decision is treated as a rejection, and
  the API rejects an unknown decision value with a 422 so a typo cannot use up the pause. Cost:
  with the default in-memory checkpointer a paused run dies with the process, and durable pauses
  need Postgres (`ALPHA_CHECKPOINT_DB`) plus extra packages. If Postgres cannot be reached at
  startup the app prints a warning and falls back to memory.
- **Only prose documents are graded by the model; graph facts skip grading.** That is one model
  call per vector hit (four by default) instead of one per piece of evidence. Cost: the retry loop
  only fires when nothing at all is kept, so for any request that resolves to a client the graph
  facts are enough to proceed and a weak set of policy documents is not retried.
- **Vector store and knowledge graph are hand-rolled and in memory.** NumPy cosine over a matrix
  and a NetworkX graph mean the project starts with no database. Cost: there is no
  measurement beyond the seven synthetic documents, and both stores are rebuilt in every process.
- **One provider interface with a deterministic mock as the default.** The same graph runs with no
  keys in CI and tests. Cost: in mock mode grading is keyword overlap, embeddings are hashed token
  counts, and the briefing is a template, so a green CI run says the wiring works and says nothing
  about answer quality on a real model.
- **The audit log is a local file with a hash chain and a head anchor.** `verify()` detects an
  edited line, a removed line and lines cut from the end. Cost: one process should write a given
  log, the stored hash is the first 16 hex characters of SHA-256, and anyone who can rewrite both
  the log and its anchor can forge it.
- **PII control is regex redaction before model calls.** SSN, email and phone-shaped strings are
  replaced in the request before `plan` and `retrieve` send it to a model, and the draft is
  scrubbed again before the advisor sees it. Cost: client names and holdings are still sent, and
  three patterns are not a full PII detector, and the raw request stays in the checkpointed state.

## Not built, or not measured

- **No measurement on a real model.** There is no committed result from Ollama or Azure OpenAI:
  no accuracy, groundedness, latency or cost figures. The evaluation harness (`run_eval.py`)
  exists; in mock mode its two judge scores are keyword heuristics.
- **Provider and Neo4j paths are untested against the real services.** The tests run on
  the mock only, so the Ollama and Azure OpenAI calls in `llm.py` are never exercised. The Neo4j adapter is tested against a fake driver.
  The Bicep template and deploy script in `deploy/` have not been run against a subscription. The
  Postgres checkpointer is the exception: CI runs a pause-and-resume test against a real Postgres
  16 service container.
- **The query-rewrite path has no test.** Nothing under `tests/` references it.
- **Citations are attached by code, not verified in the text.** `draft.py` builds the citation
  list from the evidence it hands the model, and `output_guard` only checks that this list is not
  empty; a problem is recorded, and the draft still goes to the advisor. Whether the model's sentences actually carry `[n]` markers is measured only by the
  optional evaluation endpoint, not enforced.
- **A blocked request still passes through `plan`.** `plan` runs before `input_guard`, so a
  prohibited request gets one intent-classification model call (on redacted text) and a client-name
  lookup before it is refused. Retrieval, market data, compliance and drafting are skipped.
- **The policy block is one regex** (guarantee, insider, front-run, launder), not intent detection.
- **The audit log does not separate runs.** The record's `run_id` field holds the client id, and is
  blank on `plan` records and when no client was resolved. `approval_requested` is also written
  twice per decided run, because LangGraph re-runs the approval node from the top on resume.
- **No user accounts or roles.** The API is open unless `ALPHA_API_KEY` is set, which is one
  shared key, and the bundled web UI does not send it. The log records a decision, not who made it.
- **"Edited" appends a note.** An `edited` decision adds the advisor's note under the draft; the
  advisor cannot change the draft text itself through the API.
- **Market data is a fixed table** of four securities in `nodes/market.py`, and the rebalancing
  target ("Diversified Multi-Issuer Core") is a placeholder, not a real instrument.
- **The public demo is a replay.** The GitHub Pages site plays back captured runs and has no
  model or server behind it.
