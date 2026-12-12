# Roadmap: build phases

Each phase is built in its own session and ends with a pull request into `main`. Every phase keeps
`make test` green, adds tests for what it builds, updates `docs/DECISIONS.md`, `docs/ARCHITECTURE.md`
(status column) and `docs/LIMITATIONS.md`, and keeps the UI at the same visual standard as Phase 1.

**Conventions for every phase**
- Commits under Kumar's name: `git config user.name "Kumar Priyam"`,
  `git config user.email "207655150+KumarPriyam123@users.noreply.github.com"`. No AI co-author or session trailers.
- Never commit secrets. The Gemini key is read from `GEMINI_API_KEY`.
- Tests use `LLM_PROVIDER=fake` (see `backend/app/llm/fake.py`); demo and eval runs use the real model.
- The agent may only change files under `sandbox/collectx/`, never `SEEDED_ISSUES.md`, which agent tools must not read.

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Foundation: data model, auth/RBAC, audit chain, LLM layer, policy engine, tool registry, sandbox, UI shell | done |
| 2 | Agent core: orchestrator loop, context builder, intake and requirement gathering, classification with history | done |
| 3 | Bug investigation and resolution: investigation tools, hypotheses, knowledge search, test runner, PRs, escalation | done |
| 4 | Product requirement management: PRD, decisions, conflicts, approvals, tickets | done |
| 5 | Ownership and learning: follow-ups, ticket tracking, validation and reopen, feedback to lessons, insights | done |
| 6 | UI completion and polish across every screen | done |
| 7 | Evaluation framework, Azure deployment, final docs and demo script | done |

## Phase 2: agent core (done)

Built as briefed. Notes for later phases: `knowledge/search.py` already exists as a keyword scorer with the
final function signatures (Phase 3 upgrades it to BM25 + embeddings); `search_knowledge` and `escalate` are
registered; a `needs_approval` verdict creates an `approvals` row and pauses the case, and resuming after the
decision is Phase 4/5 work. Every tool call carries an optional `why` argument that the loop strips and stores
as the step's reasoning, so new tools must not define a top-level `why` field.


Goal: a real Gemini-driven conversation that gathers requirements without a questionnaire and classifies the request
with a reason, revisable later.

- `agent/orchestrator.py`: replace the placeholder with the loop: load case, build context, pick stage prompt and tool
  set from `policy.yaml`, call `LLMRouter.generate(tier="agent")`, run each proposed call through `PolicyEngine.check`,
  execute allowed calls via `tools.registry.execute` (pass `faults.tool_fault` as `fault_check`), persist every LLM and
  tool step to `agent_steps` (tokens, cost via `router.cost_usd`, latency), publish `step` / `message.created` /
  `case.updated` SSE events, stop on ask_user / approval / stage end / budget. Budget hit or `LLMError` must escalate
  with a message, never stop silently. Honour the `llm_malformed` fault flag.
- `agent/context.py`: context builder (case summary, active facts, latest classification, last N messages, requester
  profile, relevant knowledge titles), token-budgeted. Structured state first, transcript last.
- `agent/prompts.py`: system prompt per stage (intake, investigating, fixing, product, tracking, validating); intake
  prompt encodes information-needs per case type, "fill gaps with tools before asking", max 2 questions per turn,
  challenge vague words ("incorrect", "slow", "not working", "need AI"), explicit sufficiency statement.
- Tools (`agent/tools/conversation.py`, `decisions.py`): `ask_user` (posts an agent message, ends the turn),
  `record_fact` (supersedes same-key fact), `update_summary`, `set_classification` (new versioned row, previous row
  `superseded_by`, trigger reason, sets case.type and next stage), `escalate`, `notify`, `find_similar_cases`
  (simple keyword match over cases for now).
- API: `POST /api/cases/{id}/classification/override` (permission `classification.override`, stored as human
  decision + `feedback` row).
- UI: render agent questions distinctly, show classification changes inline in the chat, live agent activity panel
  fed by SSE, override control for PM/engineer.
- Tests with `FakeProvider` scripts: redundant question blocked, policy denial fed back to the model, classification
  history kept, budget escalation, malformed output recovery.

## Phase 3: bug investigation and resolution (done)

Built as briefed. Notes for later phases: investigation tools store `evidence` rows automatically
(`records_evidence=True` in the registry); `conclude_investigation` moves a bug to `fixing` or a config case to
`validating`; `open_pr` moves the case to `tracking` and records `fix_attempts.pr_url` / `branch` (the Phase 5
webhook can match on the branch `credresolve/<case-key>-fix-<n>`). `python -m app.demo.replay` fills a database
with Scenarios 1, 3, 5 for UI work without a key. `max_steps_per_run` is now 24.

Brief:

- Knowledge search (`knowledge/search.py`): hybrid keyword (BM25) + optional Gemini embeddings; rank by relevance,
  authority and validity dates (an item past `effective_to` is flagged outdated, never preferred over a current rule).
  Tools `search_knowledge`, `get_business_rule`.
- Investigation tools against `sandbox/collectx`: `query_logs` (filter JSON lines by module/event/level/time),
  `query_db_readonly` (SELECT-only parser, row cap, mask columns listed in policy.yaml), `call_api_readonly`
  (in-process TestClient on `collectx.api`), `search_code` / `read_file` (sandbox only, exclude `SEEDED_ISSUES.md`),
  `get_config`, `get_config_history`. Each stores an `evidence` row.
- Hypotheses: `add_hypothesis`, `update_hypothesis` (for / against evidence ids).
- Fix loop: `propose_fix` (search/replace edits, recorded as `fix_attempts`), `run_tests` (copy sandbox to a temp
  dir, apply edits, `pytest` subprocess with timeout, honour `force_test_failure`), `open_pr` (GitHub REST: branch
  from `main`, commit changed files under `sandbox/collectx/`, open PR with the investigation summary; if no token,
  record a local diff and say so). Max 3 attempts (`policy.yaml`), then `escalate` with a full report.
- Scenario 3: the agent must find `config/calling_hours.yaml`, its history entry and the RBI rule, and reclassify
  bug -> config with reasons; no code change.
- UI: evidence cards, hypothesis board, fix attempts with diff and test output, PR link.

## Phase 4: product requirement management (Scenarios 2, 4) (done)

Built as briefed. Notes for later phases: the rules live in `agent/product.py` (shared by tools and API);
`decide_approval` restores the stage the case left and wakes the agent with trigger `approval`, and
`resolve_conflict` wakes it with `conflict_resolved` (Phase 5 follow-ups can chase pending `approvals` and open
`conflicts`). Tickets have `prd_id` and `depends_on` (ticket ids) but no status changes yet (Phase 5
`update_ticket`). CR-1004 is seeded on first start (`demo/product_seed.py`); `python -m app.demo.replay
productivity conflict` replays Scenarios 2 and 4. The approvals inbox is `/approvals`; the case page has a Product view.

Brief:


- PM-mode prompt: problem, affected users, current workaround, impact in numbers, success metric before solutions;
  always propose at least one alternative; never invent requirements (unsupported items stay "proposed").
- Tools: `update_prd` (new PRD version rebuilt from agreed decisions + open questions), `propose_decision`,
  `raise_conflict` (new input contradicting an agreed decision creates a `conflicts` row and keeps the agreed one
  active), `request_approval`, `create_ticket` (after approval, with acceptance criteria and dependencies).
- API + UI: PRD view with version diff, decision list with status and source, conflict resolution screen (PM /
  approver), approvals inbox (`/approvals`).
- Scenario 4 seed: CR-1004 PRD decisions (CSV, daily) as agreed decisions; Rahul (Finance) and Priya (Ops) give
  contradicting inputs.

## Phase 5: ownership, follow-ups and learning (done)

Status: built as specified. Notes for later phases: follow-up timings live in `policy.yaml` (`followups:`); the
Control room can fire all pending follow-ups for a live demo; `python -m app.demo.replay ownership` scripts the
Phase 5 story; lessons are `knowledge_items` of kind `lesson` (Phase 6 can add a lesson review view in Knowledge).


- Scheduler loop (asyncio task in the API process) over `followups`: chase pending approvals, ask for missing info,
  check ticket status, ask requester to validate; retries and backoff.
- Tickets screen (`/tickets`) with status and blockers; GitHub webhook `POST /api/webhooks/github` for PR merged /
  closed -> case moves to validating.
- `POST /api/cases/{id}/validate`: "solved" closes, "not solved" reopens with a new run and the reason as a fact.
- Feedback: thumbs and corrections on agent messages and classifications -> `feedback` rows -> `lesson` knowledge
  items used in later retrieval.
- Requester memory: write stable facts (team, systems they use, preferences) into `users.profile` and reuse.
- Notifications bell; insights page (`/insights`): resolution rate, time to resolve, override rate, reopen rate,
  cost and latency per case.

## Phase 6: UI completion and polish (done)

Status: built. Role home at `/home` (default after sign-in), `/demo` panel with live (Gemini) and paced scripted
replay modes, type-aware stage rail and focus mode on the case page, side-by-side evidence on wide screens, inline
PR diff preview in chat, ⌘K palette, mobile drawer layout, error states and an error boundary on every screen, AA
contrast. The step timeline (runs grouped with reason, cost and latency) and the PRD preview on approval cards were
already in place from Phases 2 and 4, so they were kept as they were. Lessons are reviewable under Knowledge > Lessons.

- Review every screen for consistency, empty, loading and error states, keyboard use, responsive layout,
  accessibility (contrast, focus, aria).
- Case workspace: stage progress rail, richer step timeline, side-by-side evidence, PR / PRD previews.
- Home dashboard for each role (requester: my cases; PM: PRDs and conflicts; engineer: escalations and PRs).
- Product tour or "demo mode" panel that starts each of the five scenarios with one click.

## Phase 7: evaluation, deployment, docs (done)

Status: built. `backend/evals/` with 25 scenarios (5 mandatory, 12 variants incl. injected faults, 8 unseen-style),
live mode with a simulated requester and an LLM judge, scripted mode for CI, results on `/evals` and in
`docs/EVAL_RESULTS.md`. Azure: `deploy/azure/main.bicep` + `deploy.sh` (Container Apps, PostgreSQL Flexible Server,
Key Vault, ACR) and an OIDC GitHub Actions deploy job; guide in `docs/DEPLOY_AZURE.md`. Docs: demo script, live
session playbook, eval method, final architecture, decisions 72-85 and limitations. First live eval run done
(12 Dec, 16 / 25, fixes in decisions 86-90); still to do: the first Azure deploy (see LIMITATIONS).


- Eval framework (`backend/evals/`): ~25 YAML scenarios (5 mandatory + variants + unseen-style), simulated requester
  on the cheap model with hidden facts, deterministic metrics (classification accuracy, reclassification, root cause,
  fix success, conflict detected, no forbidden tool, turns to sufficiency, redundant-question rate, cost, latency) and
  an LLM judge on the strong model with a rubric. Results stored in `eval_runs` / `eval_results`, shown on `/evals`,
  and committed as `docs/EVAL_RESULTS.md`.
- Azure: build image in Azure Container Registry, run on Azure Container Apps (or App Service for Containers) with
  Azure Database for PostgreSQL Flexible Server; secrets in Key Vault / app secrets; `deploy/azure/deploy.sh` and a
  GitHub Actions deploy job.
- Docs: final architecture, decision log, limitations, setup, demo script for the five scenarios and live-session
  playbook (injecting faults, contradicting inputs, changing a workflow in `policy.yaml`).
