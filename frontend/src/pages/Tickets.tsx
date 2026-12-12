import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUpRight, Ban, CheckCircle2, CircleDashed, GitPullRequest, Link2, ListChecks, Ticket as TicketIcon, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '@/components/AppShell'
import { TICKET_ORDER, TICKET_STATUS } from '@/components/ownership'
import { Avatar, Badge, Button, EmptyState, ErrorState, Input, SectionLabel, Skeleton } from '@/components/ui'
import { api, type Ticket } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, STAGE_LABEL, timeAgo } from '@/lib/utils'

type Filter = 'all' | 'blocked' | 'open'

export default function Tickets() {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['tickets'], queryFn: () => api.tickets(), refetchInterval: 15000 })
  const [filter, setFilter] = useState<Filter>('all')
  const [caseKey, setCaseKey] = useState<string>('')
  const [selected, setSelected] = useState<number | null>(null)
  const all = data ?? []
  const cases = useMemo(() => [...new Map(all.map((t) => [t.case_key, t.case_title])).entries()], [all])
  const shown = all.filter(
    (t) => (!caseKey || t.case_key === caseKey) && (filter === 'all' || (filter === 'blocked' ? t.status === 'blocked' : t.status !== 'done')),
  )
  const current = all.find((t) => t.id === selected) ?? null
  const done = all.filter((t) => t.status === 'done').length
  const blocked = all.filter((t) => t.status === 'blocked').length

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Tickets"
        subtitle="Engineering work created from approved PRDs. The agent chases blockers and asks the requester to confirm once everything is done."
        actions={
          all.length > 0 && (
            <div className="flex items-center gap-4 text-[12.5px] text-fg-muted">
              <span className="flex items-center gap-2">
                <span className="relative h-1.5 w-28 overflow-hidden rounded-full bg-white/[0.08]" role="meter" aria-valuemin={0} aria-valuemax={all.length} aria-valuenow={done} aria-label="Tickets done">
                  <span className="absolute inset-y-0 left-0 rounded-full bg-ok" style={{ width: `${(done / all.length) * 100}%` }} />
                </span>
                <span className="font-mono">{done}/{all.length}</span> done
              </span>
              {blocked > 0 && <Badge tone="danger" dot>{blocked} blocked</Badge>}
            </div>
          )
        }
      >
        <div className="mt-6 flex flex-wrap items-center gap-1.5">
          {([
            ['all', 'All'],
            ['open', 'Not done'],
            ['blocked', 'Blocked'],
          ] as const).map(([k, label]) => (
            <button
              key={k}
              onClick={() => setFilter(k)}
              aria-pressed={filter === k}
              className={cn(
                'flex h-8 items-center rounded-lg border px-3 text-[12.5px] font-medium transition-colors',
                filter === k ? 'border-brand/40 bg-brand/10 text-brand-ink' : 'border-line text-fg-muted hover:bg-white/[0.04]',
              )}
            >
              {label}
            </button>
          ))}
          {cases.length > 1 && (
            <select
              value={caseKey}
              onChange={(e) => setCaseKey(e.target.value)}
              aria-label="Filter by case"
              className="ml-2 h-8 rounded-lg border border-line bg-surface px-2.5 text-[12.5px] text-fg-muted focus:border-brand/50 focus:outline-none"
            >
              <option value="">All cases</option>
              {cases.map(([k, title]) => (
                <option key={k} value={k}>{k} · {title.slice(0, 48)}</option>
              ))}
            </select>
          )}
        </div>
      </PageHeader>

      {error && !data ? (
        <ErrorState error={error} onRetry={() => refetch()} />
      ) : isLoading ? (
        <div className="grid flex-1 grid-cols-5 gap-3 p-6">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-72" />)}</div>
      ) : all.length === 0 ? (
        <EmptyState
          icon={<TicketIcon className="h-5 w-5" />}
          title="No tickets yet"
          body="When a PRD is approved, the agent splits it into engineering tickets with acceptance criteria and dependencies. They show up here."
        />
      ) : (
        <div className="relative flex min-h-0 flex-1">
          <div className="min-w-0 flex-1 overflow-x-auto overflow-y-hidden">
            <div className="grid h-full min-w-[1080px] grid-cols-5 gap-3 p-5">
              {TICKET_ORDER.map((s) => {
                const col = shown.filter((t) => t.status === s)
                return (
                  <section key={s} className="flex min-h-0 flex-col rounded-2xl border border-line bg-[#0b0b0f]" aria-label={TICKET_STATUS[s].label}>
                    <header className="flex items-center gap-2 px-3.5 py-3">
                      <span className={cn('h-2 w-2 rounded-full', TICKET_STATUS[s].dot)} />
                      <h2 className="text-[12.5px] font-semibold">{TICKET_STATUS[s].label}</h2>
                      <span className="font-mono text-[11.5px] text-fg-subtle">{col.length}</span>
                    </header>
                    <div className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2.5 pb-3">
                      {col.map((t) => <TicketCard key={t.id} t={t} active={t.id === selected} onOpen={() => setSelected(t.id)} />)}
                      {col.length === 0 && <div className="rounded-xl border border-dashed border-line px-3 py-6 text-center text-[12px] text-fg-subtle">Nothing here</div>}
                    </div>
                  </section>
                )
              })}
            </div>
          </div>
          <AnimatePresence>
            {current && <TicketDrawer key={current.id} t={current} onClose={() => setSelected(null)} />}
          </AnimatePresence>
        </div>
      )}
    </div>
  )
}

function TicketCard({ t, active, onOpen }: { t: Ticket; active: boolean; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        'w-full rounded-xl border bg-surface p-3 text-left shadow-[var(--shadow-card)] transition-colors',
        active ? 'border-brand/50 ring-2 ring-brand/15' : 'border-line hover:border-line-strong',
        t.status === 'blocked' && !active && 'border-danger/30',
      )}
    >
      <div className="flex items-center gap-2 text-[11.5px]">
        <span className="font-mono font-medium text-fg-muted">{t.key}</span>
        <span className="text-fg-subtle">·</span>
        <span className="font-mono text-fg-subtle">{t.case_key}</span>
        {t.prd_version && <span className="ml-auto font-mono text-[10.5px] text-fg-subtle">PRD v{t.prd_version}</span>}
      </div>
      <div className="mt-1.5 text-[13px] font-medium leading-snug text-fg">{t.title}</div>
      {t.status === 'blocked' && t.blocked_reason && (
        <div className="mt-2 flex items-start gap-1.5 rounded-lg bg-danger/[0.08] px-2 py-1.5 text-[11.5px] leading-snug text-danger">
          <Ban className="mt-px h-3 w-3 shrink-0" /> {t.blocked_reason}
        </div>
      )}
      <div className="mt-2.5 flex items-center gap-2.5 text-[11px] text-fg-subtle">
        <span className="flex items-center gap-1"><ListChecks className="h-3 w-3" /> {t.acceptance_criteria.length}</span>
        {t.depends_on.length > 0 && (
          <span className={cn('flex items-center gap-1', t.waiting_on.length && 'text-warn')} title={t.waiting_on.length ? `Waiting on ${t.waiting_on.map((w) => w.key).join(', ')}` : 'Dependencies done'}>
            <Link2 className="h-3 w-3" /> {t.depends_on.join(', ')}
          </span>
        )}
        {t.external_ref && <GitPullRequest className="h-3 w-3" />}
        {t.assignee && <span className="ml-auto"><Avatar name={t.assignee.name} color={t.assignee.avatar_color} size={18} /></span>}
      </div>
    </button>
  )
}

function TicketDrawer({ t, onClose }: { t: Ticket; onClose: () => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [pending, setPending] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const editable = can('ticket.update') && t.case_stage !== 'closed'
  const save = useMutation({
    mutationFn: (status: string) => api.updateTicket(t.id, { status, blocked_reason: status === 'blocked' ? reason.trim() : undefined }),
    onSuccess: (r) => {
      toast.success(`${r.key} → ${TICKET_STATUS[r.status]?.label ?? r.status}`, r.case_stage === 'validating' ? { description: 'All tickets done: the requester is asked to confirm.' } : undefined)
      setPending(null)
      setReason('')
      qc.invalidateQueries({ queryKey: ['tickets'] })
      qc.invalidateQueries({ queryKey: ['case', t.case_id] })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  const choose = (s: string) => (s === 'blocked' ? setPending('blocked') : save.mutate(s))

  return (
    <motion.aside
      initial={{ x: 24, opacity: 0 }}
      animate={{ x: 0, opacity: 1 }}
      exit={{ x: 24, opacity: 0 }}
      transition={{ duration: 0.18 }}
      className="absolute inset-y-0 right-0 z-30 flex w-full max-w-[440px] flex-col border-l border-line bg-[#0d0d12] shadow-[-24px_0_64px_-24px_rgb(0_0_0/0.8)]"
      aria-label={`${t.key} details`}
    >
      <div className="flex items-start gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-[12px]">
            <span className="font-mono font-medium text-fg-muted">{t.key}</span>
            <Badge tone={TICKET_STATUS[t.status]?.tone ?? 'neutral'} dot>{TICKET_STATUS[t.status]?.label ?? t.status}</Badge>
          </div>
          <h2 className="mt-1.5 text-[16px] font-semibold leading-snug">{t.title}</h2>
          <Link to={`/cases/${t.case_id}`} className="mt-1.5 block text-[12px] leading-snug text-fg-subtle hover:text-brand-ink">
            <span className="whitespace-nowrap font-mono">{t.case_key}</span> {t.case_title} · {STAGE_LABEL[t.case_stage] ?? t.case_stage}
            <ArrowUpRight className="ml-0.5 inline h-3 w-3" />
          </Link>
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="grid h-8 w-8 place-items-center rounded-lg text-fg-subtle hover:bg-white/[0.06] hover:text-fg">
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-5">
        {editable && (
          <div>
            <SectionLabel>Status</SectionLabel>
            <div className="grid grid-cols-5 gap-1 rounded-xl border border-line bg-surface p-1" role="radiogroup" aria-label="Ticket status">
              {TICKET_ORDER.map((s) => (
                <button
                  key={s}
                  type="button"
                  role="radio"
                  aria-checked={t.status === s}
                  disabled={save.isPending}
                  onClick={() => t.status !== s && choose(s)}
                  className={cn(
                    'h-8 rounded-lg text-[11.5px] font-medium transition-colors',
                    t.status === s ? 'bg-white/[0.08] text-fg' : 'text-fg-subtle hover:bg-white/[0.04] hover:text-fg-muted',
                    pending === s && 'bg-danger/10 text-danger',
                  )}
                >
                  {TICKET_STATUS[s].label}
                </button>
              ))}
            </div>
            {pending === 'blocked' && (
              <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="mt-2 flex gap-2">
                <Input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What blocks it? (the PM is alerted)" aria-label="Blocked reason" className="h-9 text-[13px]" />
                <Button size="sm" variant="danger" className="h-9" onClick={() => save.mutate('blocked')} disabled={reason.trim().length < 3} loading={save.isPending}>Block</Button>
              </motion.div>
            )}
            {t.waiting_on.length > 0 && (
              <p className="mt-2 text-[12px] text-warn">Can't be done before {t.waiting_on.map((w) => `${w.key} (${TICKET_STATUS[w.status]?.label.toLowerCase() ?? w.status})`).join(', ')}.</p>
            )}
          </div>
        )}

        {t.status === 'blocked' && t.blocked_reason && (
          <div className="flex items-start gap-2.5 rounded-xl border border-danger/25 bg-danger/[0.06] px-3.5 py-3 text-[13px] text-fg">
            <Ban className="mt-0.5 h-4 w-4 shrink-0 text-danger" />
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-danger">Blocked</div>
              {t.blocked_reason}
            </div>
          </div>
        )}

        <div>
          <SectionLabel>What to build</SectionLabel>
          <p className="whitespace-pre-line text-[13.5px] leading-relaxed text-fg-muted">{t.description || 'No description.'}</p>
        </div>

        <div>
          <SectionLabel>Acceptance criteria</SectionLabel>
          <ul className="space-y-1.5">
            {t.acceptance_criteria.map((a, i) => (
              <li key={i} className="flex items-start gap-2 text-[13px] leading-snug text-fg-muted">
                {t.status === 'done' ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" /> : <CircleDashed className="mt-0.5 h-3.5 w-3.5 shrink-0 text-fg-subtle" />}
                {a}
              </li>
            ))}
          </ul>
        </div>

        {t.depends_on.length > 0 && (
          <div>
            <SectionLabel>Depends on</SectionLabel>
            <div className="flex flex-wrap gap-1.5">
              {t.depends_on.map((k) => {
                const w = t.waiting_on.find((x) => x.key === k)
                return <Badge key={k} tone={w ? TICKET_STATUS[w.status]?.tone ?? 'warn' : 'ok'}>{k} · {w ? TICKET_STATUS[w.status]?.label : 'Done'}</Badge>
              })}
            </div>
          </div>
        )}

        <dl className="grid grid-cols-2 gap-2 text-[12px]">
          <Meta k="From PRD" v={t.prd_version ? `v${t.prd_version} (approved)` : '-'} />
          <Meta k="Assignee" v={t.assignee?.name ?? 'Unassigned'} />
          <Meta k="Created" v={timeAgo(t.created_at)} />
          <Meta k="Updated" v={t.updated_at ? timeAgo(t.updated_at) : '-'} />
        </dl>
        <p className="text-[11.5px] leading-relaxed text-fg-subtle">
          A pull request whose branch or title mentions <span className="font-mono">{t.key}</span> moves this ticket automatically (opened: in review, merged: done).
        </p>
      </div>
    </motion.aside>
  )
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2">
      <dt className="text-fg-subtle">{k}</dt>
      <dd className="mt-0.5 text-fg">{v}</dd>
    </div>
  )
}
