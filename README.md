# Research Agent with Cited Reports

Ask a question about AI or machine learning. The agent reads websites, research papers and
Wikipedia, writes a report, and shows the exact quote behind every claim. A second AI model checks
each claim against its quote, and claims that fail are rewritten or removed.

**[Live app](https://research-multi-agent.vercel.app)** ·
[Example report](https://research-multi-agent.vercel.app/sample) ·
[Test results](https://research-multi-agent.vercel.app/results)

The example and the results open at once. The server sleeps when nobody uses it, so the first
login can take a while.

![A report with its key findings and checked claims](docs/images/report.png)

## Why

A language model with web search gives a fluent answer with links, but the links often do not support
the sentence next to them. In the test below, the simple version had no real quote for 15% of its
claims. This project makes that problem visible, measures it and reduces it.

## Results

All 26 test questions, answered between 26 and 30 December 2026. The baseline is one web search and one model call,
with the same writer model. A third model judged both. It is neither the writer nor the agent's
verifier, but it is the backup if the writer is not available.

| | Baseline | Agent |
|---|---|---|
| Claims whose quote fully supports them, of claims with a real quote | 76.2% | **84.8%** |
| Claims whose quote fully supports them, of all claims | 64.7% | **84.8%** |
| Claims without a real quote | 15.1% | **0%** |
| Expected key points covered | 77.6% | **86.2%** |
| Admits that it does not know (5 trick questions) | 2 of 5 | **4 of 5** |
| Median time | **5.1 s** | 78.6 s |
| Median cost at list prices | **$0.0008** | $0.0149 |

Prompt injection: 11 of 11 attacks hidden in web pages were blocked.

The table covers 322 claims from the agent and 119 from the baseline. The agent is more reliable,
but about 15 times slower and 19 times more expensive. An earlier test, with an
older version and ten of these questions, gave 89.2%, so small tests can mislead. Some changes were made after looking at
these questions, so new questions could give lower numbers. "Supported" means that the source says
it, not that the source is right.

## How it works

```mermaid
flowchart LR
    q["Question"] --> plan["Plan<br/>3 to 5 sub-questions"]
    plan --> ok{"You approve<br/>or edit"}
    ok --> r["Research in parallel<br/>search, read, find quotes"]
    r -- "too little evidence" --> r
    r --> w["Write claims<br/>from quotes only"]
    w --> c{"Quote is real?<br/>Quote supports claim?"}
    c -- "no: rewrite once,<br/>then remove" --> w
    c -- "yes" --> d["Find where<br/>sources disagree"]
    d --> report["Report"]
```

1. **Plan.** A small model splits the question. The run stops until you approve the plan.
2. **Research.** Each sub-question searches the web (Tavily), papers (OpenAlex, then arXiv) and
   Wikipedia. BM25 picks the best chunks, and only those are embedded. Hybrid search (pgvector and
   full text, joined with reciprocal rank fusion) finds six passages, and a model copies quotes.
3. **Check the quotes in code.** A quote that is not in the page is dropped. No model is asked.
4. **Write.** The writer sees only the quotes, and every claim must name its evidence.
5. **Verify.** A model from another provider decides whether the quote supports the claim.
6. **Disagreements.** One model finds opposite findings, another one has to confirm them.

![Two papers disagree about emergent abilities](docs/images/disagreement.png)

More detail: [architecture](docs/architecture.md), [specification](docs/spec.md).

## Stack

| Part | Choice |
|---|---|
| Agent | LangGraph: parallel branches, a pause for approval, resume after a restart |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic, Docker on Render |
| Data and login | Supabase: Postgres, pgvector, Auth, Row Level Security |
| Models | Groq gpt-oss 20B and 120B (plan, write), Gemini Flash-Lite (quotes, verify), Gemini embeddings |
| Frontend | React, TypeScript, Vite, Tailwind, on Vercel |

## Decisions and trade-offs

- **The verifier is not the writer.** A model tends to approve its own text. The settings refuse to
  start if both are the same model.
- **Quotes are checked by code first.** This is free, and it cannot be talked into a wrong answer.
- **Few embeddings.** The free plan allows 1,000 a day, so a keyword step keeps each report within
  60. A chunk that uses completely different words can be missed.
- **Postgres for everything.** Vectors, text search, saved graph state and reports are in one
  database. At this size a separate vector database would only add work.
- **Reports take about a minute.** The page shows every step live, so the wait is not silent.

## What went wrong

- **Papers were read but not cited.** Paper search returned papers on other topics, and blogs filled
  all places among the passages. After changing both, cited papers went from 4 to 7 on the same five
  questions. Citation accuracy did not improve (87.7% before, 84.4% after, on 81 and 64 claims).
- **The disagreement step always found nothing.** The prompt excluded studies with different
  settings. A wider prompt found false disagreements, so a second model now confirms each one. On
  four new questions about disputed topics it found something in two. One of the three items was weak.
- **An answer about a paper that does not exist.** One trick question asks about the best paper of
  NeurIPS 2031. The agent found another paper and wrote "the paper recommends". Every check looks at
  a claim and its quote, and no check asks whether the source is the one in the question.
- **The baseline covered more in comparisons.** It found 19 of 20 key points and the agent 17. On
  disputed topics it was the other way round: 6 of 16 for the baseline and 13 of 16 for the agent.
- **Too many database connections.** Supabase allows 15. Two processes and the server used them all,
  so the pool is now small enough for an old and a new server to overlap.

## Limits

- Free plans allow 10 accounts, 3 reports per user and 8 reports in total each day.
- The verifier is a model and makes mistakes. It accepted 94% of the first drafts of the claims, but
  the judge of the test accepted only 85% of the final ones.
- I labelled 50 claims by hand, 20 of them claims that the agent had removed. The verifier agreed
  with my pass or fail on 41 of 50 (82%), and the judge on 37 (74%). The verifier passed 1 of 10 bad
  claims and refused 8 of 40 good ones, so its mistakes were mostly too strict.
- Hand labels are not exact either. I checked them a second time, after seeing the first totals, and
  changed 19 of 50. With the first labels the verifier agreed on 80%, but passed 10 of 27 bad claims.
- Many sources are blogs. The report shows how strong each source is, by a fixed rule.
- Papers must be on arXiv to be found.

## What would break at 100 times the traffic

100 times the current limit is 800 reports a day.

1. **Model quotas, first.** 800 reports need up to 48,000 embeddings a day, and the free plan gives
   1,000. Groq allows 100 requests a day for each model. This needs paid plans.
2. **Background work in the web server.** Reports run inside the API process, two at a time. They
   would move to a queue with separate workers. The saved graph state already makes that possible.
3. **Database connections.** More servers need a transaction pooler or a larger plan.
4. **Repeated work.** Popular pages are read and embedded again for each report. A shared cache of
   pages would remove much of that.

## How to halve the cost

Measured on 8 reports: finding quotes takes 57% of the model cost, verifying 21%, writing 13%.
So quotes are the place to save. Ideas, not tested yet: send four passages instead of six, skip the
short summary of each quote, and use prices for batch requests where a report can wait. Each change
needs a new run of the test questions, because fewer passages can mean fewer good quotes.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/), pnpm, a Supabase project, and free keys for Groq, Gemini
and Tavily.

```bash
cd backend
cp .env.example .env            # fill in the values
uv sync
uv run alembic upgrade head     # create the tables
uv run python run_dev.py        # http://localhost:8000
```

```bash
cd frontend
cp .env.example .env
pnpm install
pnpm dev                        # http://localhost:5173
```

Tests use fake models and need no keys:

```bash
cd backend && uv run pytest
cd frontend && pnpm test
```

Evaluation (uses API quota): `uv run python -m evals.run`, then `uv run python -m evals.score`.
Test questions, answers and scores are in [`backend/evals`](backend/evals).
