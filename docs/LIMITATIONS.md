# Known limitations and unresolved problems

Updated every phase. Items marked *planned* are scheduled in [ROADMAP.md](ROADMAP.md).

## As of Phase 7 (final)

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Live Gemini runs | First live run done (12 Dec): 16 / 25 passed on `gemini-4-hydrogen`, see EVAL_RESULTS.md. The key is on the free tier: `gemini-4-neon` / `gemini-4-carbon` have no quota (the judge falls back to a cheaper model) and one full suite (~400 agent calls) uses up the day's `gemini-4-hydrogen` quota, after which the app moves down its fallback chain (other free Gemini models, each with its own smaller daily quota) until it resets | Re-run the suite after the quota resets to measure the post-run prompt and gate fixes; a paid key (or a different default agent model) for repeated runs and for the live review |
| Eval coverage | 19 of 25 scenarios only run live; keyword checks for root cause can miss a correct cause phrased in unexpected words (the judge is the backstop) | Add scripted replays for the variants that matter most; widen keyword groups when a live run shows a false fail |
| Simulated requester | A cheap model role-playing from hidden facts can still over-share or drift; one run per scenario, so results are noisy | Run each scenario 3× and report the pass rate (`--only` makes this cheap); spot-check transcripts in the drawer |
| Azure | The Bicep template compiles and the app was verified on PostgreSQL 16 locally, but nothing has been deployed to a subscription from this build environment (no Azure credentials) | Run `deploy/azure/deploy.sh` once; fix anything region- or subscription-specific (see DEPLOY_AZURE troubleshooting) |
| Gemini region | The Gemini API refuses calls from some cloud regions, including Azure `eastasia` (Hong Kong): every call returns `400 FAILED_PRECONDITION` "User location is not supported". The router now treats that as a provider-wide block, skips every Gemini model for 6 hours and goes straight to the NVIDIA NIM fallback (needs `NVIDIA_API_KEY`), which is slower | Deploy to a region Gemini supports (`koreacentral`, `centralindia`, ...); `deploy.sh` now tries `eastasia` last |
| Scaling | One replica by design: SSE fan-out, the agent run queue and the follow-up scheduler live in the API process | Redis (or Postgres LISTEN/NOTIFY) for events, a queue for runs, `SELECT ... FOR UPDATE SKIP LOCKED` for follow-ups |
| Schema migrations | Tables are created on start-up; no Alembic yet | Add an Alembic baseline before the first schema change on a database with real data |
| Docker image | Not rebuilt in this build environment (registry rate limit); CI builds it on every push | Watch the CI `docker` job on the PR |
| Fix and eval artefacts on Azure | Saved patches and eval logs live on the container's disk and are lost on a new revision | Set `GITHUB_TOKEN` so fixes become real PRs; mount Azure Files if patches must persist |
| Demo personas in production | The deployed app seeds demo users with a shared password, which is right for a review but not for real use | Replace with SSO (Entra ID) and remove `seed_on_startup` before real data |

## As of Phase 6

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Live Gemini runs | Still not run with a real key in the build environment; the demo panel's *live* mode is wired and tested for the no-key refusal only | Set `GEMINI_API_KEY` and start each scenario live from `/demo`; Phase 7 evals measure the real model |
| Demo replays | Scripted replays assume the seeded data; Scenario 4 plays only once per database (CR-1004 holds its history) | Reset with `python -m app.seed --reset` to replay Scenario 4 |
| Stage rail for escalations | When a case is escalated the rail infers the step it stopped on from the work done (fix attempts, evidence, PRD), since cases don't store their previous stage | Store `stage_before` on escalation if the inference ever misleads |
| Mobile | All screens are usable at 390 px; the tickets board scrolls sideways and the case inspector opens as a drawer | Fine for review on a phone; the primary target is desktop |
| Browser tests | UI checked with Playwright screenshots during the build; no automated UI test suite | Add Playwright smoke tests in CI if the UI keeps changing |

## As of Phase 5

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Live Gemini runs | Phase 5 was verified with tests and a scripted story (`python -m app.demo.replay ownership`); `GEMINI_API_KEY` was not set in the build environment | Run the scenarios with the key; Phase 7 evals measure the real model |
| Scheduler | Runs inside the single API process; with several replicas each would tick (follow-ups are idempotent per row, but reminders could double) | Use a DB lock (`SELECT ... FOR UPDATE SKIP LOCKED` on Postgres) or a single scheduler replica when scaling out |
| Reminder timing | Backoff is in wall-clock minutes; no working-hours or holiday calendar | Add a calendar per team if reminders at night become a problem |
| Lessons | Written from the correction text as given, without summarising or de-duplicating; similar corrections create separate lessons | A cheap-model consolidation pass, or PM review of lessons in the Knowledge screen |
| Notifications | In-app only (by design), polled every 15 s, no per-user SSE stream yet | `events.channel_for_user` exists; wire a user stream if polling is too slow |
| Webhook | Only `pull_request` events; branch / title matching for tickets (`ENG-123`) | Enough for the flow; issue and review events are not needed yet |
| Schema changes | Still no migrations: Phase 5 adds `cases.closed_at`, `cases.reopen_count`, `tickets.blocked_reason` and follow-up columns; recreate dev DBs (`python -m app.seed --reset`) | Alembic before the Azure deployment (Phase 7) |

## As of Phase 4

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Live Gemini runs | Scenarios 2 and 4 were verified with scripted model decisions driving the real loop, tools and rules (`GEMINI_API_KEY` was not set in the build environment) | Run them with the key; Phase 7 evals measure the real model |
| Conflict detection | Contradictions are caught in code only when the model uses the same topic key as the agreed decision; a contradiction filed under a new topic relies on the model reading the agreed topics in its context | Visible in the decision log; Phase 7 evals measure "conflict detected" |
| PRD sections | A list section the model passes replaces the old one (an empty list clears it); a model that sends every field empty would clear carried-over lists | Prompt and tool description say to omit unchanged sections; the diff view shows any loss |
| Schema changes | No migrations: Phase 4 adds columns (`decisions.source_message_id`, conflict outcome fields, `tickets.prd_id`), so an existing dev database must be recreated (`python -m app.seed --reset`) | Add Alembic before the Azure deployment (Phase 7) |
| Tickets | Tickets live in CredResolve only; no Jira / Linear sync and no status changes yet | status, blockers and PR links done in Phase 5; external sync still not built |
| Follow-ups | Pending approvals and conflicts are not chased automatically yet | done in Phase 5 (approvals; open conflicts surface in the PM's inbox and notifications) |

## As of Phase 3

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Live Gemini runs | Phase 3 was verified with scripted model decisions driving the real loop, tools, sandbox and tests (`GEMINI_API_KEY` was not set in the build environment) | Run Scenarios 1, 3, 5 with the key; Phase 7 evals measure the real model |
| Test isolation | Fix tests run in a temp copy with a timeout as a subprocess, not in a network-less container | Docker-in-Docker is not available on the target platform |
| PR flow | Without `GITHUB_TOKEN` the tested change is saved as a patch under `data/runtime/patches/`; PR merge/close does not move the case yet | Phase 5 adds the GitHub webhook |
| Edits | Search/replace edits only; a fix cannot rename or delete files | Enough for minimal fixes; whole-file rewrites are allowed via a full search block |
| Knowledge | Embeddings are cached in memory per process and off by default | Turn on with `KNOWLEDGE_EMBEDDINGS=true`; persist vectors (pgvector) if the KB grows |
| Logs | `query_logs` scans the JSON log file linearly | Fine for the sandbox; a real deployment would query a log store |

## As of Phase 2

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Agent | Investigation, fix, PRD and follow-up tools are not registered yet | investigation and fix done in Phase 3; PRD and follow-ups *planned*, Phases 4-5 |
| Approvals | A `needs_approval` verdict pauses the case, but nothing resumes it after the decision yet | done in Phase 4 |
| Knowledge search | Keyword overlap only (no stemming, synonyms or embeddings) | done in Phase 3 |
| Live Gemini runs | Phase 2 was verified with the scripted fake provider (tests and screenshots); no live Gemini run until `GEMINI_API_KEY` is set | Run the five scenarios once the key is configured |
| Token estimate | Context budgeting uses characters / 4, not the provider's tokenizer | Good enough for budgeting; real usage is recorded from the API response |
| Redundancy check | Similar-question detection is word overlap, so a heavily reworded repeat with a new fact_key can slip through | The fact_key check catches most repeats; Phase 5 feedback can tune it |

## As of Phase 1

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Agent | The orchestrator is a placeholder that only acknowledges the case | done in Phase 2 |
| Investigation, fixing, PRDs, follow-ups | Not built yet | *planned*, Phases 3-5 |
| Evaluation | No eval suite yet | *planned*, Phase 7 |
| Scale | One API process: SSE pub/sub and the agent thread pool are in-memory | Fine for a single replica; move to Postgres LISTEN/NOTIFY or Redis to scale out |
| Test isolation | Fix tests will run in a temp copy with a timeout, not in a network-less container | Docker-in-Docker is not available on the target platform; documented trade-off |
| Auth | Demo personas share one password; no SSO | Assignment scope; RBAC is still enforced server-side |
