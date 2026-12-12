import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { Inbox, Plus, Search } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { PageHeader } from '@/components/AppShell'
import { MiniRail } from '@/components/StageRail'
import { Avatar, Badge, Button, EmptyState, ErrorState, Input, Skeleton, stageTone, typeTone } from '@/components/ui'
import { api, type CaseSummary } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, STAGE_LABEL, timeAgo, TYPE_LABEL } from '@/lib/utils'

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'active', label: 'Active' },
  { id: 'attention', label: 'Needs attention' },
  { id: 'done', label: 'Resolved' },
] as const

export default function Cases() {
  const { can } = useAuth()
  const navigate = useNavigate()
  const canSeeAll = can('case.read_all')
  const [scope, setScope] = useState<'mine' | 'all'>(canSeeAll ? 'all' : 'mine')
  const [filter, setFilter] = useState<(typeof FILTERS)[number]['id']>('all')
  const [q, setQ] = useState('')
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['cases', scope],
    queryFn: () => api.cases(scope),
    refetchInterval: 8000,
  })

  const rows = useMemo(() => {
    let r = data ?? []
    if (filter === 'active') r = r.filter((c) => !['resolved', 'closed'].includes(c.stage))
    if (filter === 'attention') r = r.filter((c) => ['escalated', 'awaiting_approval', 'validating'].includes(c.stage))
    if (filter === 'done') r = r.filter((c) => ['resolved', 'closed'].includes(c.stage))
    if (q.trim()) {
      const s = q.toLowerCase()
      r = r.filter((c) => c.title.toLowerCase().includes(s) || c.key.toLowerCase().includes(s))
    }
    return r
  }, [data, filter, q])

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Cases"
        subtitle="Every request the agent owns, from first message to confirmed resolution."
        actions={<Button icon={<Plus className="h-4 w-4" />} onClick={() => navigate('/cases/new')}>New request</Button>}
      >
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <div className="flex rounded-[10px] border border-line bg-surface p-0.5">
            {FILTERS.map((f) => (
              <button
                key={f.id}
                aria-pressed={filter === f.id}
                onClick={() => setFilter(f.id)}
                className={cn(
                  'h-7 rounded-lg px-3 text-[12.5px] font-medium transition-colors',
                  filter === f.id ? 'bg-white/[0.08] text-fg' : 'text-fg-subtle hover:text-fg-muted',
                )}
              >
                {f.label}
              </button>
            ))}
          </div>
          {canSeeAll && (
            <div className="flex rounded-[10px] border border-line bg-surface p-0.5">
              {(['all', 'mine'] as const).map((s) => (
                <button
                  key={s}
                  aria-pressed={scope === s}
                  onClick={() => setScope(s)}
                  className={cn(
                    'h-7 rounded-lg px-3 text-[12.5px] font-medium capitalize transition-colors',
                    scope === s ? 'bg-white/[0.08] text-fg' : 'text-fg-subtle hover:text-fg-muted',
                  )}
                >
                  {s === 'all' ? 'Everyone' : 'Mine'}
                </button>
              ))}
            </div>
          )}
          <div className="relative w-full sm:ml-auto sm:w-64">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-subtle" />
            <Input className="h-9 pl-9" aria-label="Search cases" placeholder="Search cases" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
      </PageHeader>

      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
        {error && !data ? (
          <ErrorState error={error} onRetry={() => refetch()} />
        ) : isLoading ? (
          <div className="space-y-2">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-[68px]" />)}</div>
        ) : rows.length === 0 ? (
          <EmptyState
            icon={<Inbox className="h-5 w-5" />}
            title={data?.length ? 'No cases match' : 'No cases yet'}
            body={data?.length ? 'Try another filter or search term.' : 'Describe a problem in your own words. The agent takes it from there.'}
            action={!data?.length && <Button icon={<Plus className="h-4 w-4" />} onClick={() => navigate('/cases/new')}>Raise the first request</Button>}
          />
        ) : (
          <div className="overflow-hidden rounded-2xl border border-line bg-surface">
            {rows.map((c, i) => <CaseRow key={c.id} c={c} i={i} />)}
          </div>
        )}
      </div>
    </div>
  )
}

function CaseRow({ c, i }: { c: CaseSummary; i: number }) {
  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: Math.min(i * 0.02, 0.2) }}>
      <Link
        to={`/cases/${c.id}`}
        className="group grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2 border-b lg:grid-cols-[minmax(0,1fr)_180px_auto] border-line px-5 py-3.5 transition-colors last:border-0 hover:bg-white/[0.025]"
      >
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            {c.agent_busy && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand" />}
            <span className="shrink-0 font-mono text-[12px] text-fg-subtle">{c.key}</span>
            <span className="truncate text-[14px] font-medium text-fg group-hover:text-white">{c.title}</span>
          </div>
          <div className="mt-1 flex items-center gap-2 text-[12px] text-fg-subtle">
            <Avatar name={c.requester.name} color={c.requester.avatar_color} size={16} />
            <span>{c.requester.name}</span>
            <span>·</span>
            <span>updated {timeAgo(c.updated_at)}</span>
          </div>
        </div>
        <MiniRail type={c.type} stage={c.stage} className="hidden lg:flex" />
        <div className="col-span-2 flex items-center gap-2 sm:col-span-1">
          {c.type !== 'unknown' && <Badge tone={typeTone(c.type)}>{TYPE_LABEL[c.type]}</Badge>}
          <Badge tone={stageTone(c.stage)} dot>{STAGE_LABEL[c.stage] ?? c.stage}</Badge>
        </div>
      </Link>
    </motion.div>
  )
}
