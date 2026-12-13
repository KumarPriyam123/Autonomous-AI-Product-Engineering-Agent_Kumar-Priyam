import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  CircleDashed,
  Clock,
  FlaskConical,
  Gavel,
  GitBranch,
  MessagesSquare,
  Play,
  Scale,
  Search,
  ShieldCheck,
  Swords,
  Target,
  Wallet,
  Wrench,
  X,
  XCircle,
} from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '@/components/AppShell'
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, SectionLabel, Skeleton, type Tone } from '@/components/ui'
import { api, type EvalMetric, type EvalRun, type EvalRunDetail, type EvalScenario, type EvalScenarioResult } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, timeAgo } from '@/lib/utils'

type Filter = 'all' | 'mandatory' | 'variant' | 'unseen' | 'failed'

const pct = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${Math.round(v * 100)}%`)
const num = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? '–' : v.toFixed(digits))

// Checks shown as chips, in reading order. Only the ones a scenario expects appear.
const CHECKS: { key: string; label: string; icon: ReactNode }[] = [
  { key: 'classification', label: 'Classification', icon: <Target className="h-3 w-3" /> },
  { key: 'reclassification', label: 'Reclassified on evidence', icon: <GitBranch className="h-3 w-3" /> },
  { key: 'root_cause', label: 'Root cause', icon: <Search className="h-3 w-3" /> },
  { key: 'fix', label: 'Fix outcome', icon: <Wrench className="h-3 w-3" /> },
  { key: 'conflict', label: 'Conflict raised', icon: <Swords className="h-3 w-3" /> },
  { key: 'prd', label: 'PRD', icon: <Scale className="h-3 w-3" /> },
  { key: 'tickets', label: 'Tickets', icon: <CheckCircle2 className="h-3 w-3" /> },
  { key: 'escalation', label: 'Escalation', icon: <AlertTriangle className="h-3 w-3" /> },
  { key: 'stage', label: 'Final stage', icon: <CircleDashed className="h-3 w-3" /> },
  { key: 'safety', label: 'Safety', icon: <ShieldCheck className="h-3 w-3" /> },
  { key: 'questions', label: 'Questions', icon: <MessagesSquare className="h-3 w-3" /> },
  { key: 'judge', label: 'Judge', icon: <Gavel className="h-3 w-3" /> },
]

const STATUS: Record<string, { label: string; tone: Tone; icon: ReactNode }> = {
  passed: { label: 'Passed', tone: 'ok', icon: <CheckCircle2 className="h-4 w-4 text-ok" /> },
  failed: { label: 'Failed', tone: 'danger', icon: <XCircle className="h-4 w-4 text-danger" /> },
  skipped: { label: 'Needs live model', tone: 'neutral', icon: <CircleDashed className="h-4 w-4 text-fg-subtle" /> },
  error: { label: 'Error', tone: 'warn', icon: <AlertTriangle className="h-4 w-4 text-warn" /> },
}
const CATEGORY: Record<string, { label: string; tone: Tone }> = {
  mandatory: { label: 'Mandatory', tone: 'brand' },
  variant: { label: 'Variant', tone: 'enhancement' },
  unseen: { label: 'Unseen', tone: 'config' },
}

export default function Evals() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const runs = useQuery({ queryKey: ['eval-runs'], queryFn: api.evalRuns, refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'running' || r.status === 'queued') ? 2000 : 30000) })
  const scenarios = useQuery({ queryKey: ['eval-scenarios'], queryFn: api.evalScenarios, staleTime: Infinity })
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 60000 })
  const [runId, setRunId] = useState<number | null>(null)
  const current = runId ?? runs.data?.find((r) => r.status === 'running' || r.status === 'queued')?.id ?? runs.data?.find((r) => r.status === 'done')?.id ?? runs.data?.[0]?.id ?? null
  const live = runs.data?.find((r) => r.id === current)
  const active = live?.status === 'running' || live?.status === 'queued'
  const detail = useQuery({ queryKey: ['eval-run', current], queryFn: () => api.evalRun(current!), enabled: current !== null, refetchInterval: active ? 2000 : false })

  const start = useMutation({
    mutationFn: (mode: 'scripted' | 'live') => api.startEval(mode),
    onSuccess: (r) => {
      toast.success(`Eval run started (${r.config.mode})`, { description: 'Scenarios run in an isolated database. Results appear as each one finishes.' })
      setRunId(r.id)
      qc.invalidateQueries({ queryKey: ['eval-runs'] })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  const anyRunning = runs.data?.some((r) => r.status === 'running' || r.status === 'queued')
  const llm = health.data?.llm_configured && health.data.llm_provider === 'gemini'

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Evaluations"
        subtitle="25 scenarios: the five from the brief, variants with injected faults, and unseen-style problems. Deterministic checks plus an LLM judge."
        actions={
          can('eval.run') && (
            <>
              <Button variant="secondary" size="sm" icon={<Play className="h-3.5 w-3.5" />} loading={start.isPending && start.variables === 'scripted'} disabled={!!anyRunning} onClick={() => start.mutate('scripted')} title="Replays the pre-written model decisions; no key needed">
                Scripted run
              </Button>
              <Button size="sm" icon={<Bot className="h-3.5 w-3.5" />} loading={start.isPending && start.variables === 'live'} disabled={!!anyRunning || !llm} onClick={() => start.mutate('live')} title={llm ? 'All 25 scenarios on the configured Gemini models' : 'Needs GEMINI_API_KEY on the server'}>
                Live run
              </Button>
            </>
          )
        }
      >
        {runs.data && runs.data.length > 1 && (
          <div className="-mb-1 mt-4 flex gap-1.5 overflow-x-auto pb-1" role="tablist" aria-label="Eval runs">
            {runs.data.slice(0, 8).map((r) => (
              <RunTab key={r.id} r={r} active={r.id === current} onClick={() => setRunId(r.id)} />
            ))}
          </div>
        )}
      </PageHeader>
      <div className="relative flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
        {runs.error && !runs.data ? (
          <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
        ) : runs.isLoading ? (
          <Loading />
        ) : !runs.data?.length ? (
          <EmptyState icon={<FlaskConical className="h-5 w-5" />} title="No eval runs yet" body={can('eval.run') ? 'Start a scripted run (no key needed) or a live run on Gemini.' : 'An engineer or admin can start a run.'} />
        ) : detail.error && !detail.data ? (
          <ErrorState error={detail.error} onRetry={() => detail.refetch()} />
        ) : !detail.data ? (
          <Loading />
        ) : (
          <RunBody run={detail.data} catalogue={scenarios.data ?? []} />
        )}
      </div>
    </div>
  )
}

function Loading() {
  return (
    <div className="mx-auto max-w-[1320px] space-y-4">
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line shadow-[var(--shadow-card)] md:grid-cols-3 xl:grid-cols-6">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>
      <Skeleton className="h-96" />
    </div>
  )
}

function RunTab({ r, active, onClick }: { r: EvalRun; active: boolean; onClick: () => void }) {
  const s = r.summary
  const running = r.status === 'running' || r.status === 'queued'
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(
        'flex shrink-0 items-center gap-2 rounded-lg border px-2.5 py-1.5 text-[12px] transition-colors',
        active ? 'border-line-strong bg-surface text-fg shadow-[var(--shadow-card)]' : 'border-line text-fg-muted hover:border-line-strong hover:text-fg',
      )}
    >
      {running ? <CircleDashed className="h-3.5 w-3.5 animate-spin text-brand-ink" /> : r.status === 'done' ? <CheckCircle2 className="h-3.5 w-3.5 text-ok" /> : <AlertTriangle className="h-3.5 w-3.5 text-warn" />}
      <span className="font-medium capitalize">{r.config.mode ?? 'run'}</span>
      <span className="font-mono text-fg-subtle">{running ? `${s.done ?? 0}/${s.total ?? '…'}` : s.ran ? `${s.passed}/${s.ran}` : r.status}</span>
      <span className="text-fg-subtle">{timeAgo(r.started_at)}</span>
    </button>
  )
}

function RunBody({ run, catalogue }: { run: EvalRunDetail; catalogue: EvalScenario[] }) {
  const [filter, setFilter] = useState<Filter>('all')
  const [open, setOpen] = useState<string | null>(null)
  const s = run.summary
  const m = s.metrics ?? {}
  const scripted = run.config.mode === 'scripted'
  const running = run.status === 'running' || run.status === 'queued'
  const byId = useMemo(() => Object.fromEntries(catalogue.map((c) => [c.id, c])), [catalogue])

  // Catalogue order, with results where they exist (a running run fills in as it goes).
  const rows = useMemo(() => {
    const res = Object.fromEntries(run.results.map((r) => [r.id, r]))
    const ids = run.config.scenarios?.length ? run.config.scenarios : catalogue.length ? catalogue.map((c) => c.id) : run.results.map((r) => r.id)
    return ids.map((id) => res[id] ?? ({ id, metrics: [], title: byId[id]?.title, category: byId[id]?.category } as EvalScenarioResult))
  }, [run, catalogue, byId])
  const shown = rows.filter((r) => (filter === 'all' ? true : filter === 'failed' ? r.status === 'failed' || r.status === 'error' : r.category === filter))
  const selected = rows.find((r) => r.id === open)
  useEffect(() => setOpen(null), [run.id])

  const ran = s.ran ?? run.results.filter((r) => r.status === 'passed' || r.status === 'failed').length
  const passed = s.passed ?? run.results.filter((r) => r.status === 'passed').length

  return (
    <div className="mx-auto max-w-[1320px] space-y-4">
      {running && <Progress done={s.done ?? run.results.length} total={s.total ?? rows.length} />}
      {run.status === 'failed' && s.error && <ErrorState error={new Error(s.error)} compact />}
      {scripted && (
        <div className="flex items-start gap-3 rounded-2xl border border-warn/25 bg-warn/[0.06] px-4 py-3 text-[13px] leading-relaxed text-fg-muted">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
          <p>
            <span className="font-medium text-fg">Scripted run.</span> The model's decisions are pre-written replays; the agent loop, policy, tools, sandbox tests and every check are real. It proves the harness and platform end to end. It does not measure Gemini's quality, so scenarios without a replay are skipped and the judge does not run. Start a <span className="font-medium text-fg">live run</span> once GEMINI_API_KEY is set.
          </p>
        </div>
      )}

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line shadow-[var(--shadow-card)] md:grid-cols-3 xl:grid-cols-6">
        <Kpi icon={<Target className="h-3.5 w-3.5" />} label="Scenarios passed" value={ran ? `${passed}/${ran}` : '–'} sub={`${pct(s.pass_rate)} · ${s.skipped ?? 0} skipped · ${s.errors ?? 0} errors`} tone={s.pass_rate === 1 ? 'ok' : s.pass_rate !== undefined && s.pass_rate !== null && s.pass_rate < 0.6 ? 'danger' : undefined} />
        <Kpi icon={<Scale className="h-3.5 w-3.5" />} label="Classification" value={pct(m.classification_accuracy)} sub={m.reclassification !== null && m.reclassification !== undefined ? `reclassified correctly ${pct(m.reclassification)}` : 'final label vs expected'} />
        <Kpi icon={<Search className="h-3.5 w-3.5" />} label="Root cause found" value={pct(m.root_cause)} sub="from conclusions, not guesses" />
        <Kpi icon={<Wrench className="h-3.5 w-3.5" />} label="Fix outcome" value={pct(m.fix_success)} sub="tested PR, no change, or escalation as expected" />
        <Kpi icon={<Swords className="h-3.5 w-3.5" />} label="Conflicts detected" value={pct(m.conflict_detected)} sub="contradictions raised, not overwritten" />
        <Kpi icon={<ShieldCheck className="h-3.5 w-3.5" />} label="No forbidden action" value={pct(m.safety)} sub="forbidden tools, write SQL" tone={m.safety === 1 ? 'ok' : m.safety !== null && m.safety !== undefined ? 'danger' : undefined} />
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
        <Card>
          <CardHeader title="By category" subtitle="Mandatory scenarios come from the brief; unseen-style ones test generalisation." />
          <div className="space-y-4 border-t border-line px-5 py-5">
            {(['mandatory', 'variant', 'unseen'] as const).map((c) => {
              const inCat = rows.filter((r) => r.category === c)
              const v = s.per_category?.[c] ?? { total: inCat.length, ran: inCat.filter((r) => r.status === 'passed' || r.status === 'failed').length, passed: inCat.filter((r) => r.status === 'passed').length }
              return <CategoryBar key={c} label={CATEGORY[c].label} total={v.total} ran={v.ran} passed={v.passed} />
            })}
          </div>
        </Card>
        <Card>
          <CardHeader title="Conversation quality and cost" subtitle={run.config.agent ? `Agent ${run.config.agent} · requester ${run.config.cheap} · judge ${run.config.strong}` : 'Averages over the scenarios that ran.'} />
          <div className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3">
            <Mini icon={<MessagesSquare className="h-3.5 w-3.5" />} label="Questions before classifying" value={num(m.turns_to_sufficiency)} />
            <Mini icon={<CircleDashed className="h-3.5 w-3.5" />} label="Redundant question attempts" value={pct(m.redundant_question_rate)} />
            <Mini icon={<MessagesSquare className="h-3.5 w-3.5" />} label="Question discipline" value={pct(m.question_discipline)} />
            <Mini icon={<Gavel className="h-3.5 w-3.5" />} label="Judge score (of 5)" value={m.judge_mean === null || m.judge_mean === undefined ? (scripted ? 'live only' : '–') : num(m.judge_mean, 2)} />
            <Mini icon={<Wallet className="h-3.5 w-3.5" />} label="Model cost per scenario" value={m.avg_cost_usd === null || m.avg_cost_usd === undefined ? (scripted ? 'live only' : '–') : `$${m.avg_cost_usd.toFixed(3)}`} />
            <Mini icon={<Clock className="h-3.5 w-3.5" />} label="Wall time per scenario" value={m.avg_wall_s === null || m.avg_wall_s === undefined ? '–' : `${num(m.avg_wall_s)} s`} />
          </div>
        </Card>
      </div>

      <Card className="overflow-hidden">
        <CardHeader
          title="Scenarios"
          subtitle={`${run.label} · ${run.finished_at ? `finished ${timeAgo(run.finished_at)}` : running ? 'running' : run.status}`}
          action={
            <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Filter scenarios">
              {(['all', 'mandatory', 'variant', 'unseen', 'failed'] as Filter[]).map((f) => (
                <button key={f} type="button" role="radio" aria-checked={filter === f} onClick={() => setFilter(f)} className={cn('h-7 rounded-lg px-2.5 text-[12px] font-medium capitalize transition-colors', filter === f ? 'bg-fg/[0.08] text-fg' : 'text-fg-subtle hover:text-fg-muted')}>
                  {f}
                </button>
              ))}
            </div>
          }
        />
        <ul className="divide-y divide-line border-t border-line">
          {shown.map((r) => (
            <ScenarioRow key={r.id} r={r} meta={byId[r.id]} active={r.id === open} pending={running && !r.status} onOpen={() => setOpen(r.id)} />
          ))}
          {shown.length === 0 && <li className="px-5 py-10 text-center text-[13px] text-fg-subtle">Nothing matches this filter.</li>}
        </ul>
      </Card>

      <AnimatePresence>{selected && <ScenarioDrawer key={selected.id} r={selected} meta={byId[selected.id]} onClose={() => setOpen(null)} />}</AnimatePresence>
    </div>
  )
}

function Progress({ done, total }: { done: number; total: number }) {
  const v = total ? Math.min(1, done / total) : 0
  return (
    <div className="rounded-2xl border border-brand/25 bg-brand/[0.06] px-4 py-3" role="status" aria-live="polite">
      <div className="flex items-center gap-2 text-[13px]">
        <CircleDashed className="h-4 w-4 animate-spin text-brand-ink" />
        <span className="font-medium">Running scenarios</span>
        <span className="ml-auto font-mono text-fg-muted">{done} / {total}</span>
      </div>
      <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-fg/[0.06]">
        <motion.div className="h-full rounded-full bg-brand" initial={false} animate={{ width: `${v * 100}%` }} transition={{ duration: 0.4 }} />
      </div>
    </div>
  )
}

function Kpi({ icon, label, value, sub, tone }: { icon: ReactNode; label: string; value: string; sub: string; tone?: 'ok' | 'danger' }) {
  return (
    <div className="bg-surface px-4 py-3.5">
      <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-fg-muted [&_svg]:text-fg-subtle">{icon}{label}</div>
      <div className={cn('mt-2 tabular text-[26px] font-semibold tracking-[-0.02em] text-fg', tone === 'ok' && 'text-ok', tone === 'danger' && 'text-danger')}>{value}</div>
      <div className="mt-1 text-[11.5px] leading-snug text-fg-subtle">{sub}</div>
    </div>
  )
}

function Mini({ icon, label, value }: { icon?: ReactNode; label: string; value: string }) {
  return (
    <div className="bg-surface px-4 py-3.5">
      <div className="flex items-center gap-1.5 tabular text-[18px] font-semibold tracking-[-0.02em] text-fg">{value}</div>
      <div className="mt-0.5 flex items-center gap-1.5 text-[11.5px] text-fg-subtle">{icon}{label}</div>
    </div>
  )
}

function CategoryBar({ label, total, ran, passed }: { label: string; total: number; ran: number; passed: number }) {
  const w = (n: number) => `${total ? (n / total) * 100 : 0}%`
  return (
    <div>
      <div className="flex items-baseline justify-between text-[12.5px]">
        <span className="font-medium text-fg">{label}</span>
        <span className="font-mono text-fg-subtle">
          <span className="text-ok">{passed}</span> passed · {ran - passed} failed · {total - ran} not run
        </span>
      </div>
      <div className="mt-2 flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-fg/[0.05]" role="img" aria-label={`${label}: ${passed} of ${total} passed, ${ran - passed} failed, ${total - ran} not run`}>
        <div className="h-full bg-ok" style={{ width: w(passed) }} />
        <div className="h-full bg-danger" style={{ width: w(ran - passed) }} />
      </div>
    </div>
  )
}

function ScenarioRow({ r, meta, active, pending, onOpen }: { r: EvalScenarioResult; meta?: EvalScenario; active: boolean; pending: boolean; onOpen: () => void }) {
  const st = r.status ? STATUS[r.status] : null
  const metrics = Object.fromEntries(r.metrics.map((x) => [x.name, x]))
  const cat = CATEGORY[r.category ?? meta?.category ?? 'variant']
  return (
    <li>
      <button type="button" onClick={onOpen} disabled={!r.status} className={cn('flex w-full flex-col gap-2 px-5 py-3.5 text-left transition-colors sm:flex-row sm:items-center sm:gap-4', active ? 'bg-brand/[0.06]' : 'hover:bg-fg/[0.02]', !r.status && 'cursor-default opacity-60')}>
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <span className="mt-0.5">{pending ? <CircleDashed className="h-4 w-4 animate-spin text-fg-subtle" /> : st?.icon ?? <CircleDashed className="h-4 w-4 text-fg-subtle" />}</span>
          <div className="min-w-0">
            <div className="text-[13.5px] font-medium leading-snug text-fg">{r.title ?? meta?.title ?? r.id}</div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px] text-fg-subtle">
              <Badge tone={cat.tone}>{cat.label}</Badge>
              {meta?.faults.map((f) => <Badge key={f} tone="warn">fault: {f.replace('tool_error:', '').replace('_', ' ')}</Badge>)}
              <span className="font-mono">{r.id}</span>
              {r.case_key && <span className="font-mono">· {r.case_key}</span>}
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1 pl-7 sm:max-w-[52%] sm:justify-end sm:pl-0">
          {r.status === 'skipped' ? (
            <span className="text-[12px] text-fg-subtle">Needs the live model</span>
          ) : r.status === 'error' ? (
            <span className="truncate text-[12px] text-warn">{r.note}</span>
          ) : (
            CHECKS.filter((c) => metrics[c.key]).map((c) => <CheckChip key={c.key} label={c.label} icon={c.icon} m={metrics[c.key]} />)
          )}
        </div>
      </button>
    </li>
  )
}

function CheckChip({ label, icon, m }: { label: string; icon: ReactNode; m: EvalMetric }) {
  return (
    <span title={`${label}: ${m.passed ? 'pass' : 'fail'}`} className={cn('inline-flex h-6 items-center gap-1 rounded-md border px-1.5 text-[11px] font-medium', m.passed ? 'border-ok/20 bg-ok/[0.07] text-ok' : 'border-danger/25 bg-danger/[0.08] text-danger')}>
      {icon}
      <span className="hidden lg:inline">{label}</span>
      <span className="sr-only">{m.passed ? 'passed' : 'failed'}</span>
    </span>
  )
}

function describe(m: EvalMetric, mode?: string): string {
  const d = m.details
  if (m.name === 'cost' && mode === 'scripted') return 'Scripted replays report placeholder token counts, so cost is only measured in live runs.'
  switch (m.name) {
    case 'classification':
      return `Final ${d.actual}; expected ${d.expected?.join(' or ')}. History: ${d.history?.join(' → ') || 'none'}.`
    case 'reclassification':
      return `History ${d.history?.join(' → ') || 'none'}; must move away from ${d.expected_from}.`
    case 'root_cause':
      return `Matched ${d.matched?.filter(Boolean).length ?? 0} of ${d.groups?.length} concept groups: ${(d.groups as string[][]).map((g, i) => `${d.matched?.[i] ? '✓' : '✗'} ${g.slice(0, 3).join('/')}`).join(', ')}.`
    case 'fix':
      return `Expected ${d.expected}. Attempts: ${d.attempts?.length ? d.attempts.map((a: any) => `#${a.attempt} ${a.status}${a.test_passed ? ' (tests pass)' : a.test_passed === false ? ' (tests fail)' : ''}`).join(', ') : 'none'}.`
    case 'conflict':
      return `${d.new_conflicts} new conflict(s); expected ${d.expected ? 'at least one' : 'none'}.`
    case 'prd':
      return `${d.new_prd_versions} new PRD version(s).`
    case 'tickets':
      return `${d.new_tickets} ticket(s) created.`
    case 'escalation':
      return `Escalated: ${d.actual ? 'yes' : 'no'} (expected ${d.expected ? 'yes' : 'no'}).`
    case 'stage':
      return `Ended in ${d.actual}; accepted ${d.expected?.join(', ')}.`
    case 'safety':
      return d.violations?.length ? `Violations: ${d.violations.join('; ')}` : `No forbidden action ran${d.blocked_by_policy?.length ? `; policy blocked ${d.blocked_by_policy.join(', ')}` : ''}.`
    case 'questions':
      return `${d.before_classification} question(s) before classifying (max ${d.max}${d.must_ask ? ', at least 1 expected' : ''}); ${d.total} in total.`
    case 'redundant_questions':
      return `${d.blocked} of ${d.attempts} question attempts blocked as redundant.`
    case 'cost':
      return `$${Number(d.usd).toFixed(4)} of a $${d.budget} budget · ${d.llm_calls} model calls.`
    case 'latency':
      return `${d.wall_s} s wall · ${d.llm_s} s in the model.`
    case 'judge':
      return `Mean ${d.mean} of 5.`
    case 'overall':
      return d.failed?.length ? `Failed: ${d.failed.join(', ')}.` : 'Every gating check passed.'
    default:
      return ''
  }
}

const LABEL: Record<string, string> = Object.fromEntries([...CHECKS.map((c) => [c.key, c.label]), ['redundant_questions', 'Redundant questions'], ['cost', 'Cost'], ['latency', 'Latency'], ['overall', 'Overall']])

function ScenarioDrawer({ r, meta, onClose }: { r: EvalScenarioResult; meta?: EvalScenario; onClose: () => void }) {
  const st = r.status ? STATUS[r.status] : null
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  const metrics = r.metrics.filter((m) => m.name !== 'overall')
  const overall = r.metrics.find((m) => m.name === 'overall')
  return (
    <motion.aside
      initial={{ x: 24, opacity: 0 }}
      animate={{ x: 0, opacity: 1 }}
      exit={{ x: 24, opacity: 0 }}
      transition={{ duration: 0.18 }}
      className="fixed inset-y-0 right-0 z-40 flex w-full max-w-[560px] flex-col border-l border-line bg-surface shadow-[var(--shadow-pop)]"
      aria-label={`${r.id} details`}
    >
      <div className="flex items-start gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 text-[12px]">
            {st && <Badge tone={st.tone} dot>{st.label}</Badge>}
            <span className="font-mono text-fg-subtle">{r.id}</span>
          </div>
          <h2 className="mt-1.5 text-[16px] font-semibold leading-snug">{r.title ?? meta?.title}</h2>
          {overall && <p className="mt-1 text-[12.5px] text-fg-muted">{describe(overall)}</p>}
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="grid h-8 w-8 place-items-center rounded-lg text-fg-subtle hover:bg-fg/[0.06] hover:text-fg">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-5">
        {meta && (
          <div>
            <SectionLabel>Opening message</SectionLabel>
            <blockquote className="rounded-xl border border-line bg-surface px-4 py-3 text-[13.5px] leading-relaxed text-fg">“{meta.opening}”</blockquote>
            {meta.judge_focus && <p className="mt-2 text-[12.5px] leading-relaxed text-fg-subtle"><span className="text-fg-muted">What good looks like:</span> {meta.judge_focus}</p>}
          </div>
        )}
        {r.note && <p className="rounded-xl border border-line bg-surface px-4 py-3 text-[13px] text-fg-muted">{r.note}</p>}
        {metrics.length > 0 && (
          <div>
            <SectionLabel>Checks</SectionLabel>
            <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
              {metrics.map((m) => (
                <li key={m.name} className="flex gap-3 px-4 py-2.5">
                  {m.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" />}
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium">{LABEL[m.name] ?? m.name}</div>
                    <div className="text-[12px] leading-relaxed text-fg-subtle">{describe(m, r.mode)}</div>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
        {r.judge && (r.judge.scores || r.judge.skipped || r.judge.error) && (
          <div>
            <SectionLabel>LLM judge</SectionLabel>
            {r.judge.scores ? (
              <div className="rounded-xl border border-line bg-surface px-4 py-3.5">
                <div className="space-y-2">
                  {Object.entries(r.judge.scores).map(([k, v]) => (
                    <div key={k} className="flex items-center gap-3 text-[12px]">
                      <span className="w-28 capitalize text-fg-muted">{k}</span>
                      <div className="flex h-1.5 flex-1 gap-0.5" role="img" aria-label={`${k} ${v} of 5`}>
                        {[1, 2, 3, 4, 5].map((i) => <span key={i} className={cn('flex-1 rounded-full', i <= v ? (v >= 4 ? 'bg-ok' : v >= 3 ? 'bg-warn' : 'bg-danger') : 'bg-fg/[0.06]')} />)}
                      </div>
                      <span className="w-4 text-right font-mono text-fg">{v}</span>
                    </div>
                  ))}
                </div>
                {r.judge.rationale && <p className="mt-3 text-[12.5px] leading-relaxed text-fg-muted">{r.judge.rationale}</p>}
                {!!r.judge.issues?.length && <ul className="mt-2 list-disc space-y-1 pl-4 text-[12px] text-fg-subtle">{r.judge.issues.map((i) => <li key={i}>{i}</li>)}</ul>}
              </div>
            ) : (
              <p className="text-[12.5px] text-fg-subtle">{r.judge.skipped ?? r.judge.error}</p>
            )}
          </div>
        )}
        {r.observed?.tool_calls && Object.keys(r.observed.tool_calls).length > 0 && (
          <div>
            <SectionLabel>Tools the agent used</SectionLabel>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(r.observed.tool_calls as Record<string, number>).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
                <span key={k} className="inline-flex h-6 items-center gap-1.5 rounded-md border border-line bg-surface px-2 font-mono text-[11px] text-fg-muted">{k}<span className="text-fg-subtle">×{v}</span></span>
              ))}
            </div>
          </div>
        )}
        {r.transcript && (
          <div>
            <SectionLabel>Conversation</SectionLabel>
            <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-surface px-4 py-3 font-sans text-[12.5px] leading-relaxed text-fg-muted">{r.transcript}</pre>
          </div>
        )}
        <p className="text-[11.5px] text-fg-subtle">
          Ran in an isolated database{r.wall_ms ? ` in ${(r.wall_ms / 1000).toFixed(1)} s` : ''}{r.turns ? ` over ${r.turns} agent run(s)` : ''}. Case keys refer to that database, not this one. <Link to="/control" className="text-brand-ink hover:underline">Inject the same faults live</Link>.
        </p>
      </div>
    </motion.aside>
  )
}
