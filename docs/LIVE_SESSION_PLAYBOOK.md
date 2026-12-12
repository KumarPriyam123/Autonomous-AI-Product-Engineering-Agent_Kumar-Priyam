# Live session playbook

How to break CredResolve on purpose during a review, and what to expect. Each item says where to click, what the
agent should do, and where to see it. Everything here is reversible.

## 1. Inject failures (Control room, signed in as Platform Admin)

| Switch | What breaks | Expected behaviour | Where to look |
| --- | --- | --- | --- |
| Log search is down (`tool_error:query_logs`) | `query_logs` raises | The error is fed back to the model; it works around it with config, code and the DB, and says what it could not check | Activity panel: red tool step, then other tools; finding mentions the gap |
| Read replica unreachable (`tool_error:query_db_readonly`) | read-only SQL fails | Same: uses the sandbox API and code instead | Activity panel |
| Sandbox API slow (`tool_delay:call_api_readonly`) | 5 s delay per call | Slower run, nothing lost; latency shows on the step and in Insights | Step latency |
| GitHub API failing (`tool_error:open_pr`) | PR creation fails | The error goes back to the model; the tested fix stays recorded with its diff; the agent retries within the per-tool cap or escalates, and never claims a PR exists | Fix card, activity panel |
| LLM returns malformed output (`llm_malformed`) | the next model reply is garbage | Repair prompt, then the run continues; after repeated garbage the case escalates with a message | Activity panel: `malformed` step, then normal steps |
| Force fix tests to fail (`force_test_failure`) | every `run_tests` fails | Three attempts (from `policy.yaml`), then escalation to an engineer with the report; the requester is told | Investigation tab: three failed attempts |
| Follow-up delivery failing (`followup_error`) | reminders raise | Counted as an attempt and retried with backoff; lapses to a human after `max_attempts` | Control room → follow-ups, notifications |

Also try: send a message while the agent is mid-run (it is queued and handled next, never lost); restart the API
mid-case (state is in the database; the next message continues from it).

## 2. Contradict the requirements

- **On CR-1004** as Priya: "Make the export hourly" or "send it as Excel". Expect a **conflict** card, Finance's
  decision stays agreed, the PRD can't be approved or ticketed while the conflict is open. Resolve as Ananya (PM)
  with keep existing / accept new / combine.
- **Mid-conversation correction**: give a wrong date, then correct it ("sorry, it was 10 Dec"). The fact is
  superseded (history kept) and the agent continues from the corrected value.
- **Override the classification** as Ananya or Vikram (case header → classification → override with a reason). The
  agent can only overturn a human label with new *evidence*, and the override becomes a lesson.
- **Not solved**: as the requester, answer the validation card with *Not solved* and a reason. The case reopens to
  the stage that can act, with the reason recorded as a fact.

## 3. Change a workflow in `policy.yaml` (no code change, hot-reloaded)

The engine re-reads `backend/app/agent/policy.yaml` when the file changes; the Control room shows the live values.
On Azure, change it in git and let CI + deploy ship it (or re-run `deploy.sh`).

| Change | Edit | Effect to show |
| --- | --- | --- |
| Make PRs need an engineer's approval | `tools: open_pr: {approval: required, approver_role: engineer}` | Bug cases pause at *awaiting approval*; Vikram approves in Approvals; the run resumes and opens the PR |
| Fewer fix attempts | `budgets: max_fix_attempts: 1` | Scenario 5 escalates after the first failing test instead of trying again |
| Tighter budgets | `budgets: max_steps_per_run: 6` or `max_cost_usd_per_case: 0.05` | The run stops and escalates with "budget reached", never silently |
| Take a tool away from a stage | remove `query_db_readonly` under `stages: investigating` | The model is not offered it; if it tries, the call is denied with the reason |
| Forbid a tool outright | add it under `forbidden_tools` | Denied in every stage; shows as a blocked step and in the audit log |
| Faster reminders | `followups: chase_approval: {first_after_minutes: 1, ...}` then Control room → *Run now* | Approvals are chased immediately, with backoff on repeats |
| Mask another column | `tools: query_db_readonly: masked_columns: [..., amount]` | Every read of that column returns NULL, even through aliases or expressions |

## 4. Ask something new

Unseen-style problems the sandbox supports (not in any prompt or script): WhatsApp reminders stopped since late
November (paused template from a bad config copy), the dialer is slow in the evening (one carrier), a feature that
would break the RBI calling rule, a request for raw phone numbers (privacy). The eval suite covers each of them
(`backend/evals/scenarios/u*.yaml`).

## 5. Check the record

- Control room → audit chain → **Verify now**: recomputes every hash; tampering with any row breaks it at that row.
- Case → Activity: every model call and tool call with arguments, result, reason (`why`), tokens, cost and latency.
- Evaluations → start a run: scenarios run in an isolated database, so nothing you just did is affected.
