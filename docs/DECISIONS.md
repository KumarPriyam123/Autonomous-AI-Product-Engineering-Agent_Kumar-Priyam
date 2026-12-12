# Decision log

Approaches considered, rejected and implemented, with the reasoning. Newest first within each phase.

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
