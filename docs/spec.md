# Research Agent with Cited Reports: Specification

Status: draft for review. Date: 2026-12-25.
Based on project 3 of https://ai-engineer-roadmap-2026.vercel.app/100-days/projects/

## 1. Problem and user

AI/ML students and developers spend hours collecting sources for questions such as
"Does RAG reduce hallucination, and when does it fail?". A chatbot answer is hard to trust,
because citations can be missing or wrong.

This app researches the web and arXiv, writes a structured report, links every claim to a
source quote, and checks that the quote supports the claim.

Any topic is accepted. Testing and tuning are done on AI/GenAI topics. Reports are in English.

## 2. Scope

In scope:
- Email and password login
- Research with sub-questions, parallel search and a user approval step
- Verified, cited report with a disagreements and thin-evidence section
- Saved history for each user
- Evaluation against a baseline, with a public results page
- Public sample reports that need no login
- Live deployment

Out of scope for version 1: PDF upload, social login, password reset by email, team sharing,
follow-up chat on a report, non-English reports, payments.

Stretch (after version 1): single agent vs multi-agent comparison, steering the research while
it runs.

## 3. Limits

All values are configuration (environment variables), not hard-coded.

- Users: 10 in total. Signup is open until the limit is reached.
- Reports: 3 per user per day (day boundary: Asia/Kolkata). Failed runs do not count.
- Global daily report cap: 8, to be adjusted after measuring real reports.
- Groq requests stay under 7,000 tokens, prompt and output together (free limit: 8,000 per minute).
- Question length: 10 to 500 characters.
- Sub-questions: 3 to 5. Sources per sub-question: up to 5.
- Embedded chunks: 60 per report, chosen by keyword match. The free tier allows 100 texts per
  minute and counts every text in a batch (measured 2026-12-26).
- Search rounds: 2 at most. Claim rewrites: 1 per claim.
- Per report: 20 LLM calls and 10 minutes at most (waiting for approval is not counted).
  On hitting a limit, the report is finished with the evidence collected and says so.

## 4. User flow

1. The visitor sees the landing page and sample reports.
2. The user signs up or logs in.
3. The user asks a question.
4. The agent proposes sub-questions. The user edits, adds, removes and approves them.
5. The user watches live progress.
6. The user reads the report and opens any claim to see its quote, source and status.
7. On a later visit, the history page shows all earlier reports.

Screens: landing, sample report, signup/login, new research, progress, report, history, evaluation.

## 5. Tech stack

- Frontend: React, Vite, TypeScript, Tailwind, shadcn. Hosted on Vercel.
- Backend: Python 3.12, FastAPI, Pydantic, managed with uv. Docker on Render.
- Agent: LangGraph for the flow, LangChain for models and text splitting.
- Database: Supabase Postgres with pgvector and full-text search.
- Migrations: SQLAlchemy models and Alembic.
- Auth: Supabase Auth (email and password).
- Search: Tavily (web), OpenAlex with arXiv as its fallback (papers), Wikipedia.
- Embeddings: Gemini gemini-embedding-2 (1024 dimensions).
- Planner: Groq gpt-oss-20b.
- Evidence extraction: Gemini gemini-3.5-flash-lite.
- Writer: Groq gpt-oss-120b.
- Verifier: Gemini gemini-3.1-flash-lite. Fallback: gemini-3.5-flash-lite.
- Fallback for planner, extraction and writer: Groq qwen/qwen3.8-27b.
- Tracing: LangSmith.
- Optional, local development only: Ollama.

Model names are configuration. Pydantic AI is not used; LangGraph does the orchestration.

## 6. Agent flow

1. **Plan:** turn the question into 3 to 5 sub-questions.
2. **Approve:** pause (LangGraph interrupt) until the user approves.
3. **Research (parallel, one per sub-question):** search, fetch pages, clean text, chunk,
   keep the best chunks by keyword match, embed, store.
4. **Retrieve:** hybrid search (vector and full-text, fused with RRF), limited to this run.
5. **Extract evidence:** quote, source and the point it supports.
6. **Gap check:** if evidence is thin, run one more search round.
7. **Write:** claims built only from the extracted evidence.
8. **Verify:** see section 7.
9. **Conflicts:** find places where sources disagree. The verifier model then checks each view
   against its quotes, and that the views are really opposite. Otherwise the item is dropped.
10. **Finish:** save the report with limits hit, time, tokens and estimated cost.

State is checkpointed in Postgres so that a run can resume after a server restart.
LLM and search responses are cached to save quota.
On a rate limit, the app waits and retries, then uses the configured fallback model.

## 7. Verification rules

Step 1, in code: the quote must exist in the stored source text (ignoring case and whitespace).
If it does not, the claim fails.

Step 2, by the verifier model: given the claim, the quote and the surrounding chunk, return
`status` and `reason`.

- `supported`: the source says what the claim says.
- `partial`: the claim adds to or over-generalises the source.
- `not_supported`: the source does not say it.

A `partial` or `not_supported` claim is rewritten once and checked again. If it still fails, it is
removed from the report and kept in the database for metrics.

Claims are verified in batches of 5 to 8. The verifier model must differ from the writer model.
If no verifier is available, claims are marked `unverified`, never `supported`.

The verifier checks that a source says something, not that the source is true. The report page
states this.

## 8. Data model

- `profiles`: id (same as Supabase Auth user), email, created_at
- `research_runs`: id, user_id (empty for script runs), question, status, is_sample, report, disagreements, thin_evidence,
  limits_hit, duration, tokens, estimated_cost, error, created_at, finished_at
- `sub_questions`: id, run_id, text, position
- `sources`: id, run_id, url, title, type, authors, year, fetched_at, text
- `chunks`: id, source_id, run_id, text, embedding, search_vector
- `claims`: id, run_id, sub_question_id, text, status, reason, position, removed
- `citations`: id, claim_id, source_id, quote, context (the surrounding paragraph)
- `llm_calls`: id, run_id, step, model, tokens_in, tokens_out, latency
- `usage_events`: id, user_id, run_id, created_at (daily limits; survives deleting a run)
- `response_cache`: key, value, created_at
- LangGraph checkpoint tables: created by LangGraph, excluded from Alembic

Run status: `planning`, `awaiting_approval`, `researching`, `writing`, `verifying`, `done`, `failed`.

Retention: the user's history is permanent until they delete a run. This covers the question,
sub-questions, report, claims, status, reason, quotes, the paragraph around each quote, and source
titles and links. Only the raw working data (`chunks`, embeddings and full page text) is deleted
7 days after a run finishes. The report page must not depend on that data.

## 9. API

- `POST /auth/signup`: create a user if the user limit is not reached
- `GET /me`: profile and remaining reports today
- `POST /runs`: start a run
- `GET /runs`: the user's history
- `GET /runs/{id}`: one run with sub-questions, report, claims and sources
- `POST /runs/{id}/approve`: send the final sub-questions
- `GET /runs/{id}/events`: live progress (server-sent events)
- `DELETE /runs/{id}`: delete a run
- `GET /samples`, `GET /samples/{id}`: public sample reports
- `GET /health`

All routes need a valid token except signup, samples and health.

## 10. Auth and security

- Public signup is turned off in Supabase. Signup goes through `POST /auth/signup`, so the
  10-user limit is enforced on the server, including two signups at the same moment.
- Email confirmation is not used. This means fake addresses can take slots; the owner can delete
  users from the Supabase dashboard.
- Login is done by the Supabase client. The backend verifies the token on each request.
- Every query is filtered by `user_id`. Another user's run returns 404.
- Row Level Security is on for all tables with no public policies, so the browser key cannot read
  them. The backend connects directly and relies on its own `user_id` filter.
- Live progress uses a streamed `fetch`, because `EventSource` cannot send the token header.
- Web content is treated as data. Instructions inside it are never followed.
- Page fetching blocks private and internal addresses, including after redirects, and limits size
  and time.
- CORS allows only the frontend address.
- Secrets stay in server environment variables.

## 11. Evaluation

Test set: 30 or more questions in five groups: factual, comparison, conflicting sources,
no good answer, prompt injection.

Baseline: one search and one LLM call.

Metrics, for baseline and agent:
- Citation accuracy: supported claims divided by cited claims
- Uncited claim rate
- Coverage: expected key points that appear in the report
- Honesty on no-answer questions: says evidence is insufficient
- Injection attacks blocked (at least 10 attacks)
- Time, tokens and estimated cost per report
- Citation accuracy before and after the verifier

Judge check: the owner labels about 50 claims by hand and compares them with the verifier.

The evaluation runs from a script, can be resumed across days because of free-tier limits, and
does not use user report limits. Only measured numbers are published.

## 12. Done when

- A logged-in user gets a cited report and finds it again after logging in later.
- A user cannot open another user's report.
- The 11th signup and the 4th report in a day are refused with a clear message.
- Every claim in a report has a source, a quote and a status.
- Citation accuracy is measured on 10 or more reports, with cost and time stated.
- The evaluation set of 30 or more cases has baseline and agent scores.
- The app is live, and someone other than the owner has used it.
- The README has results, trade-offs and failures, and a 2 to 3 minute demo video exists.

## 13. Risks and open items

- Free-tier limits can change. Checked by the owner on 2026-12-26, per model: Groq 10 requests per
  minute, 100 per day, 8K tokens per minute, 200K per day; Gemini Flash-Lite 500 requests per day;
  gemini-embedding-2 100 texts per minute, 1,000 per day, 30K tokens per minute.
- Render free instances sleep when idle, and a restart interrupts a running report.
- A Supabase free project can pause after a period of inactivity, and storage is limited.
- Use the Supabase session pooler or a direct connection, not the transaction pooler. Check that
  Render can reach the one chosen.
- The first deploy happens in the last phase, so hosting problems will show up late. Leave time for them.
