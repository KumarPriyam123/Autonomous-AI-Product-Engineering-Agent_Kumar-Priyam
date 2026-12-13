import { useQuery } from '@tanstack/react-query'
import { BadgeCheck, CheckSquare, Clock, ExternalLink, FileText, Inbox, ShieldCheck, Swords, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { PageHeader } from '@/components/AppShell'
import { ApprovalDecision, ConflictPanel, PrdDocument } from '@/components/product'
import { Avatar, Badge, EmptyState, ErrorState, Skeleton } from '@/components/ui'
import { api, type Approval, type Conflict } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, ROLE_LABEL, timeAgo } from '@/lib/utils'

type Item = { kind: 'approval'; a: Approval } | { kind: 'conflict'; c: Conflict }
const itemKey = (i: Item) => (i.kind === 'approval' ? `a${i.a.id}` : `c${i.c.id}`)

export default function Approvals() {
  const { can, user } = useAuth()
  const [state, setState] = useState<'pending' | 'decided'>('pending')
  const approvals = useQuery({
    queryKey: ['approvals', state],
    queryFn: () => api.approvals(state === 'pending' ? 'pending' : 'all'),
    refetchInterval: 15000,
  })
  const conflicts = useQuery({
    queryKey: ['conflicts', state],
    queryFn: () => api.conflicts(state === 'pending' ? 'open' : 'resolved'),
    refetchInterval: 15000,
  })
  const loading = approvals.isLoading || conflicts.isLoading

  const { mine, others } = useMemo(() => {
    const aList = (approvals.data ?? []).filter((a) => (state === 'pending' ? a.status === 'pending' : a.status !== 'pending'))
    const cList = conflicts.data ?? []
    const items: Item[] = [...aList.map((a) => ({ kind: 'approval' as const, a })), ...cList.map((c) => ({ kind: 'conflict' as const, c }))]
    const onMe = (i: Item) => (i.kind === 'approval' ? i.a.can_decide : state === 'pending' && can('conflict.resolve'))
    return { mine: items.filter(onMe), others: items.filter((i) => !onMe(i)) }
  }, [approvals.data, conflicts.data, state, can])

  const all = [...mine, ...others]
  const [selected, setSelected] = useState<string | null>(null)
  const current = all.find((i) => itemKey(i) === selected) ?? all[0]
  useEffect(() => {
    if (selected && !all.some((i) => itemKey(i) === selected)) setSelected(null)
  }, [all, selected])

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Approvals"
        subtitle={`Decisions only a person can make: PRD sign-offs, gated agent actions and conflicting requirements.${user ? ` You decide as ${ROLE_LABEL[user.role]?.toLowerCase()}.` : ''}`}
      >
        <div className="mt-6 flex gap-1.5">
          {([
            ['pending', 'Waiting', Clock],
            ['decided', 'Decided', BadgeCheck],
          ] as const).map(([k, label, Icon]) => (
            <button
              key={k}
              onClick={() => {
                setState(k)
                setSelected(null)
              }}
              className={cn(
                'flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-[12.5px] font-medium transition-colors',
                state === k ? 'border-line-strong bg-surface text-fg shadow-[var(--shadow-card)]' : 'border-transparent text-fg-muted hover:bg-fg/[0.045] hover:text-fg',
              )}
            >
              <Icon className="h-3.5 w-3.5" /> {label}
            </button>
          ))}
        </div>
      </PageHeader>

      {(approvals.error || conflicts.error) && !approvals.data ? (
        <ErrorState error={approvals.error ?? conflicts.error} onRetry={() => { approvals.refetch(); conflicts.refetch() }} />
      ) : loading ? (
        <div className="grid flex-1 gap-4 p-6 lg:grid-cols-[360px_1fr]">
          <Skeleton className="h-64" />
          <Skeleton className="h-[60vh]" />
        </div>
      ) : all.length === 0 ? (
        <EmptyState
          icon={<Inbox className="h-5 w-5" />}
          title={state === 'pending' ? 'Nothing is waiting on a decision' : 'No decisions yet'}
          body={state === 'pending' ? 'When the agent needs a sign-off or two stakeholders disagree with an agreed requirement, it lands here.' : 'Decided approvals and resolved conflicts are kept here for the record.'}
        />
      ) : (
        <div className="grid min-h-0 flex-1 lg:grid-cols-[360px_minmax(0,1fr)]">
          <div className="max-h-[40vh] min-h-0 overflow-y-auto border-b border-line bg-sidebar p-3 lg:max-h-none lg:border-b-0 lg:border-r">
            {mine.length > 0 && <Group label={state === 'pending' ? 'Waiting on you' : 'Decided'} items={mine} current={current} onPick={setSelected} />}
            {others.length > 0 && <Group label={state === 'pending' ? 'Waiting on others' : 'Other'} items={others} current={current} onPick={setSelected} />}
          </div>
          <div className="min-h-0 overflow-y-auto">
            {current && (current.kind === 'approval' ? <ApprovalDetail a={current.a} /> : <div className="mx-auto max-w-[860px] p-6"><ConflictPanel c={current.c} caseId={current.c.case_id} showCase /></div>)}
          </div>
        </div>
      )}
    </div>
  )
}

function Group({ label, items, current, onPick }: { label: string; items: Item[]; current?: Item; onPick: (k: string) => void }) {
  return (
    <div className="mb-4">
      <div className="mb-1.5 px-2 text-[12px] font-medium text-fg-subtle">{label} · {items.length}</div>
      <div className="space-y-1">
        {items.map((i) => {
          const k = itemKey(i)
          const active = current && itemKey(current) === k
          return (
            <button
              key={k}
              onClick={() => onPick(k)}
              className={cn(
                'w-full rounded-xl border px-3 py-2.5 text-left transition-colors',
                active ? 'border-brand/40 bg-brand/[0.07]' : 'border-transparent hover:bg-fg/[0.035]',
              )}
            >
              {i.kind === 'approval' ? <ApprovalRow a={i.a} /> : <ConflictRow c={i.c} />}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function ApprovalRow({ a }: { a: Approval }) {
  const tone = a.status === 'approved' ? 'ok' : a.status === 'rejected' ? 'danger' : a.status === 'expired' ? 'neutral' : 'warn'
  return (
    <>
      <div className="flex items-center gap-2 text-[11.5px] text-fg-subtle">
        {a.kind === 'prd' ? <FileText className="h-3.5 w-3.5 text-feature" /> : <ShieldCheck className="h-3.5 w-3.5 text-config" />}
        <span className="font-mono">{a.case_key}</span>
        <span className="ml-auto">{timeAgo(a.created_at)}</span>
      </div>
      <div className="mt-1 line-clamp-2 text-[13px] font-medium leading-snug text-fg">{a.title}</div>
      <div className="mt-1.5 flex items-center gap-2 text-[11.5px] text-fg-subtle">
        <Badge tone={tone} className="h-5 text-[10.5px]">{a.status === 'pending' ? `for ${ROLE_LABEL[a.requested_from_role]?.toLowerCase()}` : a.status}</Badge>
        {a.requester && <span className="truncate">from {a.requester.name}'s case</span>}
      </div>
    </>
  )
}

function ConflictRow({ c }: { c: Conflict }) {
  return (
    <>
      <div className="flex items-center gap-2 text-[11.5px] text-fg-subtle">
        <Swords className="h-3.5 w-3.5 text-warn" />
        <span className="font-mono">{c.case_key}</span>
        <span className="ml-auto">{timeAgo(c.created_at)}</span>
      </div>
      <div className="mt-1 text-[13px] font-medium leading-snug text-fg">Conflict on <span className="font-mono text-[12.5px]">{c.topic}</span></div>
      <div className="mt-1 line-clamp-2 text-[12px] leading-snug text-fg-subtle">
        {c.existing.source_user?.name ?? 'Agreed'} vs {c.incoming.source_user?.name ?? 'new input'}: {c.incoming.statement}
      </div>
    </>
  )
}

function ApprovalDetail({ a }: { a: Approval }) {
  return (
    <div className="mx-auto max-w-[860px] space-y-4 p-6">
      <div className="rounded-2xl border border-line bg-surface p-5 shadow-[var(--shadow-card)]">
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-fg-subtle">
          <Link to={`/cases/${a.case_id}`} className="flex items-center gap-1 font-mono hover:text-fg">{a.case_key} <ExternalLink className="h-3 w-3" /></Link>
          <span className="truncate">{a.case_title}</span>
          <span className="ml-auto">{timeAgo(a.created_at)}</span>
        </div>
        <h2 className="mt-1.5 text-[17px] font-semibold tracking-tight">{a.title}</h2>
        {a.details.summary && (
          <div className="prose-chat mt-2 text-fg-muted"><ReactMarkdown remarkPlugins={[remarkGfm]}>{a.details.summary}</ReactMarkdown></div>
        )}
        {a.kind === 'tool_call' && (
          <div className="mt-3 rounded-xl border border-line bg-surface-2 px-3 py-2.5 font-mono text-[12px] text-fg-muted">
            {a.details.tool}({JSON.stringify(a.details.args ?? {})})
            {a.details.why && <div className="mt-1 font-sans text-fg-subtle">Why: {a.details.why}</div>}
          </div>
        )}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          {a.status === 'pending' ? (
            a.can_decide ? (
              <ApprovalDecision a={a} />
            ) : (
              <span className="text-[12.5px] text-fg-subtle">Waiting for the {ROLE_LABEL[a.requested_from_role]?.toLowerCase()} to decide.</span>
            )
          ) : (
            <div className="flex items-center gap-2 text-[13px]">
              {a.status === 'approved' ? <BadgeCheck className="h-4 w-4 text-ok" /> : a.status === 'rejected' ? <X className="h-4 w-4 text-danger" /> : <CheckSquare className="h-4 w-4 text-fg-subtle" />}
              <span className="font-medium capitalize text-fg">{a.status}</span>
              {a.decided_by && (
                <span className="flex items-center gap-1.5 text-fg-subtle">
                  by <Avatar name={a.decided_by.name} color={a.decided_by.avatar_color} size={18} /> {a.decided_by.name}
                  {a.decided_at && `, ${timeAgo(a.decided_at)}`}
                </span>
              )}
              {a.reason && <span className="italic text-fg-subtle">“{a.reason}”</span>}
            </div>
          )}
          {a.requester && (
            <span className="flex items-center gap-1.5 text-[12px] text-fg-subtle">
              <Avatar name={a.requester.name} color={a.requester.avatar_color} size={18} /> requested on {a.requester.name}'s case
            </span>
          )}
        </div>
      </div>
      {a.prd && <PrdDocument prd={a.prd} />}
    </div>
  )
}
