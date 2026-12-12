// Product path UI: the PRD document with version history and diff, the decision log,
// conflict resolution, approval decisions and tickets, plus the chat cards for each event.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import {
  ArrowRight,
  BadgeCheck,
  Check,
  CircleDashed,
  ClipboardCheck,
  FileDiff,
  FileText,
  GitMerge,
  Lightbulb,
  Lock,
  Scale,
  ShieldCheck,
  Sparkles,
  Swords,
  Ticket as TicketIcon,
  Undo2,
  UserRound,
  X,
} from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { toast } from 'sonner'
import { api, type Approval, type Conflict, type Decision, type Message, type Prd, type PrdBody, type Product, type Ticket } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, formatTime, ROLE_LABEL, timeAgo } from '@/lib/utils'
import { AgentRow } from './agent'
import { Avatar, Badge, Button, EmptyState, SectionLabel, Skeleton, Textarea, type Tone } from './ui'

/* ------------------------------------------------------------------ vocab */
export const PRD_STATUS: Record<string, { label: string; tone: Tone }> = {
  draft: { label: 'Draft', tone: 'neutral' },
  in_review: { label: 'Awaiting approval', tone: 'warn' },
  approved: { label: 'Approved', tone: 'ok' },
  superseded: { label: 'Superseded', tone: 'neutral' },
  changes_requested: { label: 'Changes requested', tone: 'danger' },
}

const DECISION_STATUS: Record<string, { label: string; tone: Tone }> = {
  agreed: { label: 'Agreed', tone: 'ok' },
  proposed: { label: 'Proposed', tone: 'brand' },
  superseded: { label: 'Superseded', tone: 'neutral' },
  rejected: { label: 'Not adopted', tone: 'neutral' },
}

const OUTCOME_LABEL: Record<string, string> = {
  keep_existing: 'Kept the agreed decision',
  accept_new: 'Accepted the new input',
  combine: 'Agreed a combined decision',
}

const TICKET_TONE: Record<string, Tone> = { todo: 'neutral', in_progress: 'brand', blocked: 'danger', in_review: 'warn', done: 'ok' }

/* ------------------------------------------------------------------ the product workspace */
export function ProductView({ caseId, product, onOpenChat }: { caseId: number; product: Product | undefined; onOpenChat?: () => void }) {
  const [tab, setTab] = useState<'prd' | 'decisions' | 'conflicts' | 'tickets'>('prd')
  if (!product) {
    return (
      <div className="space-y-3 p-6">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-[50vh]" />
      </div>
    )
  }
  const open = product.conflicts.filter((c) => c.status === 'open').length
  const tabs = [
    ['prd', 'PRD', FileText, product.prds.length ? `v${product.prds.at(-1)!.version}` : null],
    ['decisions', 'Decisions', Scale, product.decisions.length || null],
    ['conflicts', 'Conflicts', Swords, product.conflicts.length || null],
    ['tickets', 'Tickets', TicketIcon, product.tickets.length || null],
  ] as const
  return (
    <div className="mx-auto max-w-[920px] px-6 py-6">
      <div className="mb-5 flex flex-wrap items-center gap-1 rounded-xl border border-line bg-surface p-1" role="tablist" aria-label="Product workspace">
        {tabs.map(([k, label, Icon, count]) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={cn(
              'flex h-8 flex-1 items-center justify-center gap-1.5 rounded-lg px-3 text-[12.5px] font-medium transition-colors',
              tab === k ? 'bg-white/[0.07] text-fg' : 'text-fg-subtle hover:text-fg-muted',
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
            {count !== null && <span className="font-mono text-[11px] font-normal text-fg-subtle">{count}</span>}
            {k === 'conflicts' && open > 0 && <span className="h-1.5 w-1.5 rounded-full bg-warn" aria-label={`${open} open`} />}
          </button>
        ))}
      </div>
      {tab === 'prd' && <PrdPanel caseId={caseId} prds={product.prds} openConflicts={open} onConflicts={() => setTab('conflicts')} onOpenChat={onOpenChat} />}
      {tab === 'decisions' && <DecisionLog decisions={product.decisions} />}
      {tab === 'conflicts' && <ConflictList conflicts={product.conflicts} caseId={caseId} />}
      {tab === 'tickets' && <TicketList tickets={product.tickets} />}
    </div>
  )
}

/* ------------------------------------------------------------------ PRD */
function PrdPanel({ caseId, prds, openConflicts, onConflicts, onOpenChat }: { caseId: number; prds: Prd[]; openConflicts: number; onConflicts: () => void; onOpenChat?: () => void }) {
  const latest = prds.at(-1)
  const [selected, setSelected] = useState<number | null>(null)
  const [compare, setCompare] = useState<number | null>(null)
  if (!latest) {
    return (
      <EmptyState
        icon={<FileText className="h-5 w-5" />}
        title="No PRD yet"
        body="The agent writes the first version once it knows the problem, who is affected and the impact. Every later version is kept, so nothing agreed is ever lost."
        action={onOpenChat && <Button variant="secondary" size="sm" onClick={onOpenChat}>Back to the conversation</Button>}
      />
    )
  }
  const prd = prds.find((p) => p.version === selected) ?? latest
  const inForce = [...prds].reverse().find((p) => p.status === 'approved')
  const others = prds.filter((p) => p.version !== prd.version)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="mr-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">Versions</span>
        {prds.map((p) => (
          <button
            key={p.id}
            onClick={() => {
              setSelected(p.version)
              if (compare === p.version) setCompare(null)
            }}
            className={cn(
              'flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-[12px] transition-colors',
              p.version === prd.version ? 'border-brand/50 bg-brand/12 text-brand-ink' : 'border-line text-fg-muted hover:bg-white/[0.04]',
            )}
            title={`${PRD_STATUS[p.status]?.label ?? p.status} · ${timeAgo(p.created_at)}`}
          >
            <span className="font-mono">v{p.version}</span>
            <span className={cn('h-1.5 w-1.5 rounded-full', p.status === 'approved' ? 'bg-ok' : p.status === 'in_review' ? 'bg-warn' : p.status === 'changes_requested' ? 'bg-danger' : 'bg-fg-subtle/60')} />
          </button>
        ))}
        {others.length > 0 && (
          <div className="ml-auto flex items-center gap-1.5">
            <FileDiff className="h-3.5 w-3.5 text-fg-subtle" />
            <label htmlFor="cmp" className="text-[12px] text-fg-subtle">Compare with</label>
            <select
              id="cmp"
              value={compare ?? ''}
              onChange={(e) => setCompare(e.target.value ? Number(e.target.value) : null)}
              className="h-7 rounded-lg border border-line-strong bg-surface-2 px-2 text-[12px] text-fg focus:border-brand/60 focus:outline-none"
            >
              <option value="">nothing</option>
              {others.map((p) => (
                <option key={p.id} value={p.version}>v{p.version} ({PRD_STATUS[p.status]?.label ?? p.status})</option>
              ))}
            </select>
          </div>
        )}
      </div>

      {openConflicts > 0 && (
        <button onClick={onConflicts} className="flex w-full items-center gap-3 rounded-xl border border-warn/30 bg-warn/[0.06] px-4 py-2.5 text-left text-[13px] hover:bg-warn/[0.09]">
          <Swords className="h-4 w-4 shrink-0 text-warn" />
          <span className="flex-1 text-fg-muted">
            <span className="font-medium text-warn">{openConflicts} open conflict{openConflicts > 1 ? 's' : ''}.</span>{' '}
            {inForce ? `The agreed decisions in approved v${inForce.version} stay in force until a PM or approver decides.` : 'Agreed decisions stay in force until a PM or approver decides.'}
          </span>
          <ArrowRight className="h-4 w-4 text-fg-subtle" />
        </button>
      )}

      {compare !== null ? (
        <PrdDiff caseId={caseId} from={Math.min(compare, prd.version)} to={Math.max(compare, prd.version)} />
      ) : (
        <PrdDocument prd={prd} inForce={inForce} />
      )}
    </div>
  )
}

export function PrdDocument({ prd, inForce, compact }: { prd: Prd; inForce?: Prd; compact?: boolean }) {
  const b = prd.body
  const st = PRD_STATUS[prd.status] ?? { label: prd.status, tone: 'neutral' as Tone }
  return (
    <article className="overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow-card)]">
      <header className="relative border-b border-line px-6 pb-4 pt-5">
        <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-brand/60 to-transparent" />
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-fg-subtle">
          <span className="font-mono">PRD v{prd.version}</span>
          <Badge tone={st.tone} dot>{st.label}</Badge>
          {prd.approved_by && prd.approved_at && (
            <span className="flex items-center gap-1 text-ok"><BadgeCheck className="h-3.5 w-3.5" /> {prd.approved_by.name}, {new Date(prd.approved_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}</span>
          )}
          {inForce && inForce.id !== prd.id && <span>· approved v{inForce.version} is in force</span>}
          {b.requirements_changed_since_approval === false && <Badge tone="ok">Requirements unchanged</Badge>}
          {b.requirements_changed_since_approval === true && prd.status !== 'approved' && <Badge tone="warn">Requirements changed</Badge>}
          <span className="ml-auto">{timeAgo(prd.created_at)}</span>
        </div>
        <h2 className="mt-1.5 text-[19px] font-semibold tracking-tight">{prd.title}</h2>
        {b.change_summary && (
          <p className="mt-2 flex items-start gap-2 text-[13px] leading-relaxed text-fg-muted">
            <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-ink" />
            <span>{b.change_summary}</span>
          </p>
        )}
      </header>
      <div className={cn('grid gap-x-8 gap-y-5 px-6 py-5', !compact && 'md:grid-cols-2')}>
        <Prose label="Problem" text={b.problem} wide />
        <Prose label="Affected users" text={b.affected_users} />
        <Prose label="Impact" text={b.impact} />
        <Prose label="Current workaround" text={b.current_workaround} wide />
        <Bullets label="Success metrics" items={b.success_metrics} icon={<ClipboardCheck className="h-3.5 w-3.5 text-ok" />} wide />
      </div>
      <Section label="Requirements" hint="From agreed decisions only">
        {b.requirements?.length ? (
          <ul className="space-y-2">
            {b.requirements.map((r) => (
              <li key={r.decision_id} className="flex items-start gap-3 rounded-xl border border-ok/20 bg-ok/[0.04] px-3.5 py-2.5">
                <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" />
                <div className="min-w-0 flex-1">
                  <div className="text-[13.5px] leading-relaxed text-fg">{r.statement}</div>
                  <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11.5px] text-fg-subtle">
                    <span className="font-mono">{r.topic}</span>
                    <span>· {r.source}</span>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-fg-subtle">Nothing agreed yet. Suggestions stay below as proposals until a stakeholder agrees.</p>
        )}
      </Section>
      {!!b.conflicts?.length && (
        <Section label="Open conflicts" tone="warn">
          <ul className="space-y-2">
            {b.conflicts.map((c) => (
              <li key={c.conflict_id} className="rounded-xl border border-warn/25 bg-warn/[0.04] px-3.5 py-2.5 text-[13px]">
                <div className="font-mono text-[11.5px] text-warn">{c.topic}</div>
                <div className="mt-1 text-fg-muted"><span className="text-fg">In force:</span> {c.agreed} <span className="text-fg-subtle">({c.agreed_by})</span></div>
                <div className="text-fg-muted"><span className="text-fg">Asked:</span> {c.incoming} <span className="text-fg-subtle">({c.incoming_by})</span></div>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {!!b.proposed?.length && (
        <Section label="Proposed, not yet agreed" hint="Never treated as requirements">
          <ul className="space-y-2">
            {b.proposed.map((r) => (
              <li key={r.decision_id} className="flex items-start gap-3 rounded-xl border border-dashed border-line-strong px-3.5 py-2.5">
                <CircleDashed className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-ink" />
                <div className="min-w-0">
                  <div className="text-[13.5px] text-fg-muted">{r.statement}</div>
                  <div className="mt-0.5 text-[11.5px] text-fg-subtle"><span className="font-mono">{r.topic}</span> · {r.source}</div>
                </div>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {!!b.alternatives?.length && (
        <Section label="Alternatives considered">
          <div className={cn('grid gap-2', !compact && 'sm:grid-cols-2')}>
            {b.alternatives.map((a, i) => (
              <div key={i} className={cn('rounded-xl border px-3.5 py-3', a.recommended ? 'border-brand/35 bg-brand/[0.05]' : 'border-line bg-black/10')}>
                <div className="flex items-start gap-2">
                  <Lightbulb className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', a.recommended ? 'text-brand-ink' : 'text-fg-subtle')} />
                  <div className="text-[13px] font-medium leading-snug text-fg">{a.option}</div>
                </div>
                {a.tradeoffs && <p className="mt-1.5 pl-5.5 text-[12.5px] leading-relaxed text-fg-subtle">{a.tradeoffs}</p>}
                {a.recommended && <div className="mt-2 pl-5.5"><Badge tone="brand">Recommended</Badge></div>}
              </div>
            ))}
          </div>
        </Section>
      )}
      <div className={cn('grid gap-x-8 gap-y-5 border-t border-line px-6 py-5', !compact && 'md:grid-cols-2')}>
        <Bullets label="Acceptance criteria" items={b.acceptance_criteria} icon={<Check className="h-3.5 w-3.5 text-ok" />} wide />
        <Bullets label="Existing capabilities" items={b.existing_capabilities} />
        <Bullets label="Dependencies" items={b.dependencies} />
        <Bullets label="Edge cases" items={b.edge_cases} />
        <Bullets label="Open questions" items={b.open_questions} tone="warn" />
        <Bullets label="Out of scope" items={b.out_of_scope} />
      </div>
    </article>
  )
}

function Section({ label, hint, tone, children }: { label: string; hint?: string; tone?: 'warn'; children: ReactNode }) {
  return (
    <section className="border-t border-line px-6 py-5">
      <div className="mb-2.5 flex items-baseline gap-2">
        <span className={cn('text-[11px] font-semibold uppercase tracking-[0.08em]', tone === 'warn' ? 'text-warn' : 'text-fg-subtle')}>{label}</span>
        {hint && <span className="text-[11.5px] text-fg-subtle/80">{hint}</span>}
      </div>
      {children}
    </section>
  )
}

function Prose({ label, text, wide }: { label: string; text?: string; wide?: boolean }) {
  if (!text) return null
  return (
    <div className={cn(wide && 'md:col-span-2')}>
      <SectionLabel>{label}</SectionLabel>
      <p className="text-[13.5px] leading-relaxed text-fg-muted">{text}</p>
    </div>
  )
}

function Bullets({ label, items, icon, wide, tone }: { label: string; items?: string[]; icon?: ReactNode; wide?: boolean; tone?: 'warn' }) {
  if (!items?.length) return null
  return (
    <div className={cn(wide && 'md:col-span-2')}>
      <div className={cn('mb-2 text-[11px] font-semibold uppercase tracking-[0.08em]', tone === 'warn' ? 'text-warn' : 'text-fg-subtle')}>{label}</div>
      <ul className="space-y-1.5">
        {items.map((x, i) => (
          <li key={i} className="flex items-start gap-2 text-[13px] leading-relaxed text-fg-muted">
            {icon ?? <span className="mt-[9px] h-1 w-1 shrink-0 rounded-full bg-fg-subtle" />}
            <span className="min-w-0">{x}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function PrdDiff({ caseId, from, to }: { caseId: number; from: number; to: number }) {
  const { data, isLoading } = useQuery({ queryKey: ['prd-diff', caseId, from, to], queryFn: () => api.prdDiff(caseId, from, to) })
  const [showSame, setShowSame] = useState(false)
  if (isLoading || !data) return <Skeleton className="h-80" />
  const changed = data.sections.filter((s) => s.changed)
  const same = data.sections.filter((s) => !s.changed)
  const added = changed.reduce((n, s) => n + s.lines.filter((l) => l.op === 'added').length, 0)
  const removed = changed.reduce((n, s) => n + s.lines.filter((l) => l.op === 'removed').length, 0)
  return (
    <div className="overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow-card)]">
      <div className="flex items-center gap-3 border-b border-line px-5 py-3 text-[12.5px]">
        <FileDiff className="h-4 w-4 text-brand-ink" />
        <span className="font-medium text-fg">v{from} → v{to}</span>
        <span className="font-mono text-ok">+{added}</span>
        <span className="font-mono text-danger">−{removed}</span>
        <span className="text-fg-subtle">{changed.length} section{changed.length === 1 ? '' : 's'} changed</span>
        {same.length > 0 && (
          <button onClick={() => setShowSame((v) => !v)} className="ml-auto text-[12px] text-fg-subtle hover:text-fg">
            {showSame ? 'Hide' : 'Show'} {same.length} unchanged
          </button>
        )}
      </div>
      <div className="divide-y divide-line">
        {(showSame ? data.sections : changed).map((s) => (
          <div key={s.key} className="px-5 py-3.5">
            <div className="mb-1.5 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">
              {s.title}
              {!s.changed && <span className="font-normal normal-case tracking-normal">· unchanged</span>}
            </div>
            <div className="space-y-0.5 font-mono text-[12px] leading-relaxed">
              {s.lines.map((l, i) => (
                <div
                  key={i}
                  className={cn(
                    'flex gap-2 rounded-md px-2 py-0.5',
                    l.op === 'added' && 'bg-ok/[0.08] text-ok',
                    l.op === 'removed' && 'bg-danger/[0.08] text-danger/90 line-through decoration-danger/40',
                    l.op === 'same' && 'text-fg-subtle',
                  )}
                >
                  <span className="w-3 shrink-0 select-none">{l.op === 'added' ? '+' : l.op === 'removed' ? '−' : ' '}</span>
                  <span className="min-w-0 whitespace-pre-wrap font-sans text-[12.5px]">{l.text}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
        {!changed.length && !showSame && <p className="px-5 py-6 text-center text-[13px] text-fg-subtle">These versions say the same thing.</p>}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ decisions */
function DecisionLog({ decisions }: { decisions: Decision[] }) {
  const [history, setHistory] = useState(false)
  if (!decisions.length)
    return <EmptyState icon={<Scale className="h-5 w-5" />} title="No decisions yet" body="Each scope, behaviour or metric choice is recorded here with who made it. The agent's own suggestions stay proposed until a stakeholder agrees." />
  const live = decisions.filter((d) => ['agreed', 'proposed'].includes(d.status))
  const past = decisions.filter((d) => !['agreed', 'proposed'].includes(d.status))
  const byId = Object.fromEntries(decisions.map((d) => [d.id, d]))
  return (
    <div className="space-y-4">
      <div className="overflow-hidden rounded-2xl border border-line bg-surface">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-line text-[11px] uppercase tracking-[0.08em] text-fg-subtle">
              <th className="px-4 py-2.5 font-semibold">Topic</th>
              <th className="px-4 py-2.5 font-semibold">Decision</th>
              <th className="px-4 py-2.5 font-semibold">Source</th>
              <th className="px-4 py-2.5 font-semibold">Status</th>
            </tr>
          </thead>
          <tbody>
            {(history ? decisions : live).map((d) => (
              <DecisionRow key={d.id} d={d} replaces={d.supersedes_id ? byId[d.supersedes_id] : undefined} />
            ))}
          </tbody>
        </table>
      </div>
      {past.length > 0 && (
        <button onClick={() => setHistory((v) => !v)} className="flex items-center gap-1.5 text-[12.5px] text-fg-subtle hover:text-fg">
          <Undo2 className="h-3.5 w-3.5" />
          {history ? 'Hide' : 'Show'} {past.length} earlier or not adopted decision{past.length > 1 ? 's' : ''} (kept for the record)
        </button>
      )}
    </div>
  )
}

function DecisionRow({ d, replaces }: { d: Decision; replaces?: Decision }) {
  const st = DECISION_STATUS[d.status] ?? { label: d.status, tone: 'neutral' as Tone }
  const faded = !['agreed', 'proposed'].includes(d.status)
  return (
    <tr className={cn('border-b border-line align-top last:border-0', faded && 'opacity-55')}>
      <td className="px-4 py-3 font-mono text-[11.5px] text-fg-muted">D{d.id} · {d.topic}</td>
      <td className="px-4 py-3">
        <div className={cn('leading-relaxed text-fg', faded && 'line-through decoration-fg-subtle/50')}>{d.statement}</div>
        {d.rationale && <div className="mt-0.5 text-[12px] text-fg-subtle">{d.rationale}</div>}
        {replaces && <div className="mt-0.5 text-[11.5px] text-fg-subtle">Replaces D{replaces.id}</div>}
      </td>
      <td className="px-4 py-3">
        {d.source_user ? (
          <span className="flex items-center gap-2 whitespace-nowrap text-[12.5px] text-fg-muted">
            <Avatar name={d.source_user.name} color={d.source_user.avatar_color} size={20} />
            {d.source_user.name}
          </span>
        ) : (
          <span className="flex items-center gap-1.5 whitespace-nowrap text-[12.5px] text-fg-subtle"><Sparkles className="h-3.5 w-3.5" /> Agent suggestion</span>
        )}
        {d.source_message_id && <div className="mt-0.5 text-[11px] text-fg-subtle">message #{d.source_message_id}</div>}
      </td>
      <td className="px-4 py-3">
        <Badge tone={st.tone}>{st.label}</Badge>
        {d.approved_by && d.status === 'agreed' && <div className="mt-1 flex items-center gap-1 whitespace-nowrap text-[11px] text-ok"><ShieldCheck className="h-3 w-3" /> {d.approved_by.name}</div>}
      </td>
    </tr>
  )
}

/* ------------------------------------------------------------------ conflicts */
function ConflictList({ conflicts, caseId }: { conflicts: Conflict[]; caseId: number }) {
  if (!conflicts.length)
    return <EmptyState icon={<Swords className="h-5 w-5" />} title="No conflicts" body="When someone asks for something that contradicts an agreed decision, the agent raises it here instead of silently changing the PRD." />
  return (
    <div className="space-y-4">
      {[...conflicts].reverse().map((c) => <ConflictPanel key={c.id} c={c} caseId={caseId} />)}
    </div>
  )
}

export function ConflictPanel({ c, caseId, showCase }: { c: Conflict; caseId: number; showCase?: boolean }) {
  const { can } = useAuth()
  const open = c.status === 'open'
  return (
    <div className={cn('overflow-hidden rounded-2xl border bg-surface shadow-[var(--shadow-card)]', open ? 'border-warn/30' : 'border-line')}>
      <div className={cn('flex flex-wrap items-center gap-2 border-b px-5 py-3', open ? 'border-warn/20 bg-warn/[0.04]' : 'border-line')}>
        <Swords className={cn('h-4 w-4', open ? 'text-warn' : 'text-fg-subtle')} />
        <span className="font-mono text-[12.5px] text-fg">{c.topic}</span>
        {showCase && <span className="truncate text-[12.5px] text-fg-subtle">· <span className="font-mono">{c.case_key}</span> {c.case_title}</span>}
        <span className="ml-auto flex items-center gap-2 text-[12px] text-fg-subtle">
          {timeAgo(c.created_at)}
          <Badge tone={open ? 'warn' : 'ok'} dot>{open ? 'Open' : 'Resolved'}</Badge>
        </span>
      </div>
      <div className="grid gap-px bg-line md:grid-cols-2">
        <Side label="Agreed · in force" icon={<Lock className="h-3.5 w-3.5" />} tone="ok" d={c.existing} dim={!open && c.winning?.id !== c.existing.id} />
        <Side label="New input" icon={<UserRound className="h-3.5 w-3.5" />} tone="warn" d={c.incoming} dim={!open && c.winning?.id !== c.incoming.id} />
      </div>
      {open && c.suggestion && (
        <div className="flex items-start gap-2.5 border-t border-line px-5 py-3">
          <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-ink" />
          <div className="text-[13px] leading-relaxed text-fg-muted"><span className="font-medium text-brand-ink">Agent's suggestion: </span>{c.suggestion}</div>
        </div>
      )}
      {open ? (
        can('conflict.resolve') ? (
          <ResolveForm c={c} caseId={caseId} />
        ) : (
          <div className="border-t border-line px-5 py-3 text-[12.5px] text-fg-subtle">A product manager or the approver decides. Until then the agreed decision applies.</div>
        )
      ) : (
        <div className="space-y-1.5 border-t border-line px-5 py-3.5">
          <div className="flex items-center gap-2 text-[12.5px] text-fg">
            <GitMerge className="h-3.5 w-3.5 text-ok" />
            <span className="font-medium">{OUTCOME_LABEL[c.outcome] ?? c.outcome}</span>
            {c.resolved_by && <span className="text-fg-subtle">by {c.resolved_by.name}{c.resolved_at ? `, ${timeAgo(c.resolved_at)}` : ''}</span>}
          </div>
          {c.winning && c.outcome === 'combine' && <p className="pl-5.5 text-[13px] leading-relaxed text-fg-muted">{c.winning.statement}</p>}
          {c.resolution && <p className="pl-5.5 text-[12.5px] italic leading-relaxed text-fg-subtle">“{c.resolution}”</p>}
        </div>
      )}
    </div>
  )
}

function Side({ label, icon, tone, d, dim }: { label: string; icon: ReactNode; tone: 'ok' | 'warn'; d: Decision; dim?: boolean }) {
  return (
    <div className={cn('bg-surface px-5 py-4', dim && 'opacity-50')}>
      <div className={cn('mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.08em]', tone === 'ok' ? 'text-ok' : 'text-warn')}>
        {icon}
        {label}
      </div>
      <p className={cn('text-[14px] leading-relaxed text-fg', dim && 'line-through decoration-fg-subtle/50')}>{d.statement}</p>
      <div className="mt-2.5 flex items-center gap-2 text-[12px] text-fg-subtle">
        {d.source_user && <Avatar name={d.source_user.name} color={d.source_user.avatar_color} size={20} />}
        <span>{d.source_user ? `${d.source_user.name} · ${d.source_user.team}` : 'Agent suggestion'}</span>
        {d.approved_by && <span className="flex items-center gap-1 text-ok"><ShieldCheck className="h-3 w-3" /> approved by {d.approved_by.name}</span>}
      </div>
    </div>
  )
}

function ResolveForm({ c, caseId }: { c: Conflict; caseId: number }) {
  const qc = useQueryClient()
  const [outcome, setOutcome] = useState<'keep_existing' | 'accept_new' | 'combine' | ''>('')
  const [statement, setStatement] = useState('')
  const [rationale, setRationale] = useState('')
  const save = useMutation({
    mutationFn: () => api.resolveConflict(c.id, outcome, rationale.trim(), statement.trim()),
    onSuccess: () => {
      toast.success('Conflict resolved. The agent will update the PRD.')
      qc.invalidateQueries({ queryKey: ['product', caseId] })
      qc.invalidateQueries({ queryKey: ['case', caseId] })
      qc.invalidateQueries({ queryKey: ['conflicts'] })
      qc.invalidateQueries({ queryKey: ['inbox'] })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  const options = [
    { k: 'keep_existing', label: 'Keep agreed', body: 'The new input is not adopted.', icon: Lock },
    { k: 'accept_new', label: 'Accept new input', body: 'It replaces the agreed decision.', icon: Check },
    { k: 'combine', label: 'Combine', body: 'Write a decision that serves both.', icon: GitMerge },
  ] as const
  const ready = outcome && rationale.trim().length >= 5 && (outcome !== 'combine' || statement.trim().length >= 5)
  return (
    <div className="space-y-3 border-t border-line px-5 py-4">
      <div className="text-[12.5px] font-medium text-fg">Your decision</div>
      <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Resolution">
        {options.map((o) => (
          <button
            key={o.k}
            type="button"
            role="radio"
            aria-checked={outcome === o.k}
            onClick={() => {
              setOutcome(o.k)
              if (o.k === 'combine' && !statement && c.suggestion) setStatement(c.suggestion)
            }}
            className={cn(
              'rounded-xl border px-3 py-2.5 text-left transition-colors',
              outcome === o.k ? 'border-brand/50 bg-brand/[0.08]' : 'border-line hover:bg-white/[0.03]',
            )}
          >
            <div className="flex items-center gap-1.5 text-[13px] font-medium text-fg"><o.icon className="h-3.5 w-3.5" /> {o.label}</div>
            <div className="mt-0.5 text-[12px] text-fg-subtle">{o.body}</div>
          </button>
        ))}
      </div>
      {outcome === 'combine' && (
        <Textarea rows={3} value={statement} onChange={(e) => setStatement(e.target.value)} className="text-[13px]" aria-label="Combined decision" placeholder="The decision that now applies…" />
      )}
      <Textarea rows={2} value={rationale} onChange={(e) => setRationale(e.target.value)} className="text-[13px]" aria-label="Reason" placeholder="Why? Both stakeholders and the audit trail will see this." />
      <div className="flex items-center justify-between gap-3">
        <span className="text-[11.5px] text-fg-subtle">Nothing is deleted: the losing side stays in the decision history.</span>
        <Button size="sm" onClick={() => save.mutate()} loading={save.isPending} disabled={!ready}>Resolve conflict</Button>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ tickets */
function TicketList({ tickets }: { tickets: Ticket[] }) {
  if (!tickets.length)
    return <EmptyState icon={<TicketIcon className="h-5 w-5" />} title="No tickets yet" body="After the PRD is approved, the agent splits the work into engineering tickets with acceptance criteria and dependencies." />
  return (
    <div className="space-y-2.5">
      {tickets.map((t) => <TicketCard key={t.id} t={t} />)}
    </div>
  )
}

function TicketCard({ t }: { t: Ticket }) {
  return (
    <div className="rounded-2xl border border-line bg-surface px-5 py-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[12.5px] text-brand-ink">{t.key}</span>
        <span className="text-[14px] font-medium text-fg">{t.title}</span>
        <span className="ml-auto flex items-center gap-2">
          {t.prd_version && <span className="font-mono text-[11px] text-fg-subtle">PRD v{t.prd_version}</span>}
          <Badge tone={TICKET_TONE[t.status] ?? 'neutral'} dot>{t.status.replace('_', ' ')}</Badge>
        </span>
      </div>
      <p className="mt-1.5 text-[13px] leading-relaxed text-fg-muted">{t.description}</p>
      <ul className="mt-2.5 space-y-1">
        {t.acceptance_criteria.map((a) => (
          <li key={a} className="flex items-start gap-2 text-[12.5px] text-fg-muted"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" /> {a}</li>
        ))}
      </ul>
      {t.depends_on.length > 0 && <div className="mt-2.5 text-[12px] text-fg-subtle">Depends on {t.depends_on.join(', ')}</div>}
    </div>
  )
}

/* ------------------------------------------------------------------ approval decision */
export function ApprovalDecision({ a, onDone }: { a: Approval; onDone?: () => void }) {
  const qc = useQueryClient()
  const [mode, setMode] = useState<'idle' | 'reject'>('idle')
  const [reason, setReason] = useState('')
  const decide = useMutation({
    mutationFn: (d: 'approve' | 'reject') => api.decideApproval(a.id, d, reason.trim()),
    onSuccess: (_, d) => {
      toast.success(d === 'approve' ? 'Approved. The agent will create the tickets.' : 'Sent back with your notes.')
      qc.invalidateQueries({ queryKey: ['approvals'] })
      qc.invalidateQueries({ queryKey: ['inbox'] })
      qc.invalidateQueries({ queryKey: ['product', a.case_id] })
      qc.invalidateQueries({ queryKey: ['case', a.case_id] })
      onDone?.()
    },
    onError: (e) => toast.error((e as Error).message),
  })
  if (mode === 'reject') {
    return (
      <div className="space-y-2">
        <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What needs to change?" className="text-[13px]" aria-label="What needs to change" autoFocus />
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setMode('idle')}>Cancel</Button>
          <Button size="sm" variant="danger" onClick={() => decide.mutate('reject')} loading={decide.isPending} disabled={reason.trim().length < 5}>Send back</Button>
        </div>
      </div>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" onClick={() => decide.mutate('approve')} loading={decide.isPending} icon={<BadgeCheck className="h-3.5 w-3.5" />}>Approve</Button>
      <Button size="sm" variant="outline" onClick={() => setMode('reject')} icon={<X className="h-3.5 w-3.5" />}>Request changes</Button>
    </div>
  )
}

/* ------------------------------------------------------------------ chat cards */
type Side_ = { id: number; statement: string; by: string }

export function ConflictChatCard({ m, onOpen }: { m: Message; onOpen: () => void }) {
  const ex = m.meta.existing as Side_ | undefined
  const inc = m.meta.incoming as Side_ | undefined
  return (
    <AgentRow time={m.created_at}>
      <div className="overflow-hidden rounded-2xl rounded-tl-md border border-warn/30 bg-surface shadow-[var(--shadow-card)]">
        <div className="flex items-center gap-2 border-b border-warn/20 bg-warn/[0.05] px-4 py-2 text-[11.5px] font-semibold uppercase tracking-[0.08em] text-warn">
          <Swords className="h-3.5 w-3.5" /> Conflict raised · <span className="font-mono normal-case tracking-normal">{String(m.meta.topic)}</span>
        </div>
        <div className="space-y-3 px-4 py-3">
          <div className="prose-chat"><ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown></div>
          {ex && inc && (
            <div className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-xl border border-ok/20 bg-ok/[0.04] px-3 py-2">
                <div className="flex items-center gap-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-ok"><Lock className="h-3 w-3" /> In force</div>
                <div className="mt-1 text-[12.5px] leading-snug text-fg">{ex.statement}</div>
                <div className="mt-1 text-[11px] text-fg-subtle">{ex.by}</div>
              </div>
              <div className="rounded-xl border border-warn/20 bg-warn/[0.04] px-3 py-2">
                <div className="flex items-center gap-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-warn"><UserRound className="h-3 w-3" /> Asked</div>
                <div className="mt-1 text-[12.5px] leading-snug text-fg">{inc.statement}</div>
                <div className="mt-1 text-[11px] text-fg-subtle">{inc.by}</div>
              </div>
            </div>
          )}
          {m.meta.suggestion ? (
            <p className="flex items-start gap-2 text-[12.5px] leading-snug text-fg-muted"><Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-ink" /> {String(m.meta.suggestion)}</p>
          ) : null}
          <button type="button" onClick={onOpen} className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 text-[12px] font-medium text-fg-muted hover:bg-white/[0.04] hover:text-fg">
            <Scale className="h-3.5 w-3.5" /> Open the conflict
          </button>
        </div>
      </div>
    </AgentRow>
  )
}

export function ApprovalRequestCard({ m, onOpen }: { m: Message; onOpen: () => void }) {
  const isPrd = m.meta.approval_kind === 'prd'
  return (
    <AgentRow time={m.created_at}>
      <div className="overflow-hidden rounded-2xl rounded-tl-md border border-warn/25 bg-[linear-gradient(180deg,rgb(251_191_36/0.06),rgb(251_191_36/0.01))]">
        <div className="flex items-start gap-3 px-4 py-3">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-warn/30 bg-warn/10 text-warn"><ShieldCheck className="h-4.5 w-4.5" /></div>
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-warn">
              {isPrd ? `PRD v${m.meta.prd_version} sent for approval` : 'Approval needed'} · {ROLE_LABEL[String(m.meta.role ?? 'approver')] ?? m.meta.role}
            </div>
            <div className="prose-chat mt-1"><ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown></div>
            {isPrd && (
              <button type="button" onClick={onOpen} className="mt-2.5 inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 text-[12px] font-medium text-fg-muted hover:bg-white/[0.04] hover:text-fg">
                <FileText className="h-3.5 w-3.5" /> Read the PRD
              </button>
            )}
          </div>
        </div>
      </div>
    </AgentRow>
  )
}

/** Thin inline event for system messages on the product path (resolution, approval, ticket). */
export function ProductEvent({ m }: { m: Message }) {
  const k = m.meta.kind
  const icon =
    k === 'conflict_resolved' ? <GitMerge className="h-3.5 w-3.5 text-ok" /> :
    k === 'approval_decided' ? (m.meta.decision === 'approved' ? <BadgeCheck className="h-3.5 w-3.5 text-ok" /> : <X className="h-3.5 w-3.5 text-danger" />) :
    <TicketIcon className="h-3.5 w-3.5 text-brand-ink" />
  const detail = k === 'conflict_resolved' ? ((m.meta.outcome as string) === 'combine' ? String(m.meta.statement) : m.meta.rationale) : k === 'approval_decided' ? m.meta.reason : (m.meta.acceptance_criteria as string[] | undefined)?.length ? `${(m.meta.acceptance_criteria as string[]).length} acceptance criteria${(m.meta.depends_on as string[] | undefined)?.length ? ` · depends on ${(m.meta.depends_on as string[]).join(', ')}` : ''}` : ''
  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-start gap-3 pl-[42px]">
      <div className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border border-line bg-surface-2">{icon}</div>
      <div className="min-w-0 flex-1 text-[12.5px] leading-relaxed">
        <span className="text-fg-muted"><MarkdownInline text={m.content} /></span>
        <span className="ml-2 text-fg-subtle">{formatTime(m.created_at)}</span>
        {detail ? <div className="text-fg-subtle">{String(detail)}</div> : null}
      </div>
    </motion.div>
  )
}

function MarkdownInline({ text }: { text: string }) {
  const parts = useMemo(() => text.split(/(\*\*[^*]+\*\*)/g), [text])
  return <>{parts.map((p, i) => (p.startsWith('**') ? <strong key={i} className="font-semibold text-fg">{p.slice(2, -2)}</strong> : p))}</>
}

export function hasProduct(p: Product | undefined): boolean {
  return !!p && p.prds.length + p.decisions.length + p.conflicts.length + p.tickets.length > 0
}

export function productCounts(p: Product | undefined): string | null {
  if (!hasProduct(p)) return null
  const latest = p!.prds.at(-1)
  const open = p!.conflicts.filter((c) => c.status === 'open').length
  return [latest && `PRD v${latest.version}`, open && `${open} conflict${open > 1 ? 's' : ''}`, p!.tickets.length && `${p!.tickets.length} tickets`].filter(Boolean).join(' · ')
}

export type { PrdBody }
