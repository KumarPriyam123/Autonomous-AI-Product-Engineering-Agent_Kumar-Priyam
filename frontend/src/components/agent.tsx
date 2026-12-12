// Agent-specific UI: question cards, classification events, escalation notes,
// the live "what is the agent doing" status and the activity timeline.
import { AnimatePresence, motion } from 'framer-motion'
import {
  ArrowRight,
  Ban,
  Bell,
  BookOpen,
  BookOpenCheck,
  Database,
  ExternalLink,
  FileCode2,
  FlaskConical,
  GitPullRequest,
  Globe,
  History,
  Lightbulb,
  Microscope,
  Scale,
  ScrollText,
  Search,
  Settings2,
  Brain,
  ChevronDown,
  CircleCheck,
  CircleHelp,
  FileText,
  GitCompareArrows,
  Layers,
  MessageCircleQuestion,
  NotebookPen,
  ShieldAlert,
  ShieldCheck,
  Siren,
  Tag,
  UserRound,
  Wrench,
  Zap,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Message, Step } from '@/lib/api'
import { cn, formatTime, STAGE_LABEL, TYPE_LABEL, usd } from '@/lib/utils'
import { AgentAvatar, Badge, typeTone } from './ui'

/* ------------------------------------------------------------------ step vocabulary */
const TOOL_META: Record<string, { label: string; live: string; icon: typeof Brain }> = {
  ask_user: { label: 'Asked the requester', live: 'Writing a question for you', icon: MessageCircleQuestion },
  record_fact: { label: 'Recorded a fact', live: 'Noting what it learned', icon: NotebookPen },
  update_summary: { label: 'Updated the case summary', live: 'Updating the case summary', icon: FileText },
  set_classification: { label: 'Classified the case', live: 'Deciding what kind of case this is', icon: Tag },
  find_similar_cases: { label: 'Looked for similar cases', live: 'Looking for similar cases', icon: Layers },
  search_knowledge: { label: 'Searched the knowledge base', live: 'Searching the knowledge base', icon: BookOpen },
  escalate: { label: 'Escalated to a human', live: 'Handing over to a human owner', icon: Siren },
  notify: { label: 'Sent a notification', live: 'Notifying a stakeholder', icon: Bell },
  query_logs: { label: 'Searched the logs', live: 'Searching production logs', icon: ScrollText },
  query_db_readonly: { label: 'Queried the read replica', live: 'Querying the read replica', icon: Database },
  call_api_readonly: { label: 'Called the CollectX API', live: 'Reproducing it through the API', icon: Globe },
  search_code: { label: 'Searched the code', live: 'Searching the code', icon: Search },
  read_file: { label: 'Read a source file', live: 'Reading the code', icon: FileCode2 },
  get_config: { label: 'Read a config file', live: 'Checking configuration', icon: Settings2 },
  get_config_history: { label: 'Read config history', live: 'Checking who changed the config', icon: History },
  get_business_rule: { label: 'Looked up a business rule', live: 'Checking the governing business rule', icon: BookOpenCheck },
  add_hypothesis: { label: 'Added a hypothesis', live: 'Forming a hypothesis', icon: Lightbulb },
  update_hypothesis: { label: 'Updated a hypothesis', live: 'Weighing the evidence', icon: Scale },
  conclude_investigation: { label: 'Concluded the investigation', live: 'Writing up the root cause', icon: Microscope },
  propose_fix: { label: 'Proposed a fix', live: 'Writing a fix', icon: Wrench },
  run_tests: { label: 'Ran the test suite', live: 'Running the test suite', icon: FlaskConical },
  open_pr: { label: 'Opened a pull request', live: 'Opening a pull request', icon: GitPullRequest },
  propose_decision: { label: 'Recorded a decision', live: 'Recording a product decision', icon: Scale },
  raise_conflict: { label: 'Raised a conflict', live: 'Flagging a conflict with an agreed decision', icon: GitCompareArrows },
  update_prd: { label: 'Wrote a new PRD version', live: 'Updating the PRD', icon: FileText },
  request_approval: { label: 'Requested approval', live: 'Sending the PRD for approval', icon: ShieldCheck },
  create_ticket: { label: 'Created a ticket', live: 'Creating engineering tickets', icon: Tag },
}

export function stepTitle(s: Step): string {
  if (s.kind === 'llm') {
    if (s.result_status === 'malformed') return 'Model output unusable, repairing'
    return s.result_preview && s.result_preview !== 'reply' ? 'Planned next actions' : 'Wrote a reply'
  }
  if (s.kind === 'policy') {
    if (s.result_status === 'escalated') return 'Escalated by the platform'
    if (s.result_status === 'needs_approval') return `Approval needed: ${s.tool_name}`
    return `Blocked by policy: ${s.tool_name}`
  }
  return TOOL_META[s.tool_name]?.label ?? s.tool_name.replace(/_/g, ' ')
}

export function liveLabel(s: Step | undefined): string {
  if (!s) return 'Reading the case'
  if (s.kind === 'llm') return s.result_status === 'malformed' ? 'Recovering from a bad model reply' : 'Thinking about the next step'
  if (s.kind === 'policy') return s.result_status === 'denied' ? 'A step was blocked by policy, changing approach' : 'Checking policy'
  return TOOL_META[s.tool_name]?.live ?? `Running ${s.tool_name}`
}

function StepIcon({ s }: { s: Step }) {
  const cls = 'h-3.5 w-3.5'
  if (s.kind === 'llm') return s.result_status === 'malformed' ? <Zap className={cls} /> : <Brain className={cls} />
  if (s.kind === 'policy') {
    if (s.result_status === 'escalated') return <Siren className={cls} />
    return s.result_status === 'needs_approval' ? <ShieldCheck className={cls} /> : <Ban className={cls} />
  }
  const Tool = TOOL_META[s.tool_name]?.icon
  return Tool ? <Tool className={cls} /> : <Wrench className={cls} />
}

const STATUS_TONE: Record<string, 'ok' | 'warn' | 'danger' | 'neutral' | 'brand'> = {
  ok: 'ok',
  denied: 'warn',
  needs_approval: 'warn',
  error: 'danger',
  malformed: 'danger',
  escalated: 'danger',
}

/* ------------------------------------------------------------------ question card */
export function QuestionCard({
  m,
  answered,
  interactive,
  onPick,
}: {
  m: Message
  answered: boolean
  interactive: boolean
  onPick: (text: string) => void
}) {
  const qs = m.meta.questions ?? []
  const preamble = qs.length ? m.content.split('\n\n')[0] : ''
  const hasPreamble = preamble && !qs.some((q) => preamble.includes(q.text.trim()))
  return (
    <AgentRow time={m.created_at}>
      <div
        className={cn(
          'relative overflow-hidden rounded-2xl rounded-tl-md border bg-surface',
          answered ? 'border-line' : 'border-brand/35 shadow-[var(--shadow-glow)]',
        )}
      >
        {!answered && <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-brand to-transparent" />}
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2">
          <span className={cn('flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-[0.08em]', answered ? 'text-fg-subtle' : 'text-brand-ink')}>
            <CircleHelp className="h-3.5 w-3.5" />
            {answered ? 'Answered' : qs.length > 1 ? `${qs.length} quick questions` : 'One quick question'}
          </span>
          {answered && <CircleCheck className="h-3.5 w-3.5 text-ok" />}
        </div>
        <div className="space-y-3 px-4 py-3">
          {hasPreamble && (
            <div className="prose-chat text-fg-muted">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{preamble}</ReactMarkdown>
            </div>
          )}
          {qs.map((q, i) => (
            <div key={i} className={cn(qs.length > 1 && 'flex gap-3')}>
              {qs.length > 1 && (
                <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-brand/15 font-mono text-[11px] text-brand-ink">{i + 1}</span>
              )}
              <div className="min-w-0 flex-1">
                <div className="text-[14.5px] font-medium leading-relaxed text-fg">{q.text}</div>
                {q.why && <div className="mt-1 text-[12.5px] leading-snug text-fg-subtle">Why I'm asking: {q.why}</div>}
                {!!q.options?.length && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {q.options.map((o) => (
                      <button
                        key={o}
                        type="button"
                        disabled={!interactive || answered}
                        onClick={() => onPick(o)}
                        className={cn(
                          'h-7 rounded-full border px-3 text-[12.5px] transition-colors',
                          interactive && !answered
                            ? 'border-brand/30 bg-brand/[0.08] text-brand-ink hover:border-brand/60 hover:bg-brand/15'
                            : 'border-line text-fg-subtle',
                        )}
                      >
                        {o}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </AgentRow>
  )
}

/* ------------------------------------------------------------------ classification event */
export function ClassificationEvent({ m }: { m: Message }) {
  const meta = m.meta
  const [open, setOpen] = useState(false)
  const label = meta.label ?? 'unknown'
  const human = meta.decided_by === 'human'
  const conf = Math.round((meta.confidence ?? 0) * 100)
  return (
    <motion.div initial={{ opacity: 0, scale: 0.98 }} animate={{ opacity: 1, scale: 1 }} className="relative py-1">
      <div className="absolute inset-x-0 top-1/2 h-px bg-line" />
      <div className="relative mx-auto max-w-[560px] rounded-2xl border border-line-strong bg-[#101018] shadow-[var(--shadow-card)]">
        <button type="button" onClick={() => setOpen((v) => !v)} className="flex w-full items-center gap-3 px-4 py-3 text-left" aria-expanded={open}>
          <div className={cn('grid h-8 w-8 shrink-0 place-items-center rounded-xl border', human ? 'border-warn/30 bg-warn/10 text-warn' : 'border-brand/30 bg-brand/10 text-brand-ink')}>
            {meta.previous_label ? <GitCompareArrows className="h-4 w-4" /> : <Tag className="h-4 w-4" />}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5 text-[13.5px] text-fg">
              {meta.previous_label ? (
                <>
                  <span className="text-fg-muted">Reclassified</span>
                  <Badge tone={typeTone(meta.previous_label)} className="line-through decoration-current/60">
                    {TYPE_LABEL[meta.previous_label] ?? meta.previous_label}
                  </Badge>
                  <ArrowRight className="h-3.5 w-3.5 text-fg-subtle" />
                  <Badge tone={typeTone(label)}>{TYPE_LABEL[label] ?? label}</Badge>
                </>
              ) : (
                <>
                  <span className="text-fg-muted">Classified as</span>
                  <Badge tone={typeTone(label)}>{TYPE_LABEL[label] ?? label}</Badge>
                </>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11.5px] text-fg-subtle">
              <span className="flex items-center gap-1">
                {human ? <UserRound className="h-3 w-3" /> : <Brain className="h-3 w-3" />}
                {human ? `${meta.actor_name ?? 'Human'} override` : 'Agent'}
              </span>
              <span>·</span>
              <span>{TRIGGER_LABEL[meta.trigger ?? ''] ?? meta.trigger}</span>
              {!human && (
                <>
                  <span>·</span>
                  <ConfidenceMeter value={conf} />
                </>
              )}
              {meta.stage_from && meta.stage_to && meta.stage_from !== meta.stage_to && (
                <>
                  <span>·</span>
                  <span>
                    {STAGE_LABEL[meta.stage_from] ?? meta.stage_from} → {STAGE_LABEL[meta.stage_to] ?? meta.stage_to}
                  </span>
                </>
              )}
            </div>
          </div>
          <ChevronDown className={cn('h-4 w-4 shrink-0 text-fg-subtle transition-transform', open && 'rotate-180')} />
        </button>
        <AnimatePresence initial={false}>
          {open && (
            <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
              <div className="space-y-2.5 border-t border-line px-4 py-3 text-[13px] leading-relaxed">
                <div>
                  <div className="mb-0.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">Why</div>
                  <div className="text-fg-muted">{meta.rationale}</div>
                </div>
                {meta.sufficiency && (
                  <div>
                    <div className="mb-0.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">Enough to proceed because</div>
                    <div className="text-fg-muted">{meta.sufficiency}</div>
                  </div>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.div>
  )
}

export const TRIGGER_LABEL: Record<string, string> = {
  initial: 'first assessment',
  new_fact: 'new information',
  evidence: 'new evidence',
  user_correction: 'requester correction',
  human_override: 'manual override',
}

export function ConfidenceMeter({ value }: { value: number }) {
  const tone = value >= 75 ? 'bg-ok' : value >= 50 ? 'bg-brand' : 'bg-warn'
  return (
    <span className="inline-flex items-center gap-1.5" title={`Confidence ${value}%`}>
      <span className="relative h-1 w-12 overflow-hidden rounded-full bg-white/[0.08]">
        <span className={cn('absolute inset-y-0 left-0 rounded-full', tone)} style={{ width: `${value}%` }} />
      </span>
      <span className="font-mono">{value}%</span>
    </span>
  )
}

/* ------------------------------------------------------------------ escalation */
export function EscalationNote({ m }: { m: Message }) {
  return (
    <AgentRow time={m.created_at}>
      <div className="overflow-hidden rounded-2xl rounded-tl-md border border-danger/25 bg-[linear-gradient(180deg,rgb(248_113_113/0.07),rgb(248_113_113/0.02))]">
        <div className="flex items-center gap-2 border-b border-danger/15 px-4 py-2 text-[11.5px] font-semibold uppercase tracking-[0.08em] text-danger">
          <ShieldAlert className="h-3.5 w-3.5" />
          {m.meta.repeat ? 'With a human owner' : `Handed to ${m.meta.to_role ?? 'a human'}`}
          {m.meta.reason && <span className="ml-auto truncate font-normal normal-case tracking-normal text-danger/80">{m.meta.reason}</span>}
        </div>
        <div className="prose-chat px-4 py-3">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
        </div>
      </div>
    </AgentRow>
  )
}

export function AgentRow({ time, children }: { time: string; children: ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }} className="flex gap-3">
      <AgentAvatar size={30} />
      <div className="min-w-0 max-w-[85%] flex-1">
        <div className="mb-1 flex items-center gap-2 text-[12px]">
          <span className="font-medium text-fg-muted">CredResolve agent</span>
          <span className="text-fg-subtle">{formatTime(time)}</span>
        </div>
        {children}
      </div>
    </motion.div>
  )
}

/* ------------------------------------------------------------------ investigation finding */
export function FindingCard({ m, onEvidence }: { m: Message; onEvidence: (id: number) => void }) {
  const code = m.meta.outcome === 'fix_code'
  const ev = m.meta.evidence ?? []
  return (
    <AgentRow time={m.created_at}>
      <div className={cn('overflow-hidden rounded-2xl rounded-tl-md border bg-surface shadow-[var(--shadow-card)]', code ? 'border-bug/25' : 'border-config/25')}>
        <div className={cn('flex items-center gap-2 border-b px-4 py-2 text-[11.5px] font-semibold uppercase tracking-[0.08em]', code ? 'border-bug/15 text-bug' : 'border-config/15 text-config')}>
          <Microscope className="h-3.5 w-3.5" />
          {code ? 'Root cause found · code defect' : 'Root cause found · no code change needed'}
        </div>
        <div className="space-y-3 px-4 py-3">
          <div className="prose-chat">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
          </div>
          {m.meta.root_cause && (
            <div className="rounded-xl border border-line bg-black/20 px-3 py-2.5">
              <div className="mb-0.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">Root cause</div>
              <div className="text-[12.5px] leading-relaxed text-fg-muted">{m.meta.root_cause}</div>
            </div>
          )}
          {ev.length > 0 && (
            <div>
              <div className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">Backed by</div>
              <div className="flex flex-col gap-1">
                {ev.map((e) => (
                  <button
                    key={e.id}
                    type="button"
                    onClick={() => onEvidence(e.id)}
                    className="group flex items-start gap-2 rounded-lg px-1.5 py-1 text-left hover:bg-white/[0.04]"
                  >
                    <span className="mt-px shrink-0 rounded-md border border-ok/25 bg-ok/[0.06] px-1.5 font-mono text-[11px] text-ok">E{e.id}</span>
                    <span className="min-w-0 text-[12px] leading-snug text-fg-muted group-hover:text-fg">{e.summary}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {!!m.meta.next_steps?.length && (
            <ul className="space-y-1 border-t border-line pt-2.5">
              {m.meta.next_steps.map((s) => (
                <li key={s} className="flex items-start gap-2 text-[12.5px] text-fg-muted">
                  <ArrowRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-fg-subtle" />
                  {s}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </AgentRow>
  )
}

/* ------------------------------------------------------------------ pull request */
export function PrCard({ m, onOpen }: { m: Message; onOpen: () => void }) {
  const local = !!m.meta.local
  return (
    <AgentRow time={m.created_at}>
      <div className="overflow-hidden rounded-2xl rounded-tl-md border border-ok/25 bg-[linear-gradient(180deg,rgb(52_211_153/0.07),rgb(52_211_153/0.015))]">
        <div className="flex items-start gap-3 px-4 py-3">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-ok/30 bg-ok/10 text-ok">
            <GitPullRequest className="h-4.5 w-4.5" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ok">{local ? 'Fix saved as a patch' : 'Pull request opened'}</div>
            <div className="mt-0.5 text-[14px] font-medium text-fg">{m.meta.title}</div>
            <div className="mt-1 flex flex-wrap items-center gap-x-2 font-mono text-[11px] text-fg-subtle">
              <span>{m.meta.branch}</span>
              {m.meta.files?.length ? <span>· {m.meta.files.join(', ')}</span> : null}
            </div>
            <p className="mt-2 text-[12.5px] leading-snug text-fg-muted">
              {local
                ? 'GitHub is not configured on this server, so the tested change was saved as a patch file. An engineer reviews and applies it.'
                : 'Tests passed in a clean copy of the sandbox. An engineer reviews and merges; the agent never merges.'}
            </p>
            <div className="mt-2.5 flex gap-2">
              {m.meta.pr_url && (
                <a href={m.meta.pr_url} target="_blank" rel="noreferrer" className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-ok/30 bg-ok/10 px-2.5 text-[12px] font-medium text-ok hover:bg-ok/15">
                  View on GitHub <ExternalLink className="h-3 w-3" />
                </a>
              )}
              <button type="button" onClick={onOpen} className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 text-[12px] font-medium text-fg-muted hover:bg-white/[0.04] hover:text-fg">
                <FileCode2 className="h-3.5 w-3.5" /> Diff and test output
              </button>
            </div>
          </div>
        </div>
      </div>
    </AgentRow>
  )
}

/* ------------------------------------------------------------------ live status */
export function LiveStatus({ steps }: { steps: Step[] | undefined }) {
  const runId = steps?.at(-1)?.run_id
  const current = steps?.filter((s) => s.run_id === runId) ?? []
  const last = current.at(-1)
  const label = liveLabel(last)
  return (
    <motion.div initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="flex gap-3" aria-live="polite">
      <AgentAvatar size={30} thinking />
      <div className="min-w-0 flex-1">
        <div className="inline-flex max-w-full items-center gap-2.5 rounded-2xl rounded-tl-md border border-line bg-surface px-4 py-2.5">
          <span className="flex gap-1">
            {[0, 1, 2].map((i) => (
              <motion.span
                key={i}
                className="h-1.5 w-1.5 rounded-full bg-brand-ink"
                animate={{ opacity: [0.25, 1, 0.25] }}
                transition={{ duration: 1.2, repeat: Infinity, delay: i * 0.18 }}
              />
            ))}
          </span>
          <AnimatePresence mode="wait">
            <motion.span key={label} initial={{ opacity: 0, y: 3 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -3 }} className="truncate text-[13px] text-fg-muted">
              {label}
            </motion.span>
          </AnimatePresence>
          {current.length > 0 && <span className="shrink-0 font-mono text-[11px] text-fg-subtle">step {current.length}</span>}
        </div>
      </div>
    </motion.div>
  )
}

/* ------------------------------------------------------------------ activity timeline */
export function ActivityTimeline({ steps, busy }: { steps: Step[]; busy: boolean }) {
  const runs = new Map<number, Step[]>()
  for (const s of steps) runs.set(s.run_id, [...(runs.get(s.run_id) ?? []), s])
  const ordered = [...runs.entries()].reverse()
  const totals = steps.reduce(
    (a, s) => ({ cost: a.cost + s.cost_usd, tin: a.tin + s.tokens_in, tout: a.tout + s.tokens_out, calls: a.calls + (s.kind === 'llm' ? 1 : 0) }),
    { cost: 0, tin: 0, tout: 0, calls: 0 },
  )
  const blocked = steps.filter((s) => s.kind === 'policy' && s.result_status === 'denied').length
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-3 gap-2">
        <MiniStat label="Model calls" value={String(totals.calls)} />
        <MiniStat label="Spend" value={usd(totals.cost)} />
        <MiniStat label="Blocked" value={String(blocked)} tone={blocked ? 'warn' : undefined} />
      </div>
      {ordered.map(([runId, list], idx) => (
        <RunGroup key={runId} runId={runId} steps={list} live={busy && idx === 0} />
      ))}
    </div>
  )
}

function MiniStat({ label, value, tone }: { label: string; value: string; tone?: 'warn' }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2">
      <div className="text-[11px] text-fg-subtle">{label}</div>
      <div className={cn('mt-0.5 font-mono text-[13px]', tone === 'warn' ? 'text-warn' : 'text-fg')}>{value}</div>
    </div>
  )
}

function RunGroup({ runId, steps, live }: { runId: number; steps: Step[]; live: boolean }) {
  const ms = steps.reduce((a, s) => a + s.latency_ms, 0)
  const cost = steps.reduce((a, s) => a + s.cost_usd, 0)
  return (
    <section>
      <div className="mb-2 flex items-center gap-2 text-[11.5px] text-fg-subtle">
        <span className="font-semibold uppercase tracking-[0.08em]">Run {runId}</span>
        {live && (
          <span className="flex items-center gap-1 text-brand-ink">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-ink" /> live
          </span>
        )}
        <span className="ml-auto font-mono">
          {steps.length} steps · {(ms / 1000).toFixed(1)}s · {usd(cost)}
        </span>
      </div>
      <ol className="relative space-y-2 before:absolute before:bottom-3 before:left-[13px] before:top-3 before:w-px before:bg-line">
        {steps.map((s) => (
          <StepRow key={s.id} s={s} />
        ))}
      </ol>
    </section>
  )
}

function StepRow({ s }: { s: Step }) {
  const [open, setOpen] = useState(false)
  const tone = STATUS_TONE[s.result_status] ?? 'neutral'
  const hasDetail = !!(s.result_preview || Object.keys(s.tool_args).length || (s.kind === 'llm' && s.reasoning))
  return (
    <motion.li initial={{ opacity: 0, x: -4 }} animate={{ opacity: 1, x: 0 }} className="relative flex gap-3">
      <div
        className={cn(
          'z-10 grid h-7 w-7 shrink-0 place-items-center rounded-lg border bg-surface',
          tone === 'ok' ? 'border-line text-fg-muted' : tone === 'warn' ? 'border-warn/40 text-warn' : tone === 'danger' ? 'border-danger/40 text-danger' : 'border-line text-fg-muted',
          s.kind === 'llm' && tone === 'ok' && 'text-brand-ink',
        )}
      >
        <StepIcon s={s} />
      </div>
      <div className="min-w-0 flex-1 rounded-lg border border-line bg-surface">
        <button
          type="button"
          disabled={!hasDetail}
          onClick={() => setOpen((v) => !v)}
          className="flex w-full items-start gap-2 px-3 py-2 text-left"
          aria-expanded={open}
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="truncate text-[12.5px] font-medium text-fg">{stepTitle(s)}</span>
              {s.result_status !== 'ok' && <Badge tone={tone}>{s.result_status.replace('_', ' ')}</Badge>}
            </div>
            {s.kind !== 'llm' && s.reasoning && <p className="mt-0.5 text-[12px] leading-snug text-fg-muted">{s.reasoning}</p>}
            {s.kind === 'llm' && s.result_preview && s.result_preview !== 'reply' && s.result_status === 'ok' && (
              <p className="mt-0.5 truncate font-mono text-[11px] text-fg-subtle">→ {s.result_preview}</p>
            )}
            <div className="mt-1 flex gap-2 font-mono text-[10.5px] text-fg-subtle">
              {s.kind === 'llm' ? (
                <>
                  <span>{s.model}</span>
                  <span>{s.tokens_in.toLocaleString()}↑ {s.tokens_out.toLocaleString()}↓</span>
                  <span>{usd(s.cost_usd)}</span>
                </>
              ) : (
                <span>{s.tool_name}</span>
              )}
              <span className="ml-auto">{s.latency_ms} ms</span>
            </div>
          </div>
          {hasDetail && <ChevronDown className={cn('mt-0.5 h-3.5 w-3.5 shrink-0 text-fg-subtle transition-transform', open && 'rotate-180')} />}
        </button>
        {open && (
          <div className="space-y-2 border-t border-line px-3 py-2">
            {s.kind === 'llm' && s.reasoning && <Detail label="Model said">{s.reasoning}</Detail>}
            {Object.keys(s.tool_args).length > 0 && <Detail label="Arguments" mono>{JSON.stringify(s.tool_args, null, 2)}</Detail>}
            {s.result_preview && s.kind !== 'llm' && <Detail label={s.result_status === 'ok' ? 'Result' : 'Reason'} mono>{s.result_preview}</Detail>}
          </div>
        )}
      </div>
    </motion.li>
  )
}

function Detail({ label, children, mono }: { label: string; children: ReactNode; mono?: boolean }) {
  return (
    <div>
      <div className="mb-0.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">{label}</div>
      <div className={cn('max-h-48 overflow-auto whitespace-pre-wrap break-words text-[11.5px] leading-snug text-fg-muted', mono && 'font-mono')}>{children}</div>
    </div>
  )
}
