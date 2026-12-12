# Known limitations and unresolved problems

Updated every phase. Items marked *planned* are scheduled in [ROADMAP.md](ROADMAP.md).

## As of Phase 2

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Agent | Investigation, fix, PRD and follow-up tools are not registered yet, so after classification the agent can only summarise, search knowledge and escalate | *planned*, Phases 3-5 |
| Approvals | A `needs_approval` verdict pauses the case, but nothing resumes it after the decision yet | *planned*, Phase 4/5 |
| Knowledge search | Keyword overlap only (no stemming, synonyms or embeddings) | *planned*, Phase 3 hybrid search |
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
