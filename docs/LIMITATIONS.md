# Known limitations and unresolved problems

Updated every phase. Items marked *planned* are scheduled in [ROADMAP.md](ROADMAP.md).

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
| Approvals | A `needs_approval` verdict pauses the case, but nothing resumes it after the decision yet | *planned*, Phase 4/5 |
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
