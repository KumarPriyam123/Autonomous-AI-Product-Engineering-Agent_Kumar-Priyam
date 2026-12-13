# Decision log

Approaches considered, rejected and implemented, with the reasoning. Newest first within each phase.

## First live Gemini run (after Phase 7)

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 86 | Quota exhaustion | Configurable fallback chain per tier (`LLM_FALLBACK_AGENT/STRONG/CHEAP`, then cheaper tiers' chains). When a model's daily quota is used up, the key has none for it, or it returns 404, the router skips it for the time the API names and tries the next model; per-minute 429s wait for the `retryDelay` without burning a retry or tripping the breaker; other 4xx are not retried | Failing the run: the free tier has no `gemini-4-neon` quota at all, so every judge call failed. Retrying 429s with a short backoff: wasted all three attempts inside the same minute |
| 91 | Second provider | NVIDIA NIM through an OpenAI-compatible provider, reached via `nim:` entries at the end of the fallback chains (Kimi K3.1 Pro, then GLM-5.3 Flash, by benchmark); per-provider circuit breakers; Gemini replays another model's tool calls with its documented placeholder thought signature | NIM first: ~29 tokens/s vs ~245 for Hydrogen, ~40 RPM and prototyping-only terms. One shared breaker: a Gemini outage would also block the fallback |
| 92 | Failing model | A model still failing after its retries (5xx, overloaded, timeouts) is skipped for 2 minutes and the chain moves on; the requester sees a plain escalation note, raw errors stay in the activity log | Fail the run: live, NIM's shared Kimi endpoint answered 503 Overloaded on about half of calls and escalated a case that GLM could have served |
| 87 | Agent output budget | 16,384 tokens per call (thinking included), doubled on each repair; a `MAX_TOKENS` stop is reported to the model as "keep the call smaller" | 4,096 (the SDK default we had): the model's thinking plus a full `propose_fix` patch ran out, the reply came back empty and the case escalated |
| 88 | Step budget | 40 model calls per run | 24: a live investigate + fix took 25-30 calls on `gemini-4-hydrogen` and escalated one step before `open_pr` |
| 89 | "No code change" needs live evidence | `conclude_investigation(no_code_change)` is refused unless the confirmed hypothesis cites evidence from the running system (config, config history, logs, data, code), not only a knowledge-base rule | Trusting the rule alone: in the live run the agent closed Scenario 3 and the evening-slowness case from the RBI rule without opening the config or logs |
| 90 | Initial classification | Intake classifies from the requester's account ("blocked / broken / miscalculated" starts as bug, books that don't balance are a bug) and leaves verifying intent to the investigation, which reclassifies on evidence | Classifying from a knowledge-base hit at intake: skipped the investigation, so Scenario 3 never showed a reclassification and EMI went to product as an enhancement |

## Phase 7: evaluation, deployment, docs

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 72 | What an eval exercises | The real orchestrator, policy engine, tools, sandbox and product rules, scored from the rows a run leaves behind | Calling the model with canned prompts and grading text: would not test tools, policy or state, which is where most failures are |
| 73 | Isolation | Every scenario resets its own throwaway SQLite database in a child process (`python -m evals`); results are written to the app database through a separate connection | Running evals in the live database: scenario cases would mix with real ones and CR-1004 history would be overwritten |
| 74 | The requester in live evals | A cheap-model role-player with hidden facts, told to answer only what is asked, never volunteer, never invent | Scripted replies: they can't react to the agent's actual questions. The strong model: costlier and too helpful |
| 75 | Human steps | Approvals, conflict resolutions and validations come from the scenario file and are applied through the same functions the API uses | Letting the simulator play the PM or approver: those decisions must be the human's, as in the product |
| 76 | Scoring | Deterministic metrics gate a pass; the judge (strong model, structured JSON, rubric of five 1-5 dimensions) is one gate among them and never sees the deterministic scores | Judge-only scoring: unstable and unverifiable. Metrics-only: blind to tone, question quality and honesty |
| 77 | Root-cause credit | Only conclusions count: root-cause fact, confirmed hypotheses, finding / escalation messages, reclassifications on evidence (and, for product cases, its messages and PRD); keywords match at word starts | Searching every message: a guess in a question would score. Substring matching: "ist" matched "list" |
| 78 | Without a key | Scripted mode replays the six scenarios that have pre-written model decisions; the other 19 are reported as skipped, the judge does not run and cost is hidden. The report and the screen say so in a banner | Faking a model for all 25: numbers that look like model quality but aren't |
| 79 | Regression gate | CI runs the scripted suite with `--strict` on every push | Only unit tests: the end-to-end scenarios are the best check that a change didn't break a flow |
| 80 | Runs from the UI | Admin / engineer start a run; the API spawns the CLI as a child process, one at a time, and results appear per scenario; runs left open by a restart are marked interrupted | Running inside the API thread pool: would share the app's database engine and block agent runs |
| 81 | Committed results | `backend/evals/results/latest.json` is imported on a fresh install (when `eval_runs` is empty), and `docs/EVAL_RESULTS.md` is generated from the same payload | An empty screen on the first Azure deploy |
| 82 | Azure shape | Container Apps (one replica), PostgreSQL Flexible Server B1ms, Key Vault references through a user-assigned identity, ACR with `az acr build`, Log Analytics; Bicep in two passes (infrastructure, then the app once the image exists) | App Service for Containers: similar, but Container Apps revisions and identity-based registry pull are simpler. AKS: far more to run. A VM with Docker Compose (plan doc): patching and TLS by hand |
| 83 | Secrets | Generated by `deploy.sh` (Postgres password, JWT, webhook secret), saved locally in a git-ignored file with mode 600, stored in Key Vault, referenced by the app; the Gemini key is read from the environment or a hidden prompt | Plain container-app secrets: visible in the app definition. Committing a parameters file: leaks secrets |
| 84 | Continuous deployment | GitHub Actions with OIDC (federated credential, no stored password), runs on every push to `main`, builds the image on GitHub (GHCR, since Azure for Students blocks ACR builds), swaps only the container image so secrets stay put, waits for `/api/health`; signs in as a user-assigned managed identity (no Entra app registration needed); skips itself until configured | Publishing from a developer laptop only: no audit trail. A service-principal secret in GitHub: a long-lived credential to leak |
| 85 | Schema on Azure | `create_all` at start-up on a fresh database, verified on PostgreSQL 16 (full scripted story, API smoke test, audit chain) | Adding Alembic now: no deployed data to migrate yet; listed as the first step before any schema change on a database with real data |

## Phase 6: UI completion and polish

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 62 | Landing screen | A role home (`/home`) built from existing APIs: KPI tiles and a "Needs you" list per role (requester confirms, PM resolves conflicts, engineer takes escalations, approver signs off) | One generic dashboard: every role would hunt for its own work. A new backend endpoint: the existing case, approval, conflict, ticket and insight APIs already answer it |
| 63 | Demo mode | `/demo` page plus `POST /api/demo/scenarios/{id}/start`: *live* opens the case as the scenario's requester for Gemini; *replay* plays the scripted model decisions through the real loop in a background thread, paced at ~0.9 s per model turn | Linking to the CLI replay: reviewers can't run it. Unpaced replay: the case is finished before the page opens, so nobody sees the agent work |
| 64 | Scripted runs beside live ones | `use_router()` sets a per-thread model router; the CLI replay and the demo panel use it instead of swapping the process-wide router | Global `set_router` during a replay: a live case running at the same time would get the scripted model |
| 65 | Scenario 4 in the panel | Plays once on the seeded CR-1004; starting it again opens the case | Re-seeding CR-1004 per run: destroys history other cases cite |
| 66 | Who can start demos | Anyone who can raise a case (`case.create`); the starter is added as an observer so they can follow a case they did not open | Admin only: reviewers sign in as different personas and should see the scenarios from any seat |
| 67 | Stage rail | The path depends on the case type (bug: understand, investigate, fix, deliver, confirm, resolved; config skips fixing; product adds PRD and sign-off); approval and escalation are shown as pauses on the step the case was on | One fixed list of backend stages: shows steps that never happen for that type |
| 68 | Investigation layout | Container query: evidence sits beside hypotheses and fixes when the workspace is wide (inspector collapsed, big screens), stacked otherwise | Always side by side: unreadable at 800 px with the inspector open |
| 69 | Keyboard | Command palette (⌘K / Ctrl+K) over screens, cases and "new request" | Per-screen shortcuts only: nothing to discover from |
| 70 | Accessibility | Subtle text lifted to #83839a (≥ 4.6:1 on every surface, WCAG AA), skip link, labelled switches, tabs and toggles, polite live region on the chat | Keeping the darker grey: 3.2-3.9:1, fails AA for small text |
| 71 | Loading | Screens are lazy-loaded behind a route-keyed error boundary | One bundle: slower first paint; no boundary: a render error blanks the app |

## Phase 5: ownership, follow-ups and learning

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 50 | Follow-up scheduler | An asyncio task in the API process runs `followups.tick` in a worker thread every `followups.tick_seconds` (policy.yaml); an admin can fire every pending follow-up at once from the Control room | Celery beat / cron: another service to deploy for a single-replica app; a cron job could not show live events |
| 51 | Where follow-ups come from | Reconciled from case state every tick (pending approval, unanswered question, validating case, open tickets), idempotent on (case, kind, ref); the agent schedules only one-off promises (`schedule_followup`) | Asking the model to remember to chase: a forgotten chase is invisible. Hooks at every call site: easy to miss one |
| 52 | Chasing costs | Reminders are deterministic code (notification + a note in the case), no model call | A model call per reminder: cost with no reasoning needed; the agent is still woken by the human's reply |
| 53 | Retries and backoff | Attempt n fires `first_after_minutes x backoff^(n-1)` after the last; a failed delivery counts as an attempt and is retried on the same curve; after `max_attempts` the follow-up lapses to a human role (validation lapses close the case as "no response", reopenable) | Fixed intervals or chasing forever: either spam or silence |
| 54 | Who confirms "solved" | Only the requester (or an admin), via `POST /api/cases/{id}/validate` or a message the agent must cite in `close_case` | The agent closing on its own reading, or an engineer closing: the requester's problem is the measure |
| 55 | "Not solved" | Reopens to the stage that can act (investigating for bug / config, product for features), records `not_solved_reason` as a human fact, counts `reopen_count`, and wakes the agent with trigger `reopened`; the context shows a REOPENED banner | A new case: loses the investigation already done |
| 56 | Merged PR | `POST /api/webhooks/github` (HMAC `X-Hub-Signature-256`, required outside `APP_ENV=dev`) matches the fix attempt by branch / URL and tickets by `ENG-123` in branch or title; without GitHub, an engineer uses "Mark merged" which runs the same code path | Polling GitHub: slower and needs a token for every case |
| 57 | Ticket rules | `done` refused while a dependency is not done; `blocked` needs a reason and alerts the PM; all tickets done moves the case to validating automatically | Free status edits: "done" with unfinished dependencies would mislead the requester |
| 58 | Feedback to learning | A thumbs-down with a correction, or a classification override, writes a `lesson` knowledge item (authority 60, with person and case as provenance); the context builder shows the top 3 lessons for the case. Confirmed resolutions become `resolved_case` precedent | Fine-tuning or prompt edits from feedback: slow, opaque, and not reversible per item. Lessons are searchable, traceable and deletable |
| 59 | Lesson authority | 60: above chat and wiki notes, below policy (80+) and regulation (95); the prompt says a current rule wins | Treating a correction as truth: one person's correction could override a compliance rule |
| 60 | Requester memory | `remember_about_requester` stores stable preferences in `users.profile` with the case and message they came from; directory fields and anything that looks like an identifier or sensitive detail are refused; people see and delete what is remembered | Storing everything the model thinks is useful: privacy risk and stale assumptions |
| 61 | Insights | Computed on request from cases, `agent_steps`, feedback and follow-ups (no metrics store) | A metrics pipeline: unnecessary at this volume; numbers stay consistent with the trace |

## Phase 4: product requirement management

| # | Decision | Chosen | Rejected, and why |
| --- | --- | --- | --- |
| 39 | Source of requirements | PRD requirements are rebuilt from the `decisions` table on every version; the model writes the narrative sections only | Letting the model write the requirement list: it could add or drop an agreed item without anyone noticing |
| 40 | Who can agree | A decision is `agreed` only when the case requester, a PM or an approver said so in a message the agent cites (`source_message_id`); anything else stays `proposed` | Trusting the model's status: "never invent requirements" would be a prompt wish, not a rule |
| 41 | Contradictions | `propose_decision` refuses a statement that differs from an agreed decision on the same topic; the agent must call `raise_conflict`, which keeps the agreed decision active, records the new input as a proposal and notifies PM, approver and both sides | Updating the decision (last writer wins) or asking the model to "be careful": Scenario 4 is exactly the silent overwrite |
| 42 | Resolving conflicts | Only people (`conflict.resolve`: PM, approver, admin), through the API: keep the agreed decision, accept the new input, or write a combined one. Losing decisions become `superseded` / `rejected`, never deleted; the agent is woken to update the PRD | An agent tool to resolve: the agent would be judging between its own stakeholders |
| 43 | Topic matching | Contradiction detection by exact topic key; the agent sees every agreed topic in its context and picks the key | Semantic matching in code: fuzzy and hard to explain; a wrong topic is visible in the decision log and the PM can fix it |
| 44 | PRD versions | New row per version; an approved version stays `approved` (the signed record) even when a newer draft exists; a draft replaced by another draft becomes `superseded`; omitted sections carry over, an explicit empty list clears one | Editing one PRD in place: no diff, no record of what was signed |
| 45 | Approval gate | `request_approval` is refused while conflicts are open or without agreed requirements, a success metric and acceptance criteria; approving with open conflicts is refused too; a new version expires a pending approval | Approving whatever the model sends: an approver could sign a PRD that silently includes an unresolved disagreement |
| 46 | Tickets | Only from an approved PRD with no open conflict and no unapproved change to the agreed requirements; dependencies by ticket key | Tickets straight from the conversation: work would start on undecided requirements |
| 47 | Approval decisions | Only the requested role (or admin) decides; the case returns to the stage it left; the agent is woken with trigger `approval`. Policy-gated tool calls (`needs_approval`) now resume: one approved approval allows exactly one call of that tool | Any approver for anything: weakens the separation of duties the RBAC table encodes |
| 48 | Scenario 4 seed | CR-1004 is seeded on first start: approved PRD v1 (daily CSV, agreed with Rahul, approved by Meera), two tickets, Priya as stakeholder; new cases number from the highest key | Seeding only in the demo replay: a reviewer with a real key could not try Scenario 4 live |
| 49 | Multiple stakeholders | Participants can post on a case; the transcript labels every message with author, role and team, and the agent addresses the person who wrote | Separate cases per stakeholder: the conflict would never be visible in one place |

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
