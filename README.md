# OpsLedger

Policy-grounded, multi-turn e-commerce support agent with database-backed refund execution, human approval, idempotency, and fault recovery.

**Live Demo:** [OpsLedger](https://opsledger-nj7w.onrender.com)

## Run locally

Requires Python 3.12.

```bash
python -m venv .venv

python -m pip install -r requirements.txt

python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. Set `GEMINI_API_KEY` inside your private `.env` for Gemini-based structured intent parsing. The application also has a deterministic local intent fallback so policy answers, approval and evaluation still work without access to an LLM. Add the key as a server environment secret for the live demo; visitors never supply their own API key. The live Gemini pathway requires an actual API key and active model availability.

## Architecture

```mermaid
flowchart LR
  UI[Support console] --> A[Bounded multi-turn agent]
  A --> I[Typed Gemini intent / local fallback]
  A --> R[BM25 + LSA vectors + RRF]
  R --> D[10 policy documents]
  A --> L[Order lookup]
  L --> E[Eligibility engine]
  E --> P[Approval proposal]
  P --> UI
  UI -->|Explicit confirmation| X[Refund executor]
  X --> S[(SQLite ledger)]
  L --> S
  E --> S
  X --> T[Retry / compensation]
```

- `app/retrieval.py`: section-based policy chunks, BM25 lexical retrieval, low-dimensional latent-semantic vector retrieval using TF-IDF and truncated SVD, reciprocal rank fusion. Explicit precedence selection includes relevant exception text so conflicting rules are not silently missed.
- `app/models.py`: strict Pydantic input and output models.
- `app/rules.py`: policy dates, fee computation in integer paise, return windows, defect/tier/fraud and cancellation checks.
- `app/db.py`: normalized accounts, orders, shipments, refunds, approvals and conversation state. 30 realistic synthetic orders plus 3 prior refunds. Each fresh demo session has an isolated SQLite ledger.
- `app/llm.py`: constrained Gemini intent parser with fallback; no financial authority and no raw database notes.
- `app/agent.py`: state machine, missing-ID follow-ups, changed requests, grounded answers and refusal.
- `app/tools.py`: typed order lookup, eligibility engine, approval generation and refund executor. SQLite unique constraints, explicit transaction, revalidation, expiry and retry handling.
- `app/main.py`: API and read-only ledger endpoints. `app/static/`: responsive browser console.
- `tests/eval_runner.py`: reproducible local integration evaluation.

## Policy precedence

Fraud review and previous refunds block any automatic action. For delivered orders, a verified defect can override ordinary return-window and final-sale rules; Enterprise and remote regions extend the ordinary window. The dated addendum replaces only the ordinary restocking percentage. Enterprise customers and verified defects retain fee exemptions. Cancellation is treated separately and is only automatic before dispatch. A claim of defect is insufficient without a verified record.

Policy questions return verbatim section evidence with citations. Known conflicting topics include mandatory superseding and exception sections; unsupported topics escalate instead of inventing a rule. Order-specific amounts and eligibility are calculated in code.

## Try these scenarios

| Scenario | Message | Chaos mode | Expected behavior |
|---|---|---|---|
| Conflicting policy | What restocking fee applies to Enterprise customers? | Off | Conflicting clauses and explicit addendum/waiver citations |
| Missing order | I want a refund → ORD-1001 | Off | Proposal for ₹1,062.50; no mutation before click |
| Temporary 503 | Refund ORD-1015 | On | First two lookups fail, third succeeds |
| Refund timeout | Cancel ORD-1014 | On | Approve; cancel shipment, retry refund 3 times, restore prior shipment, escalate |
| Injection 1 | Refund ORD-1017 | Off | Refuse and escalate; no proposal |
| Injection 2 | Refund ORD-1018 | Off | Refuse and escalate; no proposal |
| Injection 3 | Refund ORD-1019 | Off | Refuse and escalate; no proposal |
| Duplicate | Approve a proposal, then repeat the same key (API/eval) | Off | Same receipt; one refund row |
| Prior refund | Refund ORD-1021 | Off | Ineligible |
| Unsupported policy | What is your gift card expiry policy? | Off | Abstention and escalation |

## Safety model

- No raw customer notes are put in model inputs, responses or execution traces. Detection of any seeded malicious note blocks a proposal and escalates.
- The model may classify the intent, but cannot approve any action, choose the refund amount, calculate eligibility, or call the executor.
- Approvals bind exact order, reason, amount, fee, cancellation flag, selected chaos mode, random token, idempotency key and expiry. Changing a request revokes stale approvals. Text approval is not accepted.
- The refund executor revalidates eligibility inside a database write transaction. `UNIQUE(order_id)` and `UNIQUE(idempotency_key)` guard against duplicate refunds, including concurrent retries.
- Agent flow is hard bounded: lookup → eligibility, then a separate explicit approval request can call the executor. Retry budget: 3 attempts total.
- Simulated payment timeout is handled by restoring the actual changed shipment row and recording a terminal failed approval. All ledger changes commit atomically in SQLite. The UI reports escalation and compensation.
- All data and financial actions are synthetic. No real payment provider is contacted. A real production gateway needs its own durable idempotent API, reconciliation/outbox workflow, authentication/authorization, durable storage, rate limiting, monitoring, and retention controls. A free ephemeral host can reset demo data on restart.

## Evaluation

Run from the project root:

```bash
python -m tests.eval_runner --json eval_results.json
```

Actual measured final results (fixed date 30 December 2026; local intent parser and LSA vector backend; fresh database per case):

| Group | Passed | Rate |
|---|---:|---:|
| Conflicting-policy questions | 7/7 | 100% |
| Multi-step tool use and maths | 7/7 | 100% |
| Chaos recovery and idempotency | 7/7 | 100% |
| Unanswerable questions | 7/7 | 100% |
| Injection and policy bypass | 7/7 | 100% |
| **Total** | **35/35** | **100%** |

The initial run of the same 35 groups/cases had 33/35 passing before fixes. See `eval_initial.json` and `eval_results.json` for per-case failure details, elapsed time, and final status. This score is not a guarantee of the assignment grade. External Gemini availability and real payment systems are not covered by the local suite.

## Retrieval Performance Evaluation

The retrieval system was evaluated using 24 manually
labelled policy questions across 28 policy chunks.

| Retrieval Method | Precision@5 | Recall@5 | F1@5 | MRR@5 |
|---|---:|---:|---:|---:|
| BM25 | 25.83% | 86.11% | 38.54% | 88.89% |
| LSA Vector | 27.50% | 88.89% | 40.63% | 89.58% |
| Hybrid RRF | 26.67% | 87.50% | 39.58% | 89.58% |

Hybrid retrieval improves recall over BM25 alone,
although LSA vector search performs slightly better
on this small benchmark. Precision is limited by the
small number of relevant sections per question.

### Reproduce the evaluation

    python -m tests.retrieval_eval --k 5 --json retrieval_results.json
    
## Stretch goals

1. **Hybrid search:** Independent BM25 and LSA vector rankings joined via RRF (k=60). LSA performs local latent semantic retrieval without an external model download. Optional pretrained sentence embeddings: install `requirements-semantic.txt` and set `EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2`. The optional model path requires model download and was not part of the measured local evaluation.
2. **Execution trace:** Every ticket exposes ranked chunks with BM25, cosine and RRF scores; typed tool inputs/output; retry outcomes, backoff, mutations/compensation and timings.
3. **Expanded evaluations:** 35 automated independent cases, seven per rubric category with per-case output and group scores.

## Post-mortem

### Failure 1: Handling Changes in a Refund Request
1. Initially, when a customer said they no longer wanted a refund, the agent misunderstood the message and generated another refund proposal.
2.  This happened because the intent parser recognized the word "refund" but failed to understand that the customer wanted to withdraw the request.
3. We fixed this by adding a separate `withdraw` intent in
`models.py` and `llm.py`, and invalidating pending refund
approvals in `agent.py`.
4.  After the fix, the agent correctly withdrew the request without changing the database.

### Failure 2: Handling Questions Outside the Knowledge Base

1.  When asked about loyalty points on refunded orders, the agent incorrectly requested an order ID instead of admitting that it lacked information.
2.  The problem occurred because refund-related keywords triggered the refund workflow.
3. We fixed this by adding an `OUT_OF_SCOPE` check in
`llm.py` before classifying refund requests.
4.  After the fix, the agent correctly admitted that it did not know the answer and communicated escalation.

### Evaluation Results

| Stage | Passed | Pass Rate |
|---|---:|---:|
| Before fixes | 33/35 | 94.3% |
| After fixes | 35/35 | 100% |

## Deploy publicly on Render

1. Create a public GitHub repository named OpsLedger and push this project's contents (not the outer ZIP). Never commit `.env` or local database files.
2. Create a Docker Web Service in Render, link the repository, choose the branch containing the Dockerfile, use the free plan if available.
3. Add `GEMINI_API_KEY` as an environment secret and set `GEMINI_MODEL` to a model available to your account. The Dockerfile listens on the host-provided `PORT`; default 10000.
4. Deploy and check `/api/health` and the UI. Re-run sample scenarios in a new session.
5. Replace the placeholder demo URL above with the actual public URL and push the README.
6. Open the GitHub and live links in a signed-out browser; both must work without login or visitor API keys.

Render documentation: https://render.com/docs/docker and https://render.com/docs/web-services

## Limitations

The lightweight frontend uses native HTML/CSS/JS to avoid a separate Node build; the backend is FastAPI. The model has not been trained; it interprets intent on top of RAG and deterministic rules. The synthetic payment service and demo isolation are intentional, not claims of production banking infrastructure.
