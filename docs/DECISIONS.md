# Decision log

Approaches considered, rejected and implemented, with the reasoning. Newest first within each phase.

## Phase 3: bug investigation and resolution

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 30 | Knowledge ranking | Field-weighted BM25 (title x3, tags x2, body) x authority; outdated or superseded items always below current ones; Gemini embeddings blended in (40 %) only when `KNOWLEDGE_EMBEDDINGS=true` | Embeddings by default: needs a key and quota for every search, and BM25 already finds the seeded rules; semantic search stays a switch |
| 31 | Evidence | The tool gateway stores an `evidence` row for every investigation tool call (input, raw output, one-line summary) and returns its id | Letting the model summarise what it saw: hypotheses, classifications and PRs would cite claims nobody can check |
| 32 | SQL safety | One SELECT/WITH statement, read-only connection, and an SQLite authorizer that denies every non-read action and turns masked columns into NULL | Regex-only checks or masking by output column name: `SELECT phone AS p` would leak; the authorizer works on the column actually read |
| 33 | Root cause gate | `conclude_investigation` needs a confirmed hypothesis with evidence; `fix_code` only for bugs, `no_code_change` only after reclassifying away from bug | Letting the model jump to a fix: Scenario 3 must end with a reclassification and no code change |
| 34 | Edits | Exact search/replace against the pristine sandbox per attempt; config files refused; existing tests may be extended but never weakened (the original text must survive in the replacement) | Free-form patches: hard to validate; allowing test edits would let a fix "pass" by deleting the rule it broke (Scenario 5) |
| 35 | Attempt limit | `max_fix_attempts` from policy.yaml; when the last attempt fails, `run_tests` escalates to an engineer with a report built in code | Trusting the model to stop: an out-of-budget model may keep trying or give up silently |
| 36 | Pull requests | GitHub Git Data API: one commit on a fresh branch from `main`, only `sandbox/collectx/` files, description with evidence; no token -> saved patch file and the agent says so | `git` subprocess in the container: needs credentials on disk and a clone; merging stays forbidden |
| 37 | Step budget | `max_steps_per_run` raised from 12 to 24, and the in-run guard now limits reclassifications (2) instead of stage changes | 12 steps cannot cover classify -> investigate -> fix -> PR in one run; counting stage changes stopped normal progress |
| 38 | Offline demo | `app/demo/scripted.py` replays Scenarios 1, 3, 5 through the real loop and tools with scripted model decisions (`python -m app.demo.replay`) | Faking tool output: would not exercise the sandbox, policy or tests. Never used for eval results |

## Phase 2: agent core

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 20 | Context | Structured case state in the system prompt, rebuilt from the DB on every model call; transcript last, trimmed newest-first to a token budget | Whole chat history: grows without bound and buries the facts. Model-side memory: lost on restart |
| 21 | Redundant questions | `ask_user` requires a `fact_key` per question and code rejects known / profile / already-answered ones | Prompt-only rule: models still re-ask; a deterministic check is testable |
| 22 | Question limit | Max 2 questions in one `ask_user` call (schema) and one call per turn (policy) | Free-form questions in replies: impossible to count or check |
| 23 | Classification history | New versioned row per (re)classification plus an inline chat event | Updating the label in place: loses the "revisit" story the assignment asks for |
| 24 | Human overrides | Stored as a human classification + feedback row; the agent can only overturn with trigger `evidence` | Locking the label forever: new evidence must still be able to win |
| 25 | Explainability | Optional `why` argument on every tool, stored as step reasoning | Asking for hidden chain-of-thought: not available or reliable across models |
| 26 | Stop conditions | ask_user, escalate, approval, plain reply, budgets; stage changes continue in the same run (Phase 3: reclassifications capped at 2) | Ending every run at a stage change: the user would see the agent stall right after classifying |
| 27 | Failure handling | Budget, LLM outage, repeated malformed output and loop crashes all escalate with a message and notification | Silent stop or retry forever: the requester would never know |
| 28 | Tool schemas | Pydantic models, exported with only portable JSON Schema keywords; Pydantic still validates everything | Raw Pydantic schema: `pattern` / `minLength` are not accepted by every function-calling API |
| 29 | Knowledge lookup (interim) | Keyword scorer with authority and validity ranking; outdated items always rank last | Waiting for Phase 3: intake must be able to "fill gaps with tools before asking" now |

## Phase 1: foundation

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 1 | Agent structure | One agent with stage-specific prompts and tool sets | Multi-agent crews: more hand-offs to debug, no gain when one case is handled at a time |
| 2 | Orchestration | Hand-written function-calling loop | LangGraph / CrewAI: hidden control flow that is hard to explain and change during a live review |
| 3 | Control of actions | LLM proposes, YAML policy engine disposes (allow / approval / deny) | Letting the model call tools directly: no place to enforce budgets, roles or approvals |
| 4 | Runtime LLM | Gemini via `google-genai`, behind a provider-agnostic interface | Calling the SDK from agent code: locks in the vendor and makes tests need a key |
| 5 | Model routing | Hydrogen for the loop, Neon for hard reasoning and judging, Flash-Lite for cheap steps | One model for all: slower and costlier. Neon as default: not on the free tier |
| 6 | Automatic function calling | Disabled | The SDK would run tools before the policy engine sees them |
| 7 | Database | SQLAlchemy with SQLite by default, PostgreSQL via `DATABASE_URL` | Postgres-only (plan doc): adds setup for reviewers running locally; schema stays portable |
| 8 | Decision records | Append-only rows with `superseded_by` | Updating in place: loses history, breaks "revisit without overwriting" |
| 9 | Audit | SHA-256 hash chain in the main DB | External ledger: more infrastructure for the same tamper evidence at this scale |
| 10 | Live updates | Server-Sent Events from an in-process pub/sub | WebSockets: two-way not needed. Redis: one API replica does not need a broker yet |
| 11 | Background work | Thread pool with one run per case and a per-case queue | Celery + Redis: extra services; runs commit every step so restarts resume from state |
| 12 | Sandbox | Real app (code, config, logs, read-only DB, tests) in the same repo under `sandbox/collectx` | Mock tools with canned answers: would not prove real investigation. Separate repo: PR flow is the same, but one repo is simpler to review |
| 13 | Sandbox API access | In-process calls to the CollectX FastAPI app | A second deployed service: more infrastructure for no extra realism |
| 14 | Test runner | Copy of the sandbox in a temp dir, `pytest` subprocess with a timeout (Phase 3) | Docker-in-Docker per attempt (plan doc): not available on Azure Container Apps or in this build environment; documented as a limitation |
| 15 | Seeded issues | Mirror the five mandatory scenarios plus two unseen-style problems; reviewer notes hidden from agent tools | Only the five scenarios: would overfit the demo |
| 16 | Follow-ups channel | In-app notifications only | Email / Slack: Kumar's choice, avoids sending outside the app |
| 17 | Frontend | React + Vite + Tailwind v4, hand-built components, dark design system | Streamlit: weak for multi-role screens. shadcn CLI: generated code adds little over a small primitive set |
| 18 | Demo login | One-click personas with a shared demo password, JWT underneath | Real SSO: out of scope; RBAC is still enforced on every call |
| 19 | Calling-hours rule | Modelled on the RBI recovery-agent circular (12 Aug 2022: no calls before 08:00 or after 19:00) | Inventing a rule: Scenario 3 is more convincing with a real regulation |
