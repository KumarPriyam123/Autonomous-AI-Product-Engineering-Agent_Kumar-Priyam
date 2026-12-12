import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { Activity, ArrowLeft, ArrowUp, Brain, CircleDollarSign, Fingerprint, History, ListChecks, ShieldCheck, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link, useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { toast } from 'sonner'
import { AgentAvatar, Avatar, Badge, Button, EmptyState, Kbd, SectionLabel, Skeleton, stageTone, Textarea, typeTone } from '@/components/ui'
import { api, subscribeCase, type CaseDetail, type Message } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, formatTime, STAGE_LABEL, timeAgo, TYPE_LABEL, usd } from '@/lib/utils'

type Tab = 'overview' | 'activity' | 'audit'

export default function CaseView() {
  const id = Number(useParams().id)
  const qc = useQueryClient()
  const { data: c, isLoading } = useQuery({ queryKey: ['case', id], queryFn: () => api.case(id), refetchInterval: 15000 })
  const [tab, setTab] = useState<Tab>('overview')

  // Live updates: any event on this case refreshes the relevant queries.
  useEffect(() => {
    return subscribeCase(id, (event) => {
      qc.invalidateQueries({ queryKey: ['case', id] })
      if (event === 'step' || event.startsWith('run.')) qc.invalidateQueries({ queryKey: ['steps', id] })
      qc.invalidateQueries({ queryKey: ['timeline', id] })
    })
  }, [id, qc])

  if (isLoading || !c) {
    return (
      <div className="space-y-3 p-8">
        <Skeleton className="h-8 w-80" />
        <Skeleton className="h-[60vh]" />
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-4 border-b border-line px-6 py-3.5">
        <Link to="/cases" className="grid h-8 w-8 place-items-center rounded-lg text-fg-subtle hover:bg-white/[0.05] hover:text-fg" aria-label="Back to cases">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-[12px] text-fg-subtle">
            <span className="font-mono">{c.key}</span>
            <span>·</span>
            <span>opened by {c.requester.name} {timeAgo(c.created_at)}</span>
          </div>
          <h1 className="truncate text-[16px] font-semibold tracking-tight">{c.title}</h1>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={typeTone(c.type)}>{TYPE_LABEL[c.type]}</Badge>
          <Badge tone={stageTone(c.stage)} dot>{STAGE_LABEL[c.stage] ?? c.stage}</Badge>
          <span className="ml-1 flex items-center gap-1 rounded-full border border-line px-2 py-0.5 font-mono text-[11.5px] text-fg-subtle" title="Model spend on this case">
            <CircleDollarSign className="h-3 w-3" />
            {usd(c.cost_usd)}
          </span>
        </div>
      </header>

      <div className="grid min-h-0 flex-1 lg:grid-cols-[1fr_400px]">
        <Conversation c={c} />
        <aside className="hidden min-h-0 flex-col border-l border-line bg-[#0b0b0f] lg:flex">
          <div className="flex gap-1 border-b border-line px-3 py-2">
            {([
              ['overview', 'Overview', ListChecks],
              ['activity', 'Agent activity', Activity],
              ['audit', 'Audit trail', Fingerprint],
            ] as const).map(([k, label, Icon]) => (
              <button
                key={k}
                onClick={() => setTab(k)}
                className={cn(
                  'flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12.5px] font-medium transition-colors',
                  tab === k ? 'bg-white/[0.07] text-fg' : 'text-fg-subtle hover:text-fg-muted',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {tab === 'overview' && <Overview c={c} />}
            {tab === 'activity' && <AgentActivity id={c.id} />}
            {tab === 'audit' && <AuditTrail id={c.id} />}
          </div>
        </aside>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- conversation */
function Conversation({ c }: { c: CaseDetail }) {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const bottom = useRef<HTMLDivElement>(null)

  const send = useMutation({
    mutationFn: (content: string) => api.sendMessage(c.id, content),
    onSuccess: () => {
      setText('')
      qc.invalidateQueries({ queryKey: ['case', c.id] })
    },
    onError: (e) => toast.error((e as Error).message),
  })

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [c.messages.length, c.agent_busy])

  const submit = () => text.trim() && send.mutate(text.trim())

  return (
    <section className="flex min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] space-y-6 px-6 py-8">
          <AnimatePresence initial={false}>
            {c.messages.map((m) => <Bubble key={m.id} m={m} mine={m.author_id === user?.id} />)}
          </AnimatePresence>
          {c.agent_busy && <Thinking />}
          <div ref={bottom} />
        </div>
      </div>

      <div className="border-t border-line bg-bg/90 px-6 py-4 backdrop-blur">
        <div className="mx-auto max-w-[760px]">
          <div className="rounded-2xl border border-line-strong bg-surface p-1.5 focus-within:border-brand/50 focus-within:shadow-[var(--shadow-glow)]">
            <Textarea
              rows={2}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  submit()
                }
              }}
              placeholder="Reply to the agent, add context or correct it…"
              className="border-0 bg-transparent focus:ring-0"
            />
            <div className="flex items-center justify-between px-2 pb-1">
              <span className="flex items-center gap-1.5 text-[11.5px] text-fg-subtle"><Kbd>Enter</Kbd> send · <Kbd>Shift</Kbd><Kbd>Enter</Kbd> new line</span>
              <Button size="sm" onClick={submit} loading={send.isPending} disabled={!text.trim()} icon={<ArrowUp className="h-3.5 w-3.5" />}>
                Send
              </Button>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

function Bubble({ m, mine }: { m: Message; mine: boolean }) {
  const isAgent = m.author_type === 'agent'
  if (m.author_type === 'system') {
    return (
      <div className="flex items-center gap-3 text-[12px] text-fg-subtle">
        <div className="h-px flex-1 bg-line" />
        <span>{m.content}</span>
        <div className="h-px flex-1 bg-line" />
      </div>
    )
  }
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25 }}
      className={cn('flex gap-3', mine && !isAgent && 'flex-row-reverse')}
    >
      {isAgent ? <AgentAvatar size={30} /> : <Avatar name={m.author?.name ?? 'User'} color={m.author?.avatar_color} size={30} />}
      <div className={cn('min-w-0 max-w-[85%]', mine && !isAgent && 'items-end text-right')}>
        <div className={cn('mb-1 flex items-center gap-2 text-[12px]', mine && !isAgent && 'justify-end')}>
          <span className="font-medium text-fg-muted">{isAgent ? 'CredResolve agent' : m.author?.name}</span>
          <span className="text-fg-subtle">{formatTime(m.created_at)}</span>
        </div>
        <div
          className={cn(
            'inline-block rounded-2xl px-4 py-3 text-left',
            isAgent ? 'rounded-tl-md border border-line bg-surface' : 'rounded-tr-md bg-[#232036] text-fg',
          )}
        >
          <div className="prose-chat">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
          </div>
        </div>
      </div>
    </motion.div>
  )
}

function Thinking() {
  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-center gap-3">
      <AgentAvatar size={30} thinking />
      <div className="flex items-center gap-1.5 rounded-2xl rounded-tl-md border border-line bg-surface px-4 py-3">
        {[0, 1, 2].map((i) => (
          <motion.span
            key={i}
            className="h-1.5 w-1.5 rounded-full bg-brand-ink"
            animate={{ opacity: [0.25, 1, 0.25] }}
            transition={{ duration: 1.2, repeat: Infinity, delay: i * 0.18 }}
          />
        ))}
        <span className="ml-2 text-[12.5px] text-fg-subtle">Working on it</span>
      </div>
    </motion.div>
  )
}

/* ---------------------------------------------------------------- inspector */
function Overview({ c }: { c: CaseDetail }) {
  const current = [...c.classifications].reverse().find((x) => !x.superseded_by)
  return (
    <div className="space-y-6">
      <div>
        <SectionLabel>Classification</SectionLabel>
        {current ? (
          <div className="rounded-xl border border-line bg-surface p-3.5">
            <div className="flex items-center justify-between">
              <Badge tone={typeTone(current.label)}>{TYPE_LABEL[current.label] ?? current.label}</Badge>
              <span className="font-mono text-[11.5px] text-fg-subtle">{Math.round(current.confidence * 100)}% conf · v{current.version}</span>
            </div>
            <p className="mt-2.5 text-[13px] leading-relaxed text-fg-muted">{current.rationale}</p>
            {c.classifications.length > 1 && (
              <div className="mt-3 border-t border-line pt-3">
                <div className="mb-2 flex items-center gap-1.5 text-[11.5px] text-fg-subtle"><History className="h-3 w-3" /> Earlier decisions</div>
                {c.classifications.filter((x) => x.superseded_by).map((x) => (
                  <div key={x.id} className="flex items-center gap-2 py-0.5 text-[12px] text-fg-subtle line-through decoration-fg-subtle/50">
                    v{x.version} {TYPE_LABEL[x.label] ?? x.label} · {x.trigger}
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-line-strong p-3.5 text-[13px] text-fg-subtle">
            Not classified yet. The agent decides once it understands the request.
          </div>
        )}
      </div>

      <div>
        <SectionLabel>What the agent knows</SectionLabel>
        {c.facts.filter((f) => f.status === 'active').length === 0 ? (
          <div className="rounded-xl border border-dashed border-line-strong p-3.5 text-[13px] text-fg-subtle">
            Facts appear here as they are learned, each with its source and confidence.
          </div>
        ) : (
          <div className="space-y-1.5">
            {c.facts.filter((f) => f.status === 'active').map((f) => (
              <div key={f.id} className="rounded-lg border border-line bg-surface px-3 py-2">
                <div className="flex items-center justify-between text-[11.5px]">
                  <span className="font-mono text-fg-subtle">{f.key}</span>
                  <span className="text-fg-subtle">{f.source_type} · {Math.round(f.confidence * 100)}%</span>
                </div>
                <div className="mt-0.5 text-[13px] text-fg">{f.value}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div>
        <SectionLabel>Budget</SectionLabel>
        <div className="grid grid-cols-3 gap-2">
          <Stat label="Spend" value={usd(c.cost_usd)} />
          <Stat label="Tokens in" value={c.tokens_in.toLocaleString()} />
          <Stat label="Tokens out" value={c.tokens_out.toLocaleString()} />
        </div>
      </div>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2">
      <div className="text-[11px] text-fg-subtle">{label}</div>
      <div className="mt-0.5 font-mono text-[13px] text-fg">{value}</div>
    </div>
  )
}

const STEP_ICON: Record<string, typeof Brain> = { llm: Brain, tool: Wrench, policy: ShieldCheck }

function AgentActivity({ id }: { id: number }) {
  const { data } = useQuery({ queryKey: ['steps', id], queryFn: () => api.steps(id) })
  if (!data?.length)
    return <EmptyState icon={<Activity className="h-5 w-5" />} title="No agent steps yet" body="Every model call and tool call the agent makes shows up here with its cost and latency." />
  return (
    <ol className="relative space-y-3 before:absolute before:bottom-2 before:left-[13px] before:top-2 before:w-px before:bg-line">
      {data.map((s) => {
        const Icon = STEP_ICON[s.kind] ?? Wrench
        return (
          <li key={s.id} className="relative flex gap-3">
            <div className={cn('z-10 grid h-7 w-7 shrink-0 place-items-center rounded-lg border bg-surface',
              s.result_status === 'ok' ? 'border-line' : s.result_status === 'denied' ? 'border-warn/40' : 'border-danger/40')}>
              <Icon className="h-3.5 w-3.5 text-fg-muted" />
            </div>
            <div className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-mono text-[12px] text-fg">{s.tool_name || s.model}</span>
                <span className="shrink-0 font-mono text-[11px] text-fg-subtle">{s.latency_ms} ms</span>
              </div>
              {s.reasoning && <p className="mt-1 text-[12px] leading-snug text-fg-muted">{s.reasoning}</p>}
              {s.result_preview && <p className="mt-1 line-clamp-3 font-mono text-[11px] text-fg-subtle">{s.result_preview}</p>}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function AuditTrail({ id }: { id: number }) {
  const { data } = useQuery({ queryKey: ['timeline', id], queryFn: () => api.timeline(id) })
  if (!data?.length) return <EmptyState icon={<Fingerprint className="h-5 w-5" />} title="No audit entries" body="Entries are hash-chained, so any edit to history is detectable." />
  return (
    <div className="space-y-1.5">
      {data.map((a) => (
        <div key={a.id} className="rounded-lg border border-line bg-surface px-3 py-2">
          <div className="flex items-center justify-between text-[12px]">
            <span className="font-medium text-fg">{a.action}</span>
            <span className="text-fg-subtle">{formatTime(a.created_at)}</span>
          </div>
          <div className="mt-1 flex items-center justify-between font-mono text-[10.5px] text-fg-subtle">
            <span>{a.actor_type}{a.actor_id ? `#${a.actor_id}` : ''}</span>
            <span title={a.hash}>{a.hash.slice(0, 12)}…</span>
          </div>
        </div>
      ))}
    </div>
  )
}
