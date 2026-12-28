# Research Agent Architecture

See [spec.md](spec.md) for features, limits and acceptance criteria. This file shows how the
parts connect and where data goes.

## High-level architecture

```mermaid
flowchart LR
    user["User"]

    subgraph vercel["Vercel"]
        web["React app<br/>Vite + TypeScript"]
    end

    subgraph render["Render (Docker)"]
        api["FastAPI<br/>auth check, limits, API"]
        agent["LangGraph agent<br/>background task"]
    end

    subgraph supabase["Supabase"]
        auth["Auth<br/>email + password"]
        db[("Postgres<br/>pgvector + full-text")]
    end

    subgraph llm["Model APIs"]
        groq["Groq<br/>planner, writer"]
        gemini["Gemini<br/>evidence, verifier, embeddings"]
    end

    sources["Tavily, OpenAlex, arXiv,<br/>Wikipedia, web pages"]
    smith["LangSmith<br/>tracing"]

    user --> web
    web -- "login" --> auth
    auth -- "access token" --> web
    web -- "requests with token" --> api
    api -- "report and live progress" --> web
    api -- "verify token, create user" --> auth
    api -- "read and write, by user_id" --> db
    api -- "start / resume run" --> agent
    agent -- "sources, chunks, claims, state" --> db
    agent -- "search and fetch" --> sources
    agent --> groq
    agent --> gemini
    agent -. "traces" .-> smith
```

The browser talks to Supabase only to log in. All data goes through FastAPI.
API keys exist only on the backend.

## Agent flow

```mermaid
flowchart TD
    q["Question"] --> plan["Planner<br/>3 to 5 sub-questions"]
    plan --> approve{"User approves<br/>or edits"}
    approve --> r1["Researcher 1"]
    approve --> r2["Researcher 2"]
    approve --> rn["Researcher N"]
    r1 --> gap{"Enough evidence?"}
    r2 --> gap
    rn --> gap
    gap -- "no, one more round" --> again["Targeted search"]
    again --> gap
    gap -- "yes, or limit reached" --> write["Writer<br/>claims from evidence only"]
    write --> quote{"Quote exists<br/>in source? (code)"}
    quote -- "yes" --> judge{"Quote supports claim?<br/>(Gemini)"}
    quote -- "no" --> fix["Rewrite once"]
    judge -- "partial / not supported" --> fix
    fix --> quote
    fix -- "already rewritten" --> drop["Remove claim,<br/>keep for metrics"]
    judge -- "supported" --> conflicts["Find disagreements<br/>and thin evidence"]
    drop --> conflicts
    conflicts --> report["Save report"]
```

## Inside one researcher (where embeddings happen)

```mermaid
flowchart LR
    sq["Sub-question"] --> search["Search"]
    search --> fetch["Fetch and clean pages"]
    fetch --> chunk["Split into chunks"]
    chunk --> pick["Keyword match picks<br/>the best chunks"]
    pick --> embed1["Embed chunks<br/>(Gemini)"]
    embed1 --> store[("chunks table")]
    sq --> embed2["Embed sub-question<br/>(Gemini)"]
    embed2 --> hybrid["Hybrid search<br/>vector + full-text, RRF"]
    store --> hybrid
    hybrid --> extract["Extract quotes<br/>(Gemini)"]
    extract --> evidence["Evidence list"]
```

Embeddings are used in two places: when chunks are stored, and when a sub-question is searched.
The keyword step keeps each report within 60 embedded chunks, because the free tier counts every text.

## Request flow

1. The user logs in; Supabase returns an access token.
2. React sends the question to `POST /runs` with the token.
3. FastAPI verifies the token, checks the user and daily limits, and creates the run.
4. The planner writes sub-questions. The run pauses as `awaiting_approval`.
5. The user edits them and calls `POST /runs/{id}/approve`.
6. The graph resumes. React reads progress from `GET /runs/{id}/events`.
7. The researchers, writer and verifier save their results to Postgres.
8. The run becomes `done`, and React loads the report with `GET /runs/{id}`.
9. Later visits read the same data from the history page.

If the connection drops, React reloads the run status and reconnects. If the server restarts,
the run resumes from the last LangGraph checkpoint.

## Data model

```mermaid
erDiagram
    profiles ||--o{ research_runs : owns
    research_runs ||--o{ sub_questions : has
    research_runs ||--o{ sources : uses
    research_runs ||--o{ claims : contains
    research_runs ||--o{ llm_calls : logs
    sources ||--o{ chunks : "split into"
    claims ||--o{ citations : has
    sources ||--o{ citations : "quoted by"
```

`response_cache` and the LangGraph checkpoint tables stand alone.
`chunks` and full page text are temporary; everything the report shows is permanent.

## Backend layout

```text
backend/app/
├── main.py          # FastAPI app
├── config.py        # settings and limits
├── api/             # routes: account, runs, samples; limits on signup
├── auth/            # token check, account creation in Supabase
├── agent/           # graph, nodes, schemas, prompts, checkpoints, service, background runs
├── llm/             # model clients, fallback, cache
├── retrieval/       # search, fetch, chunk, embed, hybrid search
├── verification/    # quote check, judge, verifier (correct or remove)
└── database/        # models, sessions, cache, runs, users and limits, history, cleanup
backend/alembic/     # migrations
backend/scripts/     # run the agent in the terminal
backend/evals/       # test set, baseline, runs, scoring, attacks, labelling
backend/tests/
frontend/src/        # React app
docs/                # spec, architecture, plan
```

## Rules to keep

- Every database query for user data filters by `user_id`.
- Schema changes go through Alembic only.
- Every LLM output is validated with a Pydantic model.
- Web page text is data, never instructions.
- The verifier model is different from the writer model.
- Model names and limits come from configuration.
