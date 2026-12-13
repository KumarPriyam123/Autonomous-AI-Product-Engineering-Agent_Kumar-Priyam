import { useQuery } from '@tanstack/react-query'
import { AlarmClock, Brain, Gauge, Lightbulb, RotateCcw, ThumbsDown, ThumbsUp, Timer, UserRoundCog, Wallet } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { PageHeader } from '@/components/AppShell'
import { Badge, Card, CardHeader, EmptyState, ErrorState, Skeleton, stageTone, typeTone } from '@/components/ui'
import { api, type Insights as Data, type Rate } from '@/lib/api'
import { cn, STAGE_LABEL, TYPE_LABEL, usd } from '@/lib/utils'

// Two-series palette, validated for the dark chart surface (CVD ΔE 18, contrast ≥ 3:1).
const OPENED = '#2f5fd0'
const CLOSED = '#9db4e8'

const pct = (r: Rate) => (r.value === null ? '–' : `${Math.round(r.value * 100)}%`)
const ms = (v: number | null) => (v === null ? '–' : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${v} ms`)
const hours = (h: number | null) => (h === null ? '–' : h < 1 ? `${Math.round(h * 60)} min` : h < 48 ? `${h.toFixed(1)} h` : `${(h / 24).toFixed(1)} d`)

export default function Insights() {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['insights'], queryFn: api.insights, refetchInterval: 30000 })
  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Insights" subtitle="How the agent is doing: outcomes, human corrections, cost and latency. Computed live from cases, the step trace and feedback." />
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
        {error && !data ? (
          <ErrorState error={error} onRetry={() => refetch()} />
        ) : isLoading || !data ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line shadow-[var(--shadow-card)] md:grid-cols-3 xl:grid-cols-6">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>
            <Skeleton className="h-72" />
          </div>
        ) : data.totals.cases === 0 ? (
          <EmptyState icon={<Gauge className="h-5 w-5" />} title="No cases yet" body="Metrics appear once requests come in." />
        ) : (
          <Body d={data} />
        )}
      </div>
    </div>
  )
}

function Body({ d }: { d: Data }) {
  return (
    <div className="mx-auto max-w-[1320px] space-y-4">
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line shadow-[var(--shadow-card)] md:grid-cols-3 xl:grid-cols-6">
        <Kpi icon={<Gauge className="h-3.5 w-3.5" />} label="Resolution rate" value={pct(d.rates.resolution)} sub={`${d.rates.resolution.num} of ${d.rates.resolution.den} cases closed`} />
        <Kpi icon={<Timer className="h-3.5 w-3.5" />} label="Time to resolve" value={hours(d.time.median_hours_to_resolve)} sub={`median · p90 ${hours(d.time.p90_hours_to_resolve)}`} />
        <Kpi icon={<UserRoundCog className="h-3.5 w-3.5" />} label="Override rate" value={pct(d.rates.override)} sub={`${d.rates.override.num} of ${d.rates.override.den} classifications corrected`} />
        <Kpi icon={<RotateCcw className="h-3.5 w-3.5" />} label="Reopen rate" value={pct(d.rates.reopen)} sub={`${d.rates.reopen.num} of ${d.rates.reopen.den} validated cases`} />
        <Kpi icon={<Wallet className="h-3.5 w-3.5" />} label="Cost per case" value={d.cost.avg_per_case_usd === null ? '–' : usd(d.cost.avg_per_case_usd)} sub={`total ${usd(d.totals.cost_usd)} · max ${usd(d.cost.max_per_case_usd ?? 0)}`} />
        <Kpi icon={<Timer className="h-3.5 w-3.5" />} label="Model latency" value={ms(d.latency.llm_p50_ms)} sub={`p50 · p95 ${ms(d.latency.llm_p95_ms)} · ${d.totals.llm_calls} calls`} />
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader title="Opened and closed, last 14 days" subtitle={`${d.totals.open} open now · ${d.totals.validating} waiting for the requester to confirm · ${d.totals.escalated} with a human`} />
          <Bars series={d.series} />
        </Card>
        <div className="grid gap-4">
          <Card>
            <CardHeader icon={<Lightbulb className="h-4 w-4" />} title="Learning loop" subtitle="People's corrections become lessons the agent retrieves on similar requests." />
            <div className="grid grid-cols-3 gap-px border-t border-line bg-line">
              <Mini icon={<ThumbsUp className="h-3.5 w-3.5 text-ok" />} label="Helpful" value={d.learning.thumbs_up} />
              <Mini icon={<ThumbsDown className="h-3.5 w-3.5 text-danger" />} label="Not helpful" value={d.learning.thumbs_down} />
              <Mini icon={<Lightbulb className="h-3.5 w-3.5 text-warn" />} label="Lessons" value={d.learning.lessons} />
              <Mini label="Self-reclassified" value={pct(d.rates.self_reclassification)} />
              <Mini label="Resolved precedents" value={d.learning.resolved_cases} />
              <Mini icon={<Brain className="h-3.5 w-3.5 text-brand-ink" />} label="Remembered facts" value={d.learning.remembered_facts} />
            </div>
          </Card>
          <Card>
            <CardHeader icon={<AlarmClock className="h-4 w-4" />} title="Ownership" subtitle="Reminders the agent sent instead of letting work wait silently." />
            <div className="grid grid-cols-4 gap-px border-t border-line bg-line">
              <Mini label="Sent" value={d.followups.sent} />
              <Mini label="Pending" value={d.followups.pending} />
              <Mini label="Settled" value={d.followups.settled} />
              <Mini label="Handed to a human" value={d.followups.lapsed} />
            </div>
          </Card>
        </div>
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Cases by type" subtitle="As currently classified (after any reclassification or override)." />
          <Distribution counts={d.by_type} label={(k) => TYPE_LABEL[k] ?? k} tone={(k) => typeTone(k)} />
        </Card>
        <Card>
          <CardHeader title="Where cases are" subtitle={`First reply in ${d.time.median_first_response_s === null ? '–' : `${d.time.median_first_response_s} s`} (median).`} />
          <Distribution counts={d.by_stage} label={(k) => STAGE_LABEL[k] ?? k} tone={(k) => stageTone(k)} />
        </Card>
      </div>

      <CaseTable d={d} />
    </div>
  )
}

function Kpi({ icon, label, value, sub }: { icon: ReactNode; label: string; value: string; sub: string }) {
  return (
    <div className="bg-surface px-4 py-3.5">
      <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-fg-muted [&_svg]:text-fg-subtle">{icon}{label}</div>
      <div className="mt-2 tabular text-[26px] font-semibold tracking-[-0.02em] text-fg">{value}</div>
      <div className="mt-1 text-[11.5px] leading-snug text-fg-subtle">{sub}</div>
    </div>
  )
}

function Mini({ icon, label, value }: { icon?: ReactNode; label: string; value: number | string }) {
  return (
    <div className="bg-surface px-4 py-3">
      <div className="flex items-center gap-1.5 tabular text-[18px] font-semibold tracking-[-0.02em] text-fg">{icon}{value}</div>
      <div className="mt-0.5 text-[11.5px] text-fg-subtle">{label}</div>
    </div>
  )
}

function Bars({ series }: { series: Data['series'] }) {
  const [hover, setHover] = useState<number | null>(null)
  const max = Math.max(1, ...series.map((s) => Math.max(s.opened, s.closed)))
  const ticks = max <= 4 ? Array.from({ length: max + 1 }, (_, i) => i) : [0, Math.round(max / 2), max]
  const H = 230
  const fmt = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
  return (
    <div className="px-5 pb-4">
      <div className="mb-3 flex items-center gap-4 text-[12px] text-fg-muted" aria-hidden>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: OPENED }} /> Opened</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: CLOSED }} /> Closed</span>
      </div>
      <div className="relative flex gap-3">
        <div className="relative w-6 shrink-0" style={{ height: H }} aria-hidden>
          {ticks.map((t) => (
            <span key={t} className="absolute right-0 -translate-y-1/2 font-mono text-[10.5px] text-fg-subtle" style={{ top: H - (t / max) * H }}>{t}</span>
          ))}
        </div>
        <div className="relative flex-1">
          {ticks.map((t) => (
            <div key={t} className="absolute inset-x-0 border-t border-fg/[0.05]" style={{ top: H - (t / max) * H }} aria-hidden />
          ))}
          <div className="relative flex items-end" style={{ height: H }} role="img" aria-label="Cases opened and closed per day">
            {series.map((s, i) => (
              <div
                key={s.date}
                className="relative flex h-full flex-1 items-end justify-center gap-[2px] px-1"
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
              >
                {hover === i && <div className="absolute inset-x-0.5 inset-y-0 rounded-md bg-fg/[0.03]" />}
                <div className="relative w-full max-w-[14px] rounded-t-[2px]" style={{ height: `${(s.opened / max) * 100}%`, background: OPENED, minHeight: s.opened ? 2 : 0 }} />
                <div className="relative w-full max-w-[14px] rounded-t-[2px]" style={{ height: `${(s.closed / max) * 100}%`, background: CLOSED, minHeight: s.closed ? 2 : 0 }} />
                {hover === i && (
                  <div className={cn('pointer-events-none absolute bottom-full z-10 mb-2 w-max rounded-lg border border-line-strong bg-surface-3 px-2.5 py-1.5 text-[11.5px] shadow-lg', i > series.length - 4 ? 'right-0' : 'left-1/2 -translate-x-1/2')}>
                    <div className="font-medium text-fg">{fmt(s.date)}</div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-fg-muted"><span className="h-2 w-2 rounded-sm" style={{ background: OPENED }} /> Opened <span className="ml-auto pl-3 font-mono text-fg">{s.opened}</span></div>
                    <div className="flex items-center gap-1.5 text-fg-muted"><span className="h-2 w-2 rounded-sm" style={{ background: CLOSED }} /> Closed <span className="ml-auto pl-3 font-mono text-fg">{s.closed}</span></div>
                  </div>
                )}
              </div>
            ))}
          </div>
          <div className="mt-2 flex" aria-hidden>
            {series.map((s, i) => (
              <span key={s.date} className="flex-1 text-center font-mono text-[10px] text-fg-subtle">{i % 2 === series.length % 2 ? fmt(s.date) : ''}</span>
            ))}
          </div>
        </div>
      </div>
      <table className="sr-only">
        <caption>Cases opened and closed per day</caption>
        <thead><tr><th>Date</th><th>Opened</th><th>Closed</th></tr></thead>
        <tbody>{series.map((s) => <tr key={s.date}><td>{s.date}</td><td>{s.opened}</td><td>{s.closed}</td></tr>)}</tbody>
      </table>
    </div>
  )
}

function Distribution({ counts, label, tone }: { counts: Record<string, number>; label: (k: string) => string; tone: (k: string) => string }) {
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1])
  const max = Math.max(1, ...rows.map((r) => r[1]))
  return (
    <div className="space-y-2.5 px-5 pb-5">
      {rows.map(([k, v]) => (
        <div key={k} className="grid grid-cols-[140px_minmax(0,1fr)_32px] items-center gap-3 text-[12.5px]">
          <Badge tone={tone(k) as never} className="justify-self-start">{label(k)}</Badge>
          <div className="h-2 rounded-full bg-fg/[0.05]">
            <div className="h-2 rounded-full bg-fg-muted/60" style={{ width: `${(v / max) * 100}%` }} />
          </div>
          <span className="text-right font-mono text-fg">{v}</span>
        </div>
      ))}
    </div>
  )
}

function CaseTable({ d }: { d: Data }) {
  const navigate = useNavigate()
  const [sort, setSort] = useState<'recent' | 'cost' | 'latency'>('recent')
  const rows = useMemo(() => {
    const r = [...d.cases]
    if (sort === 'cost') r.sort((a, b) => b.cost_usd - a.cost_usd)
    if (sort === 'latency') r.sort((a, b) => (b.avg_llm_ms ?? 0) - (a.avg_llm_ms ?? 0))
    return r
  }, [d.cases, sort])
  return (
    <Card>
      <CardHeader
        title="Cost and latency per case"
        subtitle="Every model and tool call is a traced step; click a case to open its activity log."
        action={
          <div className="flex gap-1">
            {(['recent', 'cost', 'latency'] as const).map((k) => (
              <button key={k} onClick={() => setSort(k)} aria-pressed={sort === k} className={cn('h-7 rounded-md px-2.5 text-[12px] font-medium capitalize', sort === k ? 'bg-fg/[0.08] text-fg' : 'text-fg-subtle hover:text-fg-muted')}>
                {k}
              </button>
            ))}
          </div>
        }
      />
      <div className="overflow-x-auto border-t border-line">
        <table className="w-full text-[12.5px]">
          <thead>
            <tr className="text-left text-[12px] font-medium text-fg-subtle">
              <th className="px-5 py-2.5 font-semibold">Case</th>
              <th className="px-3 py-2.5 font-semibold">Type</th>
              <th className="px-3 py-2.5 font-semibold">Stage</th>
              <th className="px-3 py-2.5 text-right font-semibold">Model calls</th>
              <th className="px-3 py-2.5 text-right font-semibold">Tool calls</th>
              <th className="px-3 py-2.5 text-right font-semibold">Avg model latency</th>
              <th className="px-3 py-2.5 text-right font-semibold">Cost</th>
              <th className="px-3 py-2.5 text-right font-semibold">Open for</th>
              <th className="px-5 py-2.5 font-semibold">Flags</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.slice(0, 50).map((c) => (
              <tr key={c.id} onClick={() => navigate(`/cases/${c.id}`)} className="cursor-pointer hover:bg-fg/[0.025]">
                <td className="max-w-[320px] px-5 py-2.5">
                  <span className="font-mono text-fg-subtle">{c.key}</span> <span className="text-fg">{c.title}</span>
                </td>
                <td className="px-3 py-2.5"><Badge tone={typeTone(c.type)}>{TYPE_LABEL[c.type] ?? c.type}</Badge></td>
                <td className="px-3 py-2.5"><Badge tone={stageTone(c.stage)} dot>{STAGE_LABEL[c.stage] ?? c.stage}</Badge></td>
                <td className="px-3 py-2.5 text-right font-mono text-fg-muted">{c.llm_calls}</td>
                <td className="px-3 py-2.5 text-right font-mono text-fg-muted">{c.tool_calls}</td>
                <td className="px-3 py-2.5 text-right font-mono text-fg-muted">{ms(c.avg_llm_ms)}</td>
                <td className="px-3 py-2.5 text-right font-mono text-fg">{usd(c.cost_usd)}</td>
                <td className="px-3 py-2.5 text-right font-mono text-fg-muted">{hours(c.hours_open)}</td>
                <td className="px-5 py-2.5">
                  <span className="flex gap-1">
                    {c.overridden && <Badge tone="warn">override</Badge>}
                    {c.reopened > 0 && <Badge tone="warn">reopened</Badge>}
                    {c.denied > 0 && <Badge>{c.denied} denied</Badge>}
                    {c.errors > 0 && <Badge tone="danger">{c.errors} errors</Badge>}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
