# Known limitations and unresolved problems

Updated every phase. Items marked *planned* are scheduled in [ROADMAP.md](ROADMAP.md).

## As of Phase 1

| Area | Limitation | Why / plan |
| --- | --- | --- |
| Agent | The orchestrator is a placeholder that only acknowledges the case | *planned*, Phase 2 |
| Investigation, fixing, PRDs, follow-ups | Not built yet | *planned*, Phases 3-5 |
| Evaluation | No eval suite yet | *planned*, Phase 7 |
| Scale | One API process: SSE pub/sub and the agent thread pool are in-memory | Fine for a single replica; move to Postgres LISTEN/NOTIFY or Redis to scale out |
| Test isolation | Fix tests will run in a temp copy with a timeout, not in a network-less container | Docker-in-Docker is not available on the target platform; documented trade-off |
| Auth | Demo personas share one password; no SSO | Assignment scope; RBAC is still enforced server-side |
