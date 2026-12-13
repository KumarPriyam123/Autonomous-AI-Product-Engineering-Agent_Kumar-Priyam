import { useQuery } from '@tanstack/react-query'
import {
  AlertOctagon, ArrowRight, BadgeCheck, CheckCircle2, CircleDollarSign, Clock3, FileText, GitMerge, Hand, Inbox, ListTodo,
  PlayCircle, Plus, Scale, ShieldCheck, Ticket as TicketIcon, Truck, type LucideIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { MiniRail } from '@/components/StageRail'
import { AgentAvatar, Avatar, Badge, Button, Card, CardHeader, EmptyState, ErrorState, Skeleton, StatGrid, StatTile, stageTone, typeTone } from '@/components/ui'
import { api, type Approval, type CaseSummary, type Conflict, type Ticket, type User } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, ROLE_LABEL, STAGE_LABEL, timeAgo, TYPE_LABEL, usd } from '@/lib/utils'

const OPEN = (c: CaseSummary) => !['resolved', 'closed'].includes(c.stage)

const ROLE_FOCUS: Record<string, string> = {
  requester: 'Your requests, and anything the agent needs from you to finish them.',
  pm: 'PRDs in progress, conflicting asks to settle and delivery across tickets.',
  engineer: 'Escalations, fixes waiting for review and tickets that are stuck.',
  approver: 'Sign-offs waiting on you and the product work behind them.',
  compliance: 'Gated actions that need a compliance decision, and config cases touching regulated rules.',
  admin: 'The whole system at a glance: workload, outcomes and spend.',
}

interface Action {
  key: string
  icon: LucideIcon
  tone: 'warn' | 'danger' | 'brand' | 'ok'
  title: string
  meta: string
  to: string
  cta: string
}

export default function Home() {
  const { user, can } = useAuth()
  const navigate = useNavigate()
  const all = can('case.read_all')
  const cases = useQuery({ queryKey: ['cases', all ? 'all' : 'mine'], queryFn: () => api.cases(all ? 'all' : 'mine'), refetchInterval: 10000 })
  const mine = useQuery({ queryKey: ['cases', 'mine'], queryFn: () => api.cases('mine'), refetchInterval: 10000 })
  const approvals = useQuery({ queryKey: ['approvals', 'pending'], queryFn: () => api.approvals('pending'), refetchInterval: 15000 })
  const conflicts = useQuery({ queryKey: ['conflicts', 'open'], queryFn: () => api.conflicts('open'), refetchInterval: 15000 })
  const tickets = useQuery({ queryKey: ['tickets'], queryFn: () => api.tickets(), refetchInterval: 15000 })
  const insights = useQuery({ queryKey: ['insights'], queryFn: api.insights, enabled: can('metrics.read'), refetchInterval: 30000 })

  if (!user) return null
  const loading = cases.isLoading || mine.isLoading
  const err = cases.error ?? mine.error

  return (
    <div className="h-full overflow-y-auto">
      <header className="border-b border-line px-4 pb-5 pt-6 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0">
            <div className="text-[12.5px] text-fg-subtle">
              {today()} · {ROLE_LABEL[user.role]}, {user.team}
            </div>
            <h1 className="mt-1 text-[22px] font-semibold tracking-[-0.02em]">
              {greeting()}, {user.name.split(' ')[0]}
            </h1>
            <p className="mt-1 max-w-xl text-[13.5px] text-fg-muted">{ROLE_FOCUS[user.role]}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" icon={<PlayCircle className="h-3.5 w-3.5" />} onClick={() => navigate('/demo')}>Demo scenarios</Button>
            <Button icon={<Plus className="h-3.5 w-3.5" />} onClick={() => navigate('/cases/new')}>New request</Button>
          </div>
        </div>
      </header>

      <div className="space-y-6 px-4 py-6 sm:px-8">
        {err && !cases.data ? (
          <ErrorState error={err} onRetry={() => { cases.refetch(); mine.refetch() }} />
        ) : loading ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[92px]" />)}</div>
            <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]"><Skeleton className="h-80" /><Skeleton className="h-80" /></div>
          </>
        ) : (
          <Dashboard
            user={user}
            cases={cases.data ?? []}
            mine={mine.data ?? []}
            approvals={approvals.data ?? []}
            conflicts={conflicts.data ?? []}
            tickets={tickets.data ?? []}
            resolution={insights.data ? insights.data.rates.resolution.value : undefined}
            spend={insights.data?.totals.cost_usd}
            canResolve={can('conflict.resolve')}
          />
        )}
      </div>
    </div>
  )
}

function Dashboard({ user, cases, mine, approvals, conflicts, tickets, resolution, spend, canResolve }: {
  user: User; cases: CaseSummary[]; mine: CaseSummary[]; approvals: Approval[]; conflicts: Conflict[]; tickets: Ticket[]
  resolution?: number | null; spend?: number; canResolve: boolean
}) {
  const role = user.role
  const open = cases.filter(OPEN)
  const myOpen = mine.filter(OPEN)
  const escalated = open.filter((c) => c.stage === 'escalated')
  const decideable = approvals.filter((a) => a.can_decide)
  const blocked = tickets.filter((t) => t.status === 'blocked')
  const inReview = tickets.filter((t) => t.status === 'in_review')
  const product = open.filter((c) => ['feature', 'enhancement'].includes(c.type))
  const fixes = open.filter((c) => c.type === 'bug' && ['tracking', 'awaiting_approval'].includes(c.stage))
  const working = open.filter((c) => c.agent_busy)

  // ---------------------------------------------------------------- what needs this person
  const actions: Action[] = []
  if (role === 'requester' || role === 'admin')
    for (const c of mine.filter((c) => c.stage === 'validating'))
      actions.push({ key: `v${c.id}`, icon: BadgeCheck, tone: 'ok', title: c.title, meta: `${c.key} · is it solved for you? Confirm or say what's still wrong`, to: `/cases/${c.id}`, cta: 'Confirm' })
  for (const a of decideable)
    actions.push({ key: `a${a.id}`, icon: ShieldCheck, tone: 'warn', title: a.title, meta: `${a.case_key} · sign-off requested ${timeAgo(a.created_at)}`, to: '/approvals', cta: 'Decide' })
  if (canResolve)
    for (const c of conflicts)
      actions.push({ key: `c${c.id}`, icon: Scale, tone: 'warn', title: c.summary || `Conflict on ${c.topic}`, meta: `${c.case_key} · ${c.topic}`, to: '/approvals', cta: 'Resolve' })
  if (['engineer', 'admin', 'pm'].includes(role))
    for (const c of escalated)
      actions.push({ key: `e${c.id}`, icon: Hand, tone: 'danger', title: c.title, meta: `${c.key} · escalated to a human`, to: `/cases/${c.id}`, cta: 'Take over' })
  if (['engineer', 'pm', 'admin'].includes(role))
    for (const t of blocked)
      actions.push({ key: `t${t.id}`, icon: AlertOctagon, tone: 'danger', title: `${t.key} · ${t.title}`, meta: t.blocked_reason || 'Blocked', to: '/tickets', cta: 'Unblock' })

  // ---------------------------------------------------------------- KPI tiles per role
  const tiles: ReactNode[] =
    role === 'requester'
      ? [
          <StatTile key="1" icon={<Inbox className="h-3.5 w-3.5" />} label="Open requests" value={myOpen.length} sub={`${mine.length} raised in total`} to="/cases" />,
          <StatTile key="2" icon={<Hand className="h-3.5 w-3.5" />} label="Waiting on you" value={actions.length} sub="answers or confirmations" tone={actions.length ? 'warn' : undefined} />,
          <StatTile key="3" icon={<Truck className="h-3.5 w-3.5" />} label="Being delivered" value={myOpen.filter((c) => c.stage === 'tracking').length} sub="fix or feature on its way" />,
          <StatTile key="4" icon={<CheckCircle2 className="h-3.5 w-3.5" />} label="Resolved" value={mine.length - myOpen.length} sub="confirmed by you" tone="ok" />,
        ]
      : role === 'pm'
        ? [
            <StatTile key="1" icon={<Scale className="h-3.5 w-3.5" />} label="Open conflicts" value={conflicts.length} sub="agreed vs. new requirement" tone={conflicts.length ? 'warn' : undefined} to="/approvals" />,
            <StatTile key="2" icon={<FileText className="h-3.5 w-3.5" />} label="Product cases" value={product.length} sub="features and enhancements in flight" to="/cases" />,
            <StatTile key="3" icon={<ShieldCheck className="h-3.5 w-3.5" />} label="Awaiting sign-off" value={approvals.length} sub={`${decideable.length} you can decide`} to="/approvals" />,
            <StatTile key="4" icon={<TicketIcon className="h-3.5 w-3.5" />} label="Tickets blocked" value={blocked.length} sub={`${tickets.filter((t) => t.status !== 'done').length} open in total`} tone={blocked.length ? 'danger' : undefined} to="/tickets" />,
          ]
        : role === 'engineer'
          ? [
              <StatTile key="1" icon={<Hand className="h-3.5 w-3.5" />} label="Escalations" value={escalated.length} sub="the agent handed to a human" tone={escalated.length ? 'danger' : undefined} to="/cases" />,
              <StatTile key="2" icon={<GitMerge className="h-3.5 w-3.5" />} label="Fixes to review" value={fixes.length} sub="tested PRs or patches" tone={fixes.length ? 'brand' : undefined} />,
              <StatTile key="3" icon={<ListTodo className="h-3.5 w-3.5" />} label="Tickets in review" value={inReview.length} sub={`${blocked.length} blocked`} to="/tickets" />,
              <StatTile key="4" icon={<ShieldCheck className="h-3.5 w-3.5" />} label="Approvals for you" value={decideable.length} sub="gated agent actions" to="/approvals" />,
            ]
          : role === 'admin'
            ? [
                <StatTile key="1" icon={<Inbox className="h-3.5 w-3.5" />} label="Open cases" value={open.length} sub={`${working.length} with the agent working now`} to="/cases" />,
                <StatTile key="2" icon={<Hand className="h-3.5 w-3.5" />} label="With a human" value={escalated.length + approvals.length} sub="escalations and approvals" tone={escalated.length ? 'danger' : undefined} />,
                <StatTile key="3" icon={<CheckCircle2 className="h-3.5 w-3.5" />} label="Resolution rate" value={resolution == null ? '–' : `${Math.round(resolution * 100)}%`} sub="cases closed" tone="ok" to="/insights" />,
                <StatTile key="4" icon={<CircleDollarSign className="h-3.5 w-3.5" />} label="Model spend" value={spend == null ? '–' : usd(spend)} sub="all cases" to="/insights" />,
              ]
            : [
                <StatTile key="1" icon={<ShieldCheck className="h-3.5 w-3.5" />} label="Waiting on you" value={decideable.length} sub="sign-offs and gated actions" tone={decideable.length ? 'warn' : undefined} to="/approvals" />,
                <StatTile key="2" icon={<Clock3 className="h-3.5 w-3.5" />} label="Awaiting others" value={approvals.length - decideable.length} sub="in the approvals inbox" to="/approvals" />,
                <StatTile key="3" icon={<FileText className="h-3.5 w-3.5" />} label={role === 'compliance' ? 'Config cases' : 'Product cases'} value={role === 'compliance' ? open.filter((c) => c.type === 'config').length : product.length} sub="open now" to="/cases" />,
                <StatTile key="4" icon={<Inbox className="h-3.5 w-3.5" />} label="Open cases" value={open.length} sub="across the organisation" to="/cases" />,
              ]

  const recent = (role === 'requester' ? mine : cases).slice(0, 7)

  return (
    <>
      <StatGrid className="grid-cols-2 lg:grid-cols-4">{tiles}</StatGrid>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader
            icon={<Hand className="h-4 w-4" />}
            title="Needs you"
            subtitle={actions.length ? `${actions.length} thing${actions.length > 1 ? 's' : ''} only you can move forward` : 'Nothing is waiting on you right now'}
          />
          {actions.length === 0 ? (
            <div className="flex items-start gap-2.5 px-4 py-5 text-[13px] leading-relaxed text-fg-muted">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" />
              You're all caught up. The agent follows up with people on its own and will bring things here when it needs you.
            </div>
          ) : (
            <ul className="divide-y divide-line">
              {actions.slice(0, 8).map((a) => (
                <li key={a.key}>
                  <Link to={a.to} className="group flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-surface-2">
                    <a.icon className={cn('h-4 w-4 shrink-0',
                      a.tone === 'warn' && 'text-warn',
                      a.tone === 'danger' && 'text-danger',
                      a.tone === 'ok' && 'text-ok',
                      a.tone === 'brand' && 'text-brand')} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-fg">{a.title}</span>
                      <span className="block truncate text-[12px] text-fg-subtle">{a.meta}</span>
                    </span>
                    <span className="hidden h-6 items-center gap-1 rounded-md border border-line-strong bg-surface px-2 text-[12px] font-medium text-fg-muted group-hover:text-fg sm:flex">{a.cta}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="space-y-4">
          <AgentNow working={working} />
          <DemoCallout />
        </div>
      </div>

      <Card>
        <CardHeader
          icon={<Inbox className="h-4 w-4" />}
          title={role === 'requester' ? 'Your requests' : 'Latest cases'}
          subtitle="Where each one is on its path"
          action={<Link to="/cases" className="flex items-center gap-1 text-[12.5px] font-medium text-fg-muted hover:text-fg">All cases <ArrowRight className="h-3.5 w-3.5" /></Link>}
        />
        {recent.length === 0 ? (
          <EmptyState icon={<Inbox className="h-5 w-5" />} title="No cases yet" body="Raise a request in plain words, or start one of the demo scenarios." />
        ) : (
          <ul className="divide-y divide-line">
            {recent.map((c) => <CaseLine key={c.id} c={c} />)}
          </ul>
        )}
      </Card>
    </>
  )
}

function CaseLine({ c }: { c: CaseSummary }) {
  return (
    <li>
      <Link to={`/cases/${c.id}`} className="group grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2 px-4 py-2.5 transition-colors hover:bg-surface-2 md:grid-cols-[minmax(0,1fr)_200px_auto]">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            {c.agent_busy && <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-brand" aria-label="agent working" />}
            <span className="tabular w-[58px] shrink-0 text-[12px] text-fg-subtle">{c.key}</span>
            <span className="truncate text-[13px] font-medium text-fg">{c.title}</span>
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 pl-[66px] text-[12px] text-fg-subtle">
            <Avatar name={c.requester.name} color={c.requester.avatar_color} size={14} />
            {c.requester.name} · updated {timeAgo(c.updated_at)}
          </div>
        </div>
        <MiniRail type={c.type} stage={c.stage} className="col-span-2 md:col-span-1" />
        <div className="hidden items-center gap-1.5 md:flex">
          {c.type !== 'unknown' && <Badge tone={typeTone(c.type)}>{TYPE_LABEL[c.type]}</Badge>}
          <Badge tone={stageTone(c.stage)} dot>{STAGE_LABEL[c.stage] ?? c.stage}</Badge>
        </div>
      </Link>
    </li>
  )
}

function AgentNow({ working }: { working: CaseSummary[] }) {
  return (
    <Card className="overflow-hidden">
      <div className="flex items-center gap-3 px-4 py-3">
        <AgentAvatar size={26} thinking={working.length > 0} />
        <div>
          <h3 className="text-[13.5px] font-semibold">{working.length ? `Agent is working on ${working.length} case${working.length > 1 ? 's' : ''}` : 'Agent is idle'}</h3>
          <p className="text-[12.5px] text-fg-subtle">{working.length ? 'Open one to watch each step live.' : 'It wakes on new messages, approvals and follow-ups.'}</p>
        </div>
      </div>
      {working.length > 0 && (
        <ul className="divide-y divide-line border-t border-line">
          {working.slice(0, 4).map((c) => (
            <li key={c.id}>
              <Link to={`/cases/${c.id}`} className="flex items-center gap-2.5 px-4 py-2 text-[13px] hover:bg-surface-2">
                <span className="h-1.5 w-1.5 shrink-0 animate-pulse-soft rounded-full bg-brand" aria-hidden />
                <span className="tabular text-[12px] text-fg-subtle">{c.key}</span>
                <span className="truncate text-fg">{c.title}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function DemoCallout() {
  return (
    <Card className="px-4 py-3.5">
      <h3 className="text-[13.5px] font-semibold">The five assignment scenarios</h3>
      <p className="mt-1 text-[12.5px] leading-relaxed text-fg-muted">
        A wrong dashboard number, a vague AI ask, a &ldquo;broken&rdquo; dialer, conflicting requirements and a fix that fails first. Each runs end to end from one click.
      </p>
      <Link to="/demo" className="mt-2.5 inline-flex items-center gap-1 text-[12.5px] font-medium text-brand-ink hover:underline">
        Open demo scenarios <ArrowRight className="h-3.5 w-3.5" />
      </Link>
    </Card>
  )
}

function today(): string {
  return new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })
}

function greeting(): string {
  const h = new Date().getHours()
  return h < 5 ? 'Working late' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}
