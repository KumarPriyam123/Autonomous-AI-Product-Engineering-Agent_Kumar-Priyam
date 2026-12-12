# Demo script: the five scenarios

About 20 minutes. Works on a local run (`make api` + `make web`, or `docker compose up`) or the Azure URL.

**Before you start**
- With `GEMINI_API_KEY` set, use **live** mode: the real model makes every decision. Without it, **replay** mode
  plays pre-written model decisions through the same loop, tools and sandbox, paced so you can watch.
- Fresh data: `cd backend && python -m app.seed --reset` (Scenario 4 plays once per database because it builds on CR-1004).
- Open two browser windows: one signed in as the requester (Priya or Rahul), one as the reviewer role named in each
  step. All demo personas use the password `demo1234`.
- Every screen: ⌘K / Ctrl+K jumps anywhere. The case page has a **Conversation / Investigation** switch, an activity
  panel streaming each model and tool step (with cost and latency), and the stage rail at the top.

Opening line: *"Business users describe problems in their own words. CredResolve works out what they mean, asks only
what it can't find out, classifies the request, and then owns it until the requester says it's solved."*

---

## 1. "The collection dashboard is showing incorrect numbers" (bug → fix → PR)

**Start:** Demo scenarios → *Dashboard shows wrong numbers* → Start (live or replay). You are Priya (Ops).

**Point out, in order**
1. It does not ask "which dashboard?" or "what's wrong?". It looks up the business rule for *collected amount*
   first (activity panel: `search_knowledge`, `get_business_rule`), records the two numbers Priya gave as facts.
2. Classified **bug** with a rationale and a sufficiency statement (what is known, what is still unknown).
3. Investigation tab: hypotheses (reversals counted? timezone?), evidence cards from `call_api_readonly` (dashboard
   vs ledger), `query_db_readonly` (the gap SQL), `search_code` / `read_file` on `collectx/dashboard.py`.
4. Root cause, two parts: reversed payments are counted, and days are bucketed by UTC instead of IST.
5. Fix: search/replace edits, a regression test added, `run_tests` green, `open_pr` (a real PR with `GITHUB_TOKEN`,
   otherwise a saved patch). Case moves to **tracking**; the inline diff preview is in the chat.

**Say:** "Read-only by construction: there is no tool that writes production. The only way code changes is a PR."

## 2. "We need AI to improve agent productivity" (vague → PRD → approval → tickets)

**Start:** *A vague "use AI" request*. You are Priya.

1. It challenges "need AI": what work, which users, how much time, what success looks like. Two questions at most.
2. After Priya's answers (after-call work; 34 → 45 connected calls a day; 300 agents in Pune and Jaipur), it
   proposes a **no-AI option first** (one-tap disposition, note templates) and an AI-notes pilot.
3. Product tab: PRD v1 → v2 with problem, users, impact, success metric, decisions with sources, open questions.
   Unsupported ideas stay *proposed*, never invented as requirements.
4. Sign in as **Meera** (approver) → Approvals → approve. Back on the case: three tickets with acceptance criteria and
   dependencies, and a note that the pilot waits for Compliance.

## 3. "Agents can't call after 7 PM, the dialer is broken" (bug → config, no code change)

**Start:** *The dialer is "broken" after 7 PM*. You are Priya.

1. Starts as a **bug** (it is described as one). It reproduces with the dialer API, then finds
   `config/calling_hours.yaml`, the history entry (Compliance, 12 Aug 2022, approval COMP-2022-031) and the RBI rule.
   Note it ranks the *current* rule above the outdated 09:00-21:00 wiki page.
2. **Reclassifies to config** on evidence, with the reason, in the chat. No fix attempt, no PR.
3. Explains in plain words why 19:00 is intended and asks Priya to confirm (validation card: Solved / Not solved).

**Say:** "The hardest part of this scenario is *not* fixing it."

## 4. Finance and Ops want different reports (conflict on an agreed decision)

**Start:** *Finance and Ops want different reports*. Plays on CR-1004, Finance's approved daily CSV export.

1. Priya asks for an hourly Excel file. The agent sees it contradicts two **agreed** decisions (daily, CSV) and
   raises **conflicts** instead of overwriting; Finance's decisions stay in force.
2. It asks Priya *why* (rebalancing agents mid-day) and suggests an option serving both: keep the daily CSV, add an
   intraday view by centre.
3. Sign in as **Ananya** (PM) → Approvals → Conflicts → resolve (combine / keep existing). PRD v3 and the v1 → v3 diff.
4. **Meera** approves; one new ticket for the intraday view; the CSV tickets continue unchanged.

## 5. "The EMI schedule doesn't add up" (first fix fails, second passes)

**Start:** *EMI schedule is short by a paisa*. You are Rahul (Finance).

1. Finds `emi.split_amount` rounding each instalment (333.33 × 3 = 999.99).
2. Attempt 1 rounds up: `test_schedule_never_overcharges` **fails** (1000.02). The test output is in the fix card.
3. It reads the failure, changes approach (remainder on the last instalment), attempt 2 passes, PR opened.
4. Optional: Control room → *Force fix tests to fail* → start it again. After 3 attempts it stops and **escalates**
   to an engineer with the full report, and tells Rahul.

---

## Close: ownership, learning and proof

- **Vikram** (engineer) → the dashboard case → *Mark merged*: the case moves to validating and asks Priya to confirm.
  As Priya: *Not solved* reopens it with her reason as a fact; *Solved* closes it.
- Thumbs down + correction on any agent message becomes a **lesson** (Knowledge → Lessons) used on similar cases.
- **Insights**: resolution, override and reopen rates, cost and latency per case.
- **Evaluations**: 25 scenarios (the five above, 12 variants incl. injected faults, 8 unseen-style problems), with
  deterministic checks and an LLM judge. See [EVALS.md](EVALS.md).
- **Control room**: audit hash chain verification, fault switches, the live policy. Then go to the
  [live session playbook](LIVE_SESSION_PLAYBOOK.md).
