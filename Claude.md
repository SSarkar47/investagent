markdown# CLAUDE.md

Project context for AI assistants working on this codebase. Read this first before suggesting changes.

## Project: invest-agent

A personal investment research assistant. Built for one user (the repo owner) to support personal portfolio decisions on Indian equities, ETFs, gold, and index funds. Not a product. Not advice. A research tool.

## Core philosophy

**The tool surfaces questions, not answers.** It extracts, structures, contextualizes, and flags. The user makes every decision. This framing is non-negotiable and shapes every design choice below.

**The LLM does language work. Python does math. The user does judgment.**
- LLM is good at: extraction from unstructured text, summarization with constraints, classifying tone and theme, finding contradictions across documents, structured output, narrating ratios in context.
- LLM is bad at: arithmetic, precise comparisons, causality, "is this expensive" without grounding, anything requiring finance knowledge it doesn't have for Indian small/mid-caps.
- Hard rule: the LLM never produces a number that wasn't given to it as input. Math is Python. Verdicts are the user's.

**Provenance is a first-class concern.** Every claim the system surfaces must be traceable to a source, with a confidence level and a claim type. Hallucinated or unattributable claims are bugs, not features.

**Personal use, never published.** The system never generates buy/sell signals, never produces a 1-10 score, never uses verdict language. Output framing is always "here is what I found, here is what supports a positive view, here is what supports a negative view, here is what would change the picture, you decide."

**Vertical slices over horizontal completeness.** Every phase ships an end-to-end working slice before adding the next layer. We never build the next phase before the current one is stable.

## Framework choices

- **LangGraph** for agent orchestration. Workflows are state machines, not chains. Used from Phase 1 in minimal form; fully realized by Phase 6.
- **LangSmith** for tracing, evals, prompt versioning, and observability. First-class from Phase 1 — not an afterthought. Every LLM call is traced.
- **MCP (Model Context Protocol)** for exposing data sources and inter-agent interfaces. Introduced in Phase 2 once the first scraper is proven.
- **Pydantic v2** for all data models, including the LangGraph state object.
- **SQLite** for the decision journal and run logs.
- **Cron / APScheduler** for daily scheduling; never inside LangGraph.
- **Plain Python** (httpx, BeautifulSoup, Playwright, Firecrawl) for scrapers.
- **Anthropic SDK directly.** No LangChain wrapper unless we find a specific utility we need.
- **FastAPI** for the HTTP layer.
- **pytest** for tests.

Things to NOT install:
- LangChain itself, unless a specific sub-package is needed for a utility
- Any "agent framework" that promises to do everything
- AutoGen, CrewAI (good frameworks, but the wrong abstraction layer for our needs)
- Vector DBs before we have a use case for one (Phase 4+)

## Architecture overview

Two separate diagrams. The first shows the execution sequence (who runs when). The second shows the data contracts (what reads from where). Keep both in mind — conflating them is what makes this architecture confusing.

### Diagram 1: LangGraph execution sequence

The Orchestrator IS the LangGraph graph — there is no separate "orchestrator process." The StateGraph defines the nodes and conditional edges below.

```
START
  │
  ▼
[fetch_data]
  Calls MCP Data Layer tools (screener, NSE/BSE, news, macro)
  Stores raw data into LangGraph shared state
  │
  ▼
[run_reporter]
  Reads raw data from LangGraph state
  Produces DailyBrief → writes to LangGraph state only (not yet external)
  │
  ▼
[critic_reporter]
  Reads DailyBrief from LangGraph state
  Runs Python checks first; LLM checks only if Python passes
  Writes CriticReport { green | amber | red } to LangGraph state
  │
  ├── RED ──────────────────────────────────► [halt] ──► END
  │                                           logs incident, alerts user
  └── AMBER or GREEN ──────────────────────►
                                            Persists validated DailyBrief to MCP Reporter API
                                            (only validated briefs are ever exposed externally)
                                              │
                                              ▼
                                            [run_strategist]
                                              Calls MCP Reporter API → reads DailyBrief
                                              Reads portfolio meta.yaml + decision journal
                                              Produces PersonalizedBrief → writes to state
                                              │
                                              ▼
                                            [critic_strategist]
                                              Validates every claim against DailyBrief
                                              Writes CriticReport to LangGraph state
                                              │
                                              ├── RED ──► [halt] ──► END
                                              └── AMBER or GREEN ──► [deliver] ──► END
                                                                      saves to journal
                                                                      returns result
```

### Diagram 2: Data access contracts

Who is allowed to read from where. These are hard rules, not conventions.

```
┌──────────────────────────────────────────────┐
│             MCP: Data Layer                  │
│  get_fundamentals() / get_news() /           │
│  get_concalls() / get_macro() / get_filings()│
└──────────────┬───────────────────────────────┘
               │ called ONLY by fetch_data node
               ▼
      ┌─────────────────────┐
      │  LangGraph state    │  ← typed Pydantic model (workflow_state.py)
      │  (shared, in-memory │    flows through every node in the graph
      │   during a run)     │
      └────────┬────────────┘
               │ read by Reporter node
               ▼
      ┌─────────────────────┐
      │      REPORTER       │  reads:   raw data from LangGraph state
      │                     │  writes:  DailyBrief to LangGraph state only
      │                     │  FORBIDDEN: portfolio info (hard rule, always)
      └─────────────────────┘
               ↓ critic_reporter validates
               ↓ persists ONLY on green or amber
               ▼
┌──────────────────────────────────────────────┐
│             MCP: Reporter API                │
│  get_brief(date) / get_brief_section() /     │
│  query_brief() / compare_briefs()            │
│  resources: brief://2026-04-13               │
└──────────────┬───────────────────────────────┘
               │ called ONLY by Strategist node
               ▼
      ┌─────────────────────┐
      │     STRATEGIST      │  reads:   DailyBrief via MCP Reporter API
      │                     │  reads:   portfolio/meta.yaml + decision journal
      │                     │  writes:  PersonalizedBrief to state
      │                     │  FORBIDDEN: raw scraped data (hard rule, always)
      └─────────────────────┘

      ┌─────────────────────┐
      │  CRITIC (two nodes) │  reads:   agent output from LangGraph state
      │                     │  reads:   previous run output (contradiction check)
      │                     │  writes:  CriticReport { green|amber|red } to state
      │                     │  FORBIDDEN: investment reasoning (hard rule, always)
      └─────────────────────┘
```

## Multi-agent design

The system uses two reasoning agents with strictly separated responsibilities, plus a Critic that validates between stages, all orchestrated by LangGraph.

### REPORTER (`agents/reporter.py`)
**Job**: Produce a neutral, comprehensive structured daily brief from scraped world data.
**Inputs**: today's raw scraped data (via MCP data tools); yesterday's brief for context.
**Forbidden**: any portfolio data, any opinion language, any verdict.
**Output**: `schemas/brief.py::DailyBrief`
**Temperature**: low. Deterministic where possible.
**Cadence**: scheduled daily; idempotent per date.

### STRATEGIST (`agents/strategist.py`)
**Job**: Read today's brief through the lens of the user's portfolio meta-info and surface what is personally relevant.
**Inputs**: today's `DailyBrief` (via MCP Reporter API); the user's portfolio meta-info; the decision journal.
**Forbidden**: raw scraped data (must consult only the Reporter's output via MCP); invented facts; verdict language ("you should buy").
**Output**: `schemas/strategy.py::PersonalizedBrief`
**Temperature**: moderate. Opinions allowed but must cite Reporter sections.
**Cadence**: on demand.

### CRITIC (`agents/critic.py`)
**Job**: Quality monitor. Validate Reporter and Strategist outputs. Flag hallucinations, missing data, contradictions, drift, schema violations. Decide whether to proceed, proceed with warnings, or halt.
**Inputs**: the output of the agent it is critiquing; baseline statistics; canary facts where applicable; the previous run's outputs for consistency comparison.
**Output**: `schemas/critic.py::CriticReport` with status `green | amber | red`.
**Implementation**: A LangGraph node that runs after each agent. Mix of cheap deterministic Python checks and targeted LLM-based checks (using a small fast model like Claude Haiku for grounding verification).

**Critic checks**:

*Python checks (cheap, deterministic, run first):*
- Schema completeness — all required fields present
- Provenance check — every claim has a `source`
- Coverage check — all watchlist tickers represented
- Volume check — news count within expected range vs trailing baseline
- Disclaimer present
- Output schema validation

*LLM checks (expensive, run only if Python checks pass):*
- Hallucination check — for the Strategist's output, every claim must be grounded in the Reporter's brief
- Contradiction check — does today's brief contradict yesterday's on stable facts
- Tone check — does the Reporter use any forbidden verdict language

**Critic design rules**:
- Deterministic where possible. LLM checks are used sparingly and conservatively.
- Bias toward "flag for human review" rather than "halt the system." False halts are very annoying; false greens are dangerous. Tune thresholds with that asymmetry in mind.
- The Critic itself logs every check it ran, not just the verdict. Auditability matters.
- The Critic does not do investment reasoning. It only reasons about the system itself.

### Hard rules across the multi-agent system
- The Strategist NEVER reads raw scraped data. Only the `DailyBrief` via the MCP Reporter API.
- The Reporter NEVER reads portfolio meta-info. It does not know what the user owns.
- The Critic NEVER does investment reasoning or modifies agent outputs. It only validates.
- All three log every run to the SQLite decision journal with full provenance.
- All three must explicitly handle "I don't know" in their output schemas.

## Orchestration with LangGraph

The Orchestrator is a LangGraph `StateGraph` with a typed state object and conditional edges based on Critic verdicts. Implemented in `orchestrator/graph.py`.
Nodes:
fetch_data        — pulls today's raw data via MCP tools
run_reporter      — invokes the Reporter agent (subgraph)
critic_reporter   — validates the Reporter's brief
run_strategist    — invokes the Strategist agent (subgraph)
critic_strategist — validates the Strategist's output vs the Reporter's brief
deliver           — saves to journal, returns final result
halt              — logs incident, escalates to user, ends
Edges:
START ──► fetch_data
fetch_data ──► run_reporter
run_reporter ──► critic_reporter
critic_reporter ──► (conditional)
red   → halt
amber → run_strategist (with warning attached to state)
green → run_strategist
run_strategist ──► critic_strategist
critic_strategist ──► (conditional)
red   → halt
amber → deliver (with warning)
green → deliver
deliver ──► END
halt ──► END

LangGraph features used: typed shared state, conditional edges, durable execution via SQLite checkpointer, human-in-the-loop pause points (for amber/red review), subgraphs (the Reporter and Strategist are themselves subgraphs).

LangGraph is NOT used for: scheduling (use cron / APScheduler), bulk data processing (use plain Python), retry logic on flaky scrapers (wrap scrapers in tenacity at the tool level).

## Observability with LangSmith

LangSmith is a first-class platform from Phase 1 onward. The primary learning goal makes this non-negotiable — you cannot iterate on prompts or debug multi-step agent behavior without seeing what the LLM actually did, at what latency, with what inputs and outputs.

### What LangSmith is used for

**Tracing**: Every LLM call is traced. In LangGraph graphs, tracing is automatic — every node, edge, and state transition is captured. For plain Anthropic SDK calls (Phase 1), use `@traceable` or pass a `langsmith_extra` run context.

**Datasets and evals**: Promote production traces to evaluation datasets directly from the LangSmith UI. The `tests/evals/` harness runs against these datasets. This is the primary mechanism for measuring extraction quality (F1 per field, consistency, coverage) as defined in the Evaluation section.

**Prompt versioning**: Prompts live in `prompts/` as versioned files locally. Significant versions are also pushed to LangSmith Hub for lineage tracking and side-by-side diff comparison across versions.

**Feedback capture**: Human-in-the-loop decisions at amber/red Critic nodes are logged as structured feedback to LangSmith. This creates a labeled dataset for future prompt iteration and Critic threshold tuning.

**Run metadata**: Every graph run attaches metadata — `run_date`, `tickers`, `phase`, `critic_verdict`, `model_used`. This enables filtering and grouping in the LangSmith UI and makes experiment comparisons meaningful.

**Experiment tracking**: When A/B testing prompt versions, use LangSmith experiments rather than ad-hoc manual logging. Each experiment is a named dataset + evaluator run, not a one-off notebook.

### LangSmith setup conventions
- `LANGCHAIN_TRACING_V2=true` in `.env` from Phase 1 day 1
- `LANGCHAIN_PROJECT` set per environment: `invest-agent-dev`, `invest-agent-prod`
- Every graph run includes `ticker` and `run_date` in LangSmith run metadata
- Never disable tracing to cut costs — use sampling if needed, but never silence
- One LangSmith project per major phase until Phase 6; then split by agent (`reporter`, `strategist`, `critic`)

### What LangSmith is NOT used for
- Not a replacement for SQLite as the decision journal. SQLite is the source of truth for run history that the Critic reads. LangSmith is for observability and iteration, not application state.
- Not for scheduling or triggering runs.
- Not the primary eval runner — pytest is. LangSmith provides the datasets and records the results.

## MCP (Model Context Protocol) usage

MCP is used in three places:

### 1. Data layer as MCP servers (`mcp_servers/data/`)
Each scraper is exposed as an MCP server with structured tools:
- `get_fundamentals(ticker)`
- `get_concalls(ticker, n_quarters)`
- `get_filings(ticker, since_date)`
- `get_news(ticker, days)`
- `get_macro_indicators()`

This makes the data layer reusable across agents AND directly accessible from Claude Desktop / Cursor / Claude Code for ad-hoc exploration.

### 2. Reporter API as MCP server (`mcp_servers/reporter/`)
The Reporter's outputs are exposed as an MCP server for the Strategist to consume:
- `get_brief(date)` — full brief for a date
- `get_brief_section(date, section_name)` — focused query
- `query_brief(date, question)` — natural-language query into a brief
- `compare_briefs(date_a, date_b)` — diff between two days

Daily briefs are also exposed as MCP **resources** (`brief://2026-04-12`), not just tools.

### 3. (Future) Orchestrator API as MCP server
For talking to the system itself: `get_system_health`, `get_run_history`, `get_failed_runs`, `replay_run`. Phase 6+.

### MCP anti-patterns to avoid
- Don't use MCP for agent-to-agent messaging — that's not what it's for. Agent coordination happens via LangGraph state.
- Don't expose every Python function as an MCP tool. Expose *capabilities* — coherent units of useful work.
- Don't build MCP servers before the underlying capability works. Build the scraper, prove it works, *then* wrap it in MCP.
- Don't skip resource and prompt features. Briefs should be MCP resources, not just tool outputs.

## Phased build plan

**Phase 1 — Foundation + Scaffolding (current)**
Vertical slice that proves the data flow end-to-end. LangSmith tracing and a minimal LangGraph graph are included from the start — not because the complexity requires them yet, but because learning those primitives on a simple problem is the point.
- FastAPI skeleton
- Single ticker analysis via yfinance
- Google News RSS scraping
- Structured Claude extraction with Pydantic schemas (provenance fields included from Day 1)
- SQLite logging
- **LangSmith tracing on from day 1**: `LANGCHAIN_TRACING_V2=true`, every Anthropic SDK call wrapped with `@traceable`, runs tagged with ticker + date metadata
- **Minimal LangGraph graph**: even a two-node graph (`fetch_data → analyze`) is enough to learn typed state, node functions, and the `StateGraph` API before the full multi-agent design arrives
- Output: `POST /analyze` endpoint that returns a `ResearchNote` for one Indian ticker

**Phase 2 — Real data layer + first MCP server**
- Replace yfinance with screener.in scraper (Firecrawl or BeautifulSoup + Playwright)
- Add NSE/BSE filings scraper
- Schema reconciliation across sources, normalized per-ticker model
- Caching of raw responses to disk (reproducibility, avoid re-scraping)
- **First MCP server**: once `get_fundamentals(ticker)` is proven, wrap it as an MCP server in `mcp_servers/data/`. Connect to Claude Desktop for ad-hoc exploration. This teaches the MCP server pattern on one tool before the full data layer is built.
- **LangSmith datasets**: promote first production traces to an eval dataset; run a basic consistency check (same ticker, same input, same output?)

**Phase 3 — Concall transcript pipeline (highest-value phase)**
- Scrape concall transcripts (Trendlyne / Researchbytes) for last 8 quarters per ticker
- Structured extraction per quarter: capex guidance, margin commentary, demand outlook, competitive language, risk factors, tone
- Cross-quarter diff analysis: what changed in management's language, which forward-looking claims materialized
- **LangSmith evals**: hand-label 20 concall snippets, run extraction F1 eval against the dataset; prompt versions tracked in LangSmith Hub

**Phase 4 — Annual report RAG**
- Multi-year AR PDFs from BSE
- RAG over MD&A, risk factors, related-party transactions, contingent liabilities, segment reporting
- Cross-year diff analysis on qualitative sections
- This is when a vector DB enters the project

**Phase 5 — Macro and "animal spirits" layer**
- Quantitative: India VIX, FII/DII flows from NSE, advance/decline, sector breadth
- Qualitative: financial homepage scraping, embedding-based theme clustering, daily mood read with diffs vs prior week
- Pair quantitative signals with LLM-extracted narrative
- Wrap macro data tools as MCP servers alongside the existing fundamentals server

**Phase 6 — Multi-agent split (Reporter + Strategist + Critic)**
- Refactor existing pipeline into Reporter and Strategist with separate prompts and outputs
- Add Critic with Python checks first, LLM checks second
- Wrap in LangGraph orchestrator with full conditional edges, subgraphs, checkpointing, and human-in-the-loop pause points
- LangSmith split into per-agent projects; feedback from amber/red decisions captured as labeled data
- This is when the full architecture in this document comes online

**Phase 7 — MCP Reporter API**
- Wrap Reporter outputs as an MCP server consumed by the Strategist
- Expose daily briefs as MCP resources (`brief://2026-04-12`)
- Connect the full data MCP layer to Claude Desktop for ad-hoc exploration

**Phase 8 — Streamlit dashboard + decision journal UI**
- Watchlist view, daily mood read, decision journal browser, per-stock deep-dive
- Critic flag review interface

**Phase 9 — Valuation heuristics layer**
- Per-asset-type rules in Python (stocks, ETFs, gold) — pure math, no LLM
- LLM narrates the ratios, contextualizes against history and peers, flags unusual values
- LLM never computes the math

## Schema design principles

Every Pydantic model that holds data extracted from the world must include:

- `source: str` — where this came from (URL, file, API name)
- `fetched_at: datetime` — when it was retrieved
- `data_as_of: datetime | None` — the date the data refers to (can differ from fetched_at)
- `confidence: Literal["high", "medium", "low"]` — how trustworthy the extraction is
- `claim_type: Literal["fact", "management_assertion", "analyst_opinion", "model_inference"]` — epistemic status

Every field that the LLM might be unable to fill must be `Optional` with a sensible default, and the prompt must explicitly instruct the LLM to return `null` rather than guess.

Every research note and brief must end with a `disclaimer` field, baked into the schema, populated from a constant. Not a footer. A structured field.

The LangGraph state object is itself a Pydantic model (`schemas/workflow_state.py`) and flows through every node.

## Prompt engineering principles

- Every extraction prompt must include: "If you are not certain, return null. Do not guess. Do not invent numbers. Do not infer beyond what the input states."
- Every analysis prompt must cite its inputs: "Reference the specific input field your conclusion is drawn from."
- Every prompt must forbid verdict language: no "buy", "sell", "recommend", "should", "undervalued" without explicit qualifier and reasoning.
- Use Claude's structured output / tool use features wherever possible. Never parse free-form text for structured data when the model can give it directly.
- Iterate prompts on real outputs from real tickers. Keep a `prompts/` folder with versioned prompt files; each significant change is a new file, not an overwrite.
- Critic LLM checks should use a small fast model (Claude Haiku) for cost and latency reasons. Reporter and Strategist should use a stronger model (Sonnet, possibly Opus for Strategist).

## Temporal awareness

This system is not stateless. Most LLM tools are. This one is not, and the design must reflect that from Day 1.

- Every data point stored has a `fetched_at` and ideally a `data_as_of`.
- Every research run is logged in full to SQLite.
- The system can answer "what changed" between two points in time for any tracked entity.
- Concall and AR analysis is fundamentally temporal — diffs across quarters and years are the point, not snapshots.
- The Critic uses prior runs to detect contradictions and drift.

## Evaluation

This system cannot be evaluated by predictive accuracy. That is the wrong frame. Useful evaluation dimensions:

- **Extraction quality**: hand-label 20 concall snippets, compare to LLM extraction, measure F1 per field
- **Consistency**: same input twice, do you get the same structured output?
- **Coverage**: of all material risks mentioned in an annual report, what fraction does the system surface?
- **Calibration**: when the system says "high confidence", is it actually right more often than "low confidence"?
- **Critic quality**: track Critic precision (when it flags red, was it right?) and recall (when it says green, did it miss something?). False halts vs false passes.
- **Usefulness**: for the owner's last 10 actual investment decisions, would the tool's output have changed their thinking, even by 10%?

The last one is the only one that matters in the long run. The others are what gets discussed in interviews.

## Code style and conventions

- Python 3.11+
- Type hints everywhere, including return types
- Pydantic v2 for all data models
- `pytest` for tests; every extraction function gets at least one test with a real cached input
- Logging via `logging` module, structured where possible; never `print` in non-CLI code
- Async where it matters (network I/O), sync everywhere else for simplicity
- Configuration via `pydantic-settings` and a `.env` file; never hardcode API keys
- Folder structure:
invest-agent/
schemas/
fundamentals.py
news.py
brief.py             # Reporter output
strategy.py          # Strategist output
critic.py            # Critic report
portfolio.py         # user meta-info
workflow_state.py    # LangGraph state object
data/                  # scrapers, one file per source
llm/
extraction.py
sentiment.py
agents/
reporter.py
strategist.py
critic.py
orchestrator/
graph.py             # LangGraph StateGraph definition
nodes.py             # individual node functions
mcp_servers/
data/                # MCP servers exposing scrapers
reporter/            # MCP server exposing Reporter API
prompts/
reporter/            # versioned prompt files
strategist/
critic/
portfolio/
meta.yaml            # portfolio meta-info, hand-edited
objectives.yaml      # goals, horizons, themes
db.py                  # SQLite setup and helpers
main.py                # FastAPI app
tests/
notebooks/             # exploratory work, never imported by production code
.env
README.md
CLAUDE.md

## Things to push back on

If the user asks for any of the following, push back and reference this file:

- Skipping provenance fields "to move faster"
- Disabling or skipping LangSmith tracing "to move faster" — tracing is the learning surface
- Deferring LangGraph to "when we need it" — the point is to learn it on simple problems first
- Deferring MCP to "when the data layer is complete" — wrap proven scrapers incrementally, not all at once
- Letting the LLM produce numbers that weren't in its inputs
- Real-time data feeds before end-of-day works reliably
- Building Phase N+1 features when Phase N is not stable
- Premature optimization, premature abstraction, premature framework adoption
- Using LangChain when a plain function or LangGraph node would do
- Suggesting LangChain `Chain` or `RunnableSequence` abstractions for control flow
- Suggesting tool wrappers from langchain-community when a 20-line MCP server or plain function would work
- Reaching for LangGraph for things that are not stateful workflows (scheduling, bulk data processing, simple linear pipelines)
- Letting the Strategist access raw data, bypassing the Reporter
- Letting the Reporter see portfolio info "for context"
- Combining the Reporter and Strategist into one prompt "for simplicity"
- Letting the Critic do investment reasoning or modify agent outputs
- Adding a Critic LLM check before the Python checks pass
- Adding a third reasoning agent before the two-agent flow + Critic is stable
- Building inter-agent messaging before the basic pipeline works
- Adding a vector database before Phase 4

## Things to encourage

- More provenance, more confidence labels, more "I don't know" handling
- Breaking large prompts into smaller, testable extraction units
- Caching raw responses from data sources to disk
- Snapshot testing for LLM outputs against fixed inputs
- Refactoring toward smaller, more orthogonal modules
- Adding eval harnesses before adding features
- Using cheap fast models (Haiku) for the Critic's LLM checks
- Treating the LangGraph state object as the single source of truth during a run
- Wrapping new data sources as MCP servers once they are proven (not before)
- Hand-editing portfolio meta-info as YAML — no fancy UI for it, ever
- Using LangSmith traces as the primary debugging surface for LLM misbehavior — look there before editing the prompt
- Promoting production traces to LangSmith eval datasets rather than building hand-crafted fixtures from scratch
- Tagging every LangSmith run with structured metadata (`ticker`, `run_date`, `phase`) from the first run, not later
- Learning LangGraph on the simple Phase 1 graph before the multi-agent design lands — the primitives transfer directly

## Current status

**Phase 1 in progress.** Building the vertical slice: `POST /analyze` endpoint that takes an Indian ticker, fetches yfinance fundamentals + Google News RSS, runs structured Claude extraction, returns a `ResearchNote`, logs to SQLite. LangSmith tracing is wired from day 1. A minimal LangGraph graph wraps the pipeline even at this stage — the goal is to learn the primitives on a simple problem before the multi-agent design arrives. No MCP yet.

Open design questions for the user (decide before writing code):

1. **Final shape of the `ResearchNote` schema for Phase 1.** Reverse-engineer from the ideal output you want to see for one of your real holdings. This is the highest-leverage decision in the project.

2. **How to represent and propagate uncertainty across schemas.** Optional fields, sentinel values, explicit "unknown" handling — pick a convention and apply it everywhere.

3. **Initial watchlist of tickers** to use as the test set for prompt iteration. 5–10 of your real holdings or active research targets.

4. **Shape of the `PortfolioMeta` schema** (Phase 6, but worth sketching now). Holdings as categories or specifics? Conviction levels? Active questions? Themes? Constraints? This determines what the Strategist will eventually be able to reason about.
That's the full file. Save it as CLAUDE.md in your repo root.
A few things worth noting about how I structured it:


