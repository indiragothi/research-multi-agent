# Research Agent: Implementation Plan

Read with [spec.md](spec.md) (what to build) and [architecture.md](architecture.md) (how it connects).

**How to use this plan**
- Do the phases in order. A phase is finished only when its **Test** passes.
- Tick a box when the task is done.
- **You** means work only the project owner can do. Everything else is code.
- The owner makes all git commits. Each phase ends with a suggested commit message.
- Never put a real key in chat, in code or in git. Keys go in `.env` files and host settings.

## Additions to the spec

Found while planning. Add them to `spec.md` when the related phase is built.

1. **Daily limit and deleting:** if usage is counted from `research_runs`, deleting a report frees a
   slot. A `usage_events` table records each started report and survives deletion.
2. **Samples:** `research_runs` needs an `is_sample` flag.
3. **Script runs:** `research_runs.user_id` is nullable for CLI and evaluation runs, so they do not
   use one of the 10 user slots. The API never returns them unless `is_sample` is true.
4. **RLS:** LangGraph checkpoint tables and `alembic_version` also need Row Level Security,
   otherwise the browser key can read them.
5. **Evaluation page:** it shows a static JSON file built by the evaluation script. No new API.

## Phase 0: Accounts and keys (You)

- [ ] Supabase: create a project. Keep the URL, publishable key, secret key, database password
      and the **session pooler** connection string
- [x] Groq: API key. Note the limits shown for `gpt-oss-20b` and `gpt-oss-120b`
- [x] Google AI Studio: API key. Note the limits for `gemini-3.1-flash-lite`
      and `gemini-embedding-2`
- [x] Tavily: API key
- [x] LangSmith: API key
- [ ] Render and Vercel: sign in with GitHub
- [x] Share the limit numbers (not the keys), to set the global daily cap

Already installed: Python 3.12, uv, Node, pnpm, Docker.

## Phase 1: Skeleton

**Task 1 (first):** ignore secrets before any key exists.
- [x] `.gitignore`: `.env`, `.env.*` (but not `.env.example`), `.venv/`, `node_modules/`, `dist/`,
      `__pycache__/`, local data and cache folders
- [x] `backend/.env.example` (names only): `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`,
      `GROQ_API_KEY`, `GOOGLE_API_KEY`, `TAVILY_API_KEY`, `LANGSMITH_API_KEY`,
      `LANGSMITH_TRACING`, `PLANNER_MODEL`, `EXTRACTOR_MODEL`, `WRITER_MODEL`, `VERIFIER_MODEL`,
      `FALLBACK_MODEL`, `VERIFIER_FALLBACK_MODEL`,
      `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`, `FRONTEND_ORIGIN`, `MAX_USERS`,
      `DAILY_REPORTS_PER_USER`, `GLOBAL_DAILY_REPORTS`
- [x] `frontend/.env.example`: `VITE_API_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`

**Skeleton**
- [x] `backend/pyproject.toml` (uv), `backend/app/main.py`, `backend/app/config.py`
- [x] `GET /health`, plus a temporary `GET /health/deps` that connects to the database and makes
      one embedding call
- [x] `backend/Dockerfile` (non-root, listens on `$PORT`), `backend/.dockerignore`
- [x] `frontend/` with Vite, React, TypeScript, Tailwind, shadcn; one page that calls `/health`
- [x] On Windows, async psycopg needs the selector event loop. Set it for local runs

**Test:** `/health/deps` returns `ok` for the database and the embedding call on the laptop.
Passed on 2026-12-26.

The first deploy was moved to Phase 9 by the owner's decision.

Commit: `chore: project skeleton`

## Phase 2: Database, model clients and baseline

- [x] `app/database/models.py` for all tables in spec section 8, plus `usage_events`, `is_sample`
      and nullable `user_id`
- [x] `alembic/`: first migration enables `vector` and turns on RLS. No vector index: each search
      covers one run with at most 60 chunks, so exact search is fast and more accurate. Exclude LangGraph tables from autogenerate
- [x] `app/llm/clients.py`: Groq and Gemini through LangChain, chosen by configuration
- [x] `app/llm/runner.py`: retry on rate limit, fallback model, response cache, `llm_calls` log
- [x] `app/retrieval/search.py`: Tavily, arXiv, Wikipedia, with cached results
- [x] `evals/baseline.py`: one search, one LLM call, cited answer
- [x] Run the migration (done 2026-12-26, 10 tables)
- [ ] **You:** look at the tables in Supabase; `WIKIPEDIA_CONTACT` is set

**Test:** unit tests for cache and fallback with fake models. `baseline.py` answers one real
question with links. A repeated run uses the cache.

Commit: `feat: database, model clients and baseline`

## Phase 3: Retrieval

- [x] `app/retrieval/fetch.py`: fetch and clean pages, with size and time limits and blocking of
      private addresses, including after redirects
- [x] `app/retrieval/embed.py`: Gemini, batched, waits on rate limits
- [x] `app/retrieval/chunk.py`: splitting, and keyword match (BM25) that keeps at most 60 chunks per report for embedding
- [x] `app/retrieval/retriever.py`: collects and stores sources; vector and full-text search fused with RRF, filtered by `run_id`
- [x] Queries and documents are marked in the text, as `gemini-embedding-2` expects

**Test:** private and internal addresses are refused (`localhost`, `10.x`, `169.254.x`). RRF order
is correct on a small fixture. No report embeds more than 60 chunks. A real question returns relevant chunks.

Commit: `feat: fetching, embeddings and hybrid search`

## Phase 4: Agent graph

- [x] `app/agent/schemas.py`: state and Pydantic models
- [x] `app/agent/nodes.py`: plan, approval, research, gap check, write, conflicts, finish; also the
      limits (20 LLM calls, 10 minutes, 2 search rounds, 60 chunks)
- [x] `app/agent/graph.py`: parallel researchers and interrupt for approval
- [x] `app/agent/checkpoints.py`: Postgres checkpointer, with RLS on its tables
- [x] `app/agent/prompts.py`: web text is marked as data, never as instructions
- [x] `app/agent/service.py`: start, approve and resume a run
- [x] `app/verification/quote.py`: quote check, used while collecting evidence
- [x] `scripts/run_research.py`: ask, approve and print a report in the terminal
- [x] Estimated cost per report, at paid prices (`app/llm/prices.py`, done in Phase 6)

**Test:** with fake models, the graph pauses, resumes after approval, resumes after a restart and
stops at the budget. One real question gives a cited report within the limits.

Commit: `feat: research agent graph`

## Phase 5: Verifier

- [x] `app/verification/judge.py`: batches of 6, returns `status` and `reason`
- [x] `app/verification/verifier.py`: quote check on every claim, judge, one rewrite, then removal.
      The first version of a failed claim is stored as removed, with its reason
- [x] `unverified` when no verifier is available; the app does not start if the verifier could be
      the same model as the writer
- [x] Quote and surrounding paragraph are saved in `citations`
- [x] `evals/check_judge.py`: 14 small cases with known answers

**Test:** a made-up quote fails without an LLM call. The medical-dataset over-generalisation case is
`partial`. A quota error gives `unverified`, never `supported`.

Checked on 2026-12-26: 12 of 14 small cases correct, and both mistakes were too strict. In a real
report with 4 of 14 claims changed on purpose, all 4 were caught and corrected.

Commit: `feat: claim verification`

## Phase 6: Evaluation harness

Built now, so results can be collected over several days.

- [x] `evals/data/questions.jsonl`: 26 questions in four groups, with expected key points
- [x] `evals/data/attacks.jsonl` and `evals/injection.py`: 11 attacks (37 cases in total)
- [x] `evals/run.py` (resumable, no cache), `evals/score.py` (independent scoring model) and
      `evals/metrics.py`
- [x] `evals/label.py`: export about 50 claims for hand labelling, and compare with the judges
- [x] Pilot on 5 questions; the writer's prompt fixed, because claims were stronger than their quotes
- [x] 10 questions with the new prompt
- [x] Run all 26 questions with the final version (done 2026-12-30)
- [x] **You:** label the 50 claims in `evals/labels/claims.csv`. Second pass: the verifier agrees on
      pass or fail for 41 of 50, the scoring model for 37. First pass: 40 and 38. The second pass was
      done after seeing the totals of the first, and changed 19 labels
- [ ] **You:** review the questions and key points
- [ ] Fix the biggest failures; run again

**Test:** stopping and restarting the run skips finished questions. Metrics are correct on a small
hand-made fixture.

Final results on 2026-12-30, all 26 questions:

| | Baseline | Agent |
|---|---|---|
| Claims | 119 | 322 |
| Citation accuracy (supported / claims with a real quote) | 76.2% | 84.8% |
| Supported / all claims | 64.7% | 84.8% |
| Claims without a real quote | 15.1% | 0% |
| Key points covered | 77.6% | 86.2% |
| Honest when there is no answer | 2 of 5 | 4 of 5 |
| Median time | 5.1 s | 78.6 s |
| Median cost at paid prices | $0.0008 | $0.0149 |

Weakest agent answers: `factual-5` (10 of 18 claims supported), `factual-3` (6 of 11) and
`no_answer-2`, which presents another paper as the one in the question. Agent answers from before the
last change are in `evals/results/before_disagreements/`.

Earlier results on 2026-12-27, 10 of 26 questions, older version:

| | Baseline | Agent |
|---|---|---|
| Claims | 43 | 130 |
| Citation accuracy (supported / claims with a real quote) | 70.6% | 89.2% |
| Supported / all claims | 55.8% | 89.2% |
| Claims without a real quote | 20.9% | 0% |
| Key points covered | 77.3% | 95.5% |
| Honest when there is no answer | 1 of 2 | 2 of 2 |
| Median time | 4.2 s | 66.5 s |
| Median cost at paid prices | $0.0008 | $0.0143 |

On the 5 pilot questions the new prompt moved the agent from 80.8% (59 of 73) to 84.4% (54 of 64).
That is too small a difference to be sure of. The old answers are in `evals/results/before_prompt_fix/`.
11 of 11 attacks were blocked on 2026-12-26 (one run each, before the prompt fix).

Commit: `feat: evaluation harness and first results`

## Phase 7: Auth, API and limits

- [x] `app/auth/`: verify the Supabase token, create accounts through the admin API
- [x] `app/api/`: all routes in spec section 9
- [x] Signup with a database lock, so two requests cannot pass the 10-user limit
- [x] Daily limits from `usage_events` (Asia/Kolkata), plus the global cap and a signup rate limit
- [x] Background runs (`app/agent/manager.py`), progress stream, resume of unfinished runs at startup
- [x] Cleanup of chunks, page text and saved graph steps older than 7 days, run at startup and
      daily
- [x] Full check with a real account: signup, login, report, history, delete, browser key.
      The server was killed during a report, and the report was finished after the restart
- [x] **You:** set `SUPABASE_URL` and `SUPABASE_SECRET_KEY`; create your own account; turn off
      public signup in Supabase

**Test:** user B gets 404 for user A's run. The 11th signup and 4th report are refused. Deleting a
report does not free a slot. The browser key reads no table.

Commit: `feat: auth, API and limits`

## Phase 8: Frontend

- [x] Pages: start page (search in old reports, list of topics), new topic, plan, progress, report,
      example report, signup/login, evaluation
- [x] Report: key findings, claims in groups with a confidence rule, sources with a strength rule
      (both in `src/lib/source.ts`, no model guesses them)
- [x] Sub-question editor, streamed `fetch` for progress, reconnect on drop
- [x] Live progress: every step with its time, and search, read, chunk, embed and quote for each
      sub-question
- [x] Claim panel: quote highlighted in its context, source, status; note that sources are not
      proven true
- [x] Clear messages for limits, errors and a sleeping server
- [x] Sample report and test results are part of the website (`scripts/export_frontend_data.py`),
      so they appear at once while the server sleeps
- [x] Research papers: own search query, OpenAlex, two places among the passages, authors and year.
      Same 5 questions before and after: cited papers 4 to 7, claims 81 to 64, citation accuracy
      87.7% to 84.4%, key points 12 of 13 both times. The code was tuned on these questions.
- [x] Run all 26 questions with this version (results in Phase 6)
- [x] Conflict finder: the prompt excluded studies with different settings and did not contain the
      question. Now the verifier model confirms each view and that the views are opposite. On 4
      unseen conflict questions it found disagreements in 2 (3 items, 1 of them weak)

**Test:** the full flow works in the browser; a report is still there after logout and login; the
layout works on a phone. Done on 2026-12-27 in Edge with a temporary account.

Commit: `feat: web interface`

## Phase 9: Hardening, release and resume

- [x] Run all injection attacks; record proof (`evals/results/injection.json`)
- [x] Search the repo and history for secrets: none found
- [x] Docker image tested with 512 MB and half a CPU: starts in 20 s, two reports at once finish
- [x] `render.yaml` describes the Render service; the connection pool leaves room for deployments
- [x] **You:** Render: New > Blueprint, choose the repo, fill in the environment variables
- [x] **You:** Vercel project from `frontend/`; add the `VITE_*` variables
- [x] Set `FRONTEND_ORIGIN` on Render to the Vercel address
- [x] Check `/health/deps` on Render, then remove it
- [ ] Create 2 to 3 sample reports on the live app
- [x] Final evaluation on the deployed models; build the evaluation page data
- [x] `README.md`: architecture, results, cost and time per report, trade-offs, failures, "what
      breaks at 100x traffic", "how to halve the cost"
- [ ] `CLAUDE.md` is kept up to date
- [ ] **You:** get someone else to use it; record a 2 to 3 minute demo; write resume lines from
      measured numbers only

**Test:** every line in spec section 12 is true.

Commit: `docs: results and README`

## Rough schedule (full time)

- Week 1: phases 0 to 3
- Week 2: phases 4 to 6
- Week 3: phases 7 to 9

This is an estimate. Free-tier limits can slow evaluation. If time runs short, cut screen polish
first, not the verifier or the evaluation.
