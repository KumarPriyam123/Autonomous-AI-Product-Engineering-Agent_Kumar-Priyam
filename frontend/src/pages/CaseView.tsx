import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { Activity, ArrowLeft, ArrowUp, CheckCircle2, ChevronRight, CircleDollarSign, PanelRightClose, PanelRightOpen, RotateCcw, X, FileText, Fingerprint, History, ListChecks, MessagesSquare, Microscope, PencilLine, UserRound } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link, useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { toast } from 'sonner'
import { ActivityTimeline, ClassificationEvent, ConfidenceMeter, EscalationNote, FindingCard, LiveStatus, PrCard, QuestionCard, TRIGGER_LABEL } from '@/components/agent'
import { DiffView, InvestigationView } from '@/components/investigation'
import { StageRail } from '@/components/StageRail'
import { FeedbackBar, FollowupNudge, FollowupsPanel, LifecycleEvent, MemoryPanel, PrActions, useMyFeedback, ValidationCard } from '@/components/ownership'
import { ApprovalRequestCard, ConflictChatCard, hasProduct, ProductEvent, productCounts, ProductView } from '@/components/product'
import { AgentAvatar, Avatar, Badge, Button, EmptyState, ErrorState, Kbd, SectionLabel, Skeleton, stageTone, Textarea, typeTone } from '@/components/ui'
import { api, subscribeCase, type CaseDetail, type Feedback, type FixAttempt, type Investigation, type Message, type Product } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, formatTime, STAGE_LABEL, timeAgo, TYPE_LABEL, usd } from '@/lib/utils'

type Tab = 'overview' | 'activity' | 'audit'

export default function CaseView() {
  const id = Number(useParams().id)
  const qc = useQueryClient()
  const { data: c, isLoading, error, refetch } = useQuery({ queryKey: ['case', id], queryFn: () => api.case(id), refetchInterval: 15000 })
  const [tab, setTab] = useState<Tab>('overview')
  const [view, setView] = useState<'chat' | 'investigation' | 'product'>('chat')
  const [focus, setFocus] = useState<number | null>(null)
  const { data: inv } = useQuery({ queryKey: ['investigation', id], queryFn: () => api.investigation(id) })
  const { data: prod } = useQuery({ queryKey: ['product', id], queryFn: () => api.product(id) })
  const counts = investigationCounts(inv)
  const showProduct = hasProduct(prod) || ['feature', 'enhancement'].includes(c?.type ?? '')
  // A product case can query data too; that alone doesn't make it an investigation.
  const showInvestigation = ['bug', 'config'].includes(c?.type ?? '') || counts.hypotheses + counts.attempts > 0 || (counts.any && !showProduct)
  const [inspector, setInspector] = useState(() => typeof window === 'undefined' || window.matchMedia('(min-width: 1024px)').matches)
  const stageBefore = pausedOn(c?.stage, prod, inv)
  const showEvidence = useCallback((evidenceId: number | null) => {
    if (evidenceId !== null) setView('investigation')
    setFocus(evidenceId)
  }, [])

  // Live updates: any event on this case refreshes the relevant queries.
  useEffect(() => {
    return subscribeCase(id, (event) => {
      qc.invalidateQueries({ queryKey: ['case', id] })
      if (event === 'step' || event.startsWith('run.')) qc.invalidateQueries({ queryKey: ['steps', id] })
      if (['evidence', 'hypothesis', 'fix_attempt', 'run.finished'].includes(event)) qc.invalidateQueries({ queryKey: ['investigation', id] })
      if (['product', 'run.finished', 'case.updated'].includes(event)) qc.invalidateQueries({ queryKey: ['product', id] })
      if (['followups.updated', 'case.updated', 'message.created'].includes(event)) qc.invalidateQueries({ queryKey: ['followups', id] })
      if (event === 'feedback') qc.invalidateQueries({ queryKey: ['feedback', id] })
      qc.invalidateQueries({ queryKey: ['timeline', id] })
    })
  }, [id, qc])

  if (error && !c) {
    return (
      <div className="grid h-full place-items-center">
        <div>
          <ErrorState error={error} onRetry={() => refetch()} />
          <div className="-mt-8 text-center"><Link to="/cases" className="text-[13px] text-brand-ink hover:underline">Back to cases</Link></div>
        </div>
      </div>
    )
  }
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
      <header className="border-b border-line px-3 pt-3 sm:px-6">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Link to="/cases" className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-fg-subtle hover:bg-white/[0.05] hover:text-fg" aria-label="Back to cases">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div className="min-w-0 flex-1 basis-[220px]">
            <div className="flex items-center gap-2 text-[12px] text-fg-subtle">
              <span className="font-mono">{c.key}</span>
              <span aria-hidden>·</span>
              <span className="truncate">opened by {c.requester.name} {timeAgo(c.created_at)}</span>
            </div>
            <h1 className="truncate text-[16px] font-semibold tracking-tight">{c.title}</h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={typeTone(c.type)}>{TYPE_LABEL[c.type]}</Badge>
            <Badge tone={stageTone(c.stage)} dot>{STAGE_LABEL[c.stage] ?? c.stage}</Badge>
            {c.reopen_count > 0 && <Badge tone="warn"><RotateCcw className="h-3 w-3" /> reopened {c.reopen_count}x</Badge>}
            <span className="hidden items-center gap-1 rounded-full border border-line px-2 py-0.5 font-mono text-[11.5px] text-fg-subtle sm:flex" title="Model spend on this case">
              <CircleDollarSign className="h-3 w-3" />
              {usd(c.cost_usd)}
            </span>
            <ReopenControl c={c} />
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setInspector((v) => !v)}
              aria-pressed={inspector}
              aria-label={inspector ? 'Hide case details' : 'Show case details'}
              title={inspector ? 'Hide details (focus mode)' : 'Show details'}
            >
              {inspector ? <PanelRightClose className="h-4 w-4" /> : <PanelRightOpen className="h-4 w-4" />}
            </Button>
          </div>
        </div>
        <StageRail type={c.type} stage={c.stage} stageBefore={stageBefore} busy={c.agent_busy} className="-mx-1 px-1 py-2.5" />
      </header>

      <div className={cn('grid min-h-0 flex-1', inspector && 'lg:grid-cols-[minmax(0,1fr)_400px]')}>
        <div className="flex min-h-0 min-w-0 flex-col">
          {(showInvestigation || showProduct) && (
            <div className="flex items-center gap-1 overflow-x-auto border-b border-line px-3 py-1.5 sm:px-4" role="tablist" aria-label="Case view">
              {([
                ['chat', 'Conversation', MessagesSquare, null, true],
                ['investigation', 'Investigation', Microscope, counts.any ? `${counts.evidence} evidence · ${counts.hypotheses} hypotheses${counts.attempts ? ` · ${counts.attempts} fix${counts.attempts > 1 ? 'es' : ''}` : ''}` : null, showInvestigation],
                ['product', 'Product', FileText, productCounts(prod), showProduct],
              ] as const).filter((t) => t[4]).map(([k, label, Icon, meta]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={view === k}
                  onClick={() => setView(k)}
                  className={cn(
                    'flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-[12.5px] font-medium transition-colors',
                    view === k ? 'bg-white/[0.07] text-fg' : 'text-fg-subtle hover:text-fg-muted',
                  )}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {label}
                  {meta && <span className="hidden font-mono text-[11px] font-normal text-fg-subtle sm:inline">{meta}</span>}
                </button>
              ))}
            </div>
          )}
          {view === 'chat' ? (
            <Conversation c={c} inv={inv} onEvidence={showEvidence} onInvestigation={() => setView('investigation')} onProduct={() => setView('product')} />
          ) : view === 'product' ? (
            <div className="min-h-0 flex-1 overflow-y-auto">
              <ProductView caseId={c.id} product={prod} onOpenChat={() => setView('chat')} />
            </div>
          ) : (
            <div className="min-h-0 flex-1 overflow-y-auto">
              <InvestigationView inv={inv} focus={focus} onFocus={showEvidence} />
            </div>
          )}
        </div>
        {inspector && <div className="fixed inset-0 z-30 bg-black/50 backdrop-blur-[2px] lg:hidden" onClick={() => setInspector(false)} aria-hidden />}
        <aside
          aria-label="Case details"
          className={cn(
            'min-h-0 flex-col border-l border-line bg-[#0b0b0f]',
            inspector ? 'fixed inset-y-0 right-0 z-40 flex w-full max-w-[420px] shadow-[0_0_80px_-10px_rgb(0_0_0/0.9)] lg:static lg:z-auto lg:max-w-none lg:shadow-none' : 'hidden',
          )}
        >
          <div className="flex items-center gap-1 border-b border-line px-3 py-2" role="tablist" aria-label="Case details">
            {([
              ['overview', 'Overview', ListChecks],
              ['activity', 'Agent activity', Activity],
              ['audit', 'Audit trail', Fingerprint],
            ] as const).map(([k, label, Icon]) => (
              <button
                key={k}
                role="tab"
                aria-selected={tab === k}
                onClick={() => setTab(k)}
                className={cn(
                  'flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12.5px] font-medium transition-colors',
                  tab === k ? 'bg-white/[0.07] text-fg' : 'text-fg-subtle hover:text-fg-muted',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
                {k === 'activity' && c.agent_busy && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-ink" aria-label="agent working" />}
              </button>
            ))}
            <Button variant="ghost" size="icon" className="ml-auto h-8 w-8 lg:hidden" onClick={() => setInspector(false)} aria-label="Close details">
              <X className="h-4 w-4" />
            </Button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {tab === 'overview' && <Overview c={c} />}
            {tab === 'activity' && <AgentActivity id={c.id} busy={c.agent_busy} />}
            {tab === 'audit' && <AuditTrail id={c.id} />}
          </div>
        </aside>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- conversation */
function Conversation({ c, inv, onEvidence, onInvestigation, onProduct }: { c: CaseDetail; inv?: Investigation; onEvidence: (id: number) => void; onInvestigation: () => void; onProduct: () => void }) {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const { data: steps } = useQuery({ queryKey: ['steps', c.id], queryFn: () => api.steps(c.id) })
  const votes = useMyFeedback(c.id)
  const lastValidationIdx = c.messages.map((m) => m.meta?.kind).lastIndexOf('validation_request')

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

  // Which agent questions have been answered (a user message came after them)?
  const lastUserIdx = c.messages.map((m) => m.author_type).lastIndexOf('user')
  const lastQuestionIdx = c.messages.map((m) => m.meta?.kind).lastIndexOf('question')
  const pick = (option: string) => {
    setText((t) => (t.trim() ? `${t.trim()} ${option}` : option))
    input.current?.focus()
  }

  const submit = () => text.trim() && send.mutate(text.trim())

  return (
    <section className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] space-y-6 px-4 py-6 sm:px-6 sm:py-8" aria-live="polite" aria-relevant="additions">
          <AnimatePresence initial={false}>
            {c.messages.map((m, i) => {
              const kind = m.meta?.kind
              if (m.author_type === 'system' && kind === 'classification') return <ClassificationEvent key={m.id} m={m} />
              if (m.author_type === 'agent' && kind === 'question')
                return (
                  <QuestionCard
                    key={m.id}
                    m={m}
                    answered={lastUserIdx > i}
                    interactive={i === lastQuestionIdx && !c.agent_busy}
                    onPick={pick}
                  />
                )
              if (m.author_type === 'agent' && kind === 'escalation') return <EscalationNote key={m.id} m={m} />
              if (m.author_type === 'agent' && kind === 'finding') return <FindingCard key={m.id} m={m} onEvidence={onEvidence} />
              if (m.author_type === 'agent' && kind === 'pr')
                return (
                  <div key={m.id}>
                    <PrCard m={m} onOpen={onInvestigation} />
                    <DiffPreview attempt={inv?.fix_attempts.find((f) => f.id === m.meta.attempt_id) ?? inv?.fix_attempts.find((f) => f.attempt_no === m.meta.attempt_no)} />
                    <PrActions caseId={c.id} attemptId={m.meta.attempt_id as number | undefined} />
                  </div>
                )
              if (m.author_type === 'agent' && kind === 'validation_request') return <ValidationCard key={m.id} m={m} c={c} live={i === lastValidationIdx} />
              if (m.author_type === 'agent' && kind === 'followup') return <FollowupNudge key={m.id} m={m} />
              if (m.author_type === 'system' && ['case_closed', 'case_reopened', 'followup', 'ticket_update', 'pr_closed'].includes(kind ?? '')) return <LifecycleEvent key={m.id} m={m} />
              if (m.author_type === 'agent' && kind === 'conflict') return <ConflictChatCard key={m.id} m={m} onOpen={onProduct} />
              if (m.author_type === 'agent' && kind === 'approval_requested') return <ApprovalRequestCard key={m.id} m={m} onOpen={onProduct} />
              if (m.author_type === 'system' && ['conflict_resolved', 'approval_decided', 'ticket'].includes(kind ?? '')) return <ProductEvent key={m.id} m={m} />
              return <Bubble key={m.id} m={m} mine={m.author_id === user?.id} caseId={c.id} vote={votes.get(m.id)} />
            })}
          </AnimatePresence>
          {c.agent_busy && <LiveStatus steps={steps} />}
          <div ref={bottom} />
        </div>
      </div>

      <div className="border-t border-line bg-bg/90 px-3 py-3 backdrop-blur sm:px-6 sm:py-4">
        <div className="mx-auto max-w-[760px]">
          <div className="rounded-2xl border border-line-strong bg-surface p-1.5 focus-within:border-brand/50 focus-within:shadow-[var(--shadow-glow)]">
            <Textarea
              ref={input}
              rows={2}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  submit()
                }
              }}
              placeholder={c.stage === 'closed' ? 'This case is closed. If the problem is back, say so here and the agent reopens it.' : 'Reply to the agent, add context or correct it…'}
              className="border-0 bg-transparent focus:ring-0"
              aria-label="Message to the agent"
            />
            <div className="flex items-center justify-between gap-2 px-2 pb-1 max-sm:justify-end">
              <span className="hidden items-center gap-1.5 text-[11.5px] text-fg-subtle sm:flex"><Kbd>Enter</Kbd> send · <Kbd>Shift</Kbd><Kbd>Enter</Kbd> new line</span>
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

function Bubble({ m, mine, caseId, vote }: { m: Message; mine: boolean; caseId: number; vote?: Feedback }) {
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
      className={cn('group flex gap-3', mine && !isAgent && 'flex-row-reverse')}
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
        {isAgent && <FeedbackBar caseId={caseId} messageId={m.id} mine={vote} />}
      </div>
    </motion.div>
  )
}

/* ---------------------------------------------------------------- inspector */
function Overview({ c }: { c: CaseDetail }) {
  const { can } = useAuth()
  const [editing, setEditing] = useState(false)
  const current = [...c.classifications].reverse().find((x) => !x.superseded_by)
  const earlier = c.classifications.filter((x) => x.superseded_by).reverse()
  const facts = c.facts.filter((f) => f.status === 'active' && f.key !== 'sufficiency')
  const replaced = c.facts.filter((f) => f.status === 'superseded').length
  return (
    <div className="space-y-6">
      <div>
        <div className="flex items-center justify-between">
          <SectionLabel>Classification</SectionLabel>
          {can('classification.override') && !editing && (
            <button
              type="button"
              onClick={() => setEditing(true)}
              className="-mt-2 flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11.5px] font-medium text-fg-subtle hover:bg-white/[0.05] hover:text-fg"
            >
              <PencilLine className="h-3 w-3" /> Override
            </button>
          )}
        </div>
        {editing && <OverrideForm c={c} current={current?.label} onDone={() => setEditing(false)} />}
        {current ? (
          <div className={cn('rounded-xl border border-line bg-surface p-3.5', editing && 'mt-2')}>
            <div className="flex items-center justify-between gap-2">
              <Badge tone={typeTone(current.label)}>{TYPE_LABEL[current.label] ?? current.label}</Badge>
              <span className="flex items-center gap-2 text-[11.5px] text-fg-subtle">
                {current.decided_by === 'human' ? (
                  <span className="flex items-center gap-1 text-warn"><UserRound className="h-3 w-3" /> human decision</span>
                ) : (
                  <ConfidenceMeter value={Math.round(current.confidence * 100)} />
                )}
                <span className="font-mono">v{current.version}</span>
              </span>
            </div>
            <p className="mt-2.5 text-[13px] leading-relaxed text-fg-muted">{current.rationale}</p>
            {current.alt_label && (
              <p className="mt-2 text-[12px] text-fg-subtle">Runner-up: {TYPE_LABEL[current.alt_label] ?? current.alt_label}</p>
            )}
            {earlier.length > 0 && (
              <div className="mt-3 border-t border-line pt-3">
                <div className="mb-2 flex items-center gap-1.5 text-[11.5px] text-fg-subtle"><History className="h-3 w-3" /> Earlier decisions</div>
                <ol className="space-y-1.5">
                  {earlier.map((x) => (
                    <li key={x.id} className="flex items-start gap-2 text-[12px] text-fg-subtle">
                      <span className="mt-px font-mono">v{x.version}</span>
                      <span className="min-w-0">
                        <span className="text-fg-muted line-through decoration-fg-subtle/60">{TYPE_LABEL[x.label] ?? x.label}</span>
                        {' · '}
                        {x.decided_by === 'human' ? 'human' : `${Math.round(x.confidence * 100)}%`} · {TRIGGER_LABEL[x.trigger] ?? x.trigger}
                        <span className="block truncate" title={x.rationale}>{x.rationale}</span>
                      </span>
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        ) : (
          !editing && (
            <div className="rounded-xl border border-dashed border-line-strong p-3.5 text-[13px] text-fg-subtle">
              Not classified yet. The agent decides once it understands the request well enough.
            </div>
          )
        )}
      </div>

      {c.summary && (
        <div>
          <SectionLabel>Agent's summary</SectionLabel>
          <div className="rounded-xl border border-line bg-surface p-3.5 text-[13px] leading-relaxed text-fg-muted">
            {c.summary}
          </div>
        </div>
      )}

      <div>
        <SectionLabel>What the agent knows</SectionLabel>
        {facts.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line-strong p-3.5 text-[13px] text-fg-subtle">
            Facts appear here as they are learned, each with its source and confidence.
          </div>
        ) : (
          <div className="space-y-1.5">
            {facts.map((f) => (
              <div key={f.id} className="rounded-lg border border-line bg-surface px-3 py-2">
                <div className="flex items-center justify-between gap-2 text-[11.5px]">
                  <span className="truncate font-mono text-fg-subtle">{f.key}</span>
                  <span className="flex shrink-0 items-center gap-2 text-fg-subtle">
                    {f.source_type}
                    <ConfidenceMeter value={Math.round(f.confidence * 100)} />
                  </span>
                </div>
                <div className="mt-0.5 text-[13px] text-fg">{f.value}</div>
              </div>
            ))}
            {replaced > 0 && <p className="px-1 pt-1 text-[11.5px] text-fg-subtle">{replaced} earlier value{replaced > 1 ? 's' : ''} replaced and kept in history.</p>}
          </div>
        )}
      </div>

      <FollowupsPanel caseId={c.id} />

      <MemoryPanel c={c} />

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

function ReopenControl({ c }: { c: CaseDetail }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const reopen = useMutation({
    mutationFn: () => api.reopen(c.id, reason.trim()),
    onSuccess: () => {
      toast.success('Reopened. The agent starts on your reason.')
      setOpen(false)
      setReason('')
      qc.invalidateQueries({ queryKey: ['case', c.id] })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  if (c.stage !== 'closed' || !can('case.reopen')) return null
  return (
    <div className="relative">
      <Button size="sm" variant="outline" onClick={() => setOpen((o) => !o)} icon={<RotateCcw className="h-3.5 w-3.5" />}>Reopen</Button>
      {open && (
        <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="absolute right-0 top-10 z-40 w-[340px] rounded-2xl border border-line-strong bg-surface-2 p-3 shadow-[0_24px_64px_-16px_rgb(0_0_0/0.8)]">
          <div className="text-[13px] font-medium">What is still wrong?</div>
          <Textarea autoFocus rows={3} value={reason} onChange={(e) => setReason(e.target.value)} className="mt-2 text-[13px]" placeholder="e.g. The 7 pm cut-off is back for Jaipur since this morning." aria-label="Reason to reopen" />
          <div className="mt-2 flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button size="sm" onClick={() => reopen.mutate()} loading={reopen.isPending} disabled={reason.trim().length < 3}>Reopen case</Button>
          </div>
        </motion.div>
      )}
    </div>
  )
}

const LABELS = ['bug', 'config', 'enhancement', 'feature', 'duplicate'] as const

function OverrideForm({ c, current, onDone }: { c: CaseDetail; current?: string; onDone: () => void }) {
  const qc = useQueryClient()
  const [label, setLabel] = useState<string>('')
  const [reason, setReason] = useState('')
  const save = useMutation({
    mutationFn: () => api.overrideClassification(c.id, label, reason.trim()),
    onSuccess: () => {
      toast.success(`Reclassified as ${TYPE_LABEL[label]}. The agent will re-plan.`)
      qc.invalidateQueries({ queryKey: ['case', c.id] })
      onDone()
    },
    onError: (e) => toast.error((e as Error).message),
  })
  return (
    <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="rounded-xl border border-warn/30 bg-warn/[0.04] p-3.5">
      <div className="text-[12.5px] font-medium text-fg">Correct the classification</div>
      <p className="mt-0.5 text-[12px] leading-snug text-fg-subtle">Saved as a human decision with your reason. The agent keeps it unless new evidence contradicts it.</p>
      <div className="mt-3 flex flex-wrap gap-1.5" role="radiogroup" aria-label="New classification">
        {LABELS.filter((l) => l !== current).map((l) => (
          <button
            key={l}
            type="button"
            role="radio"
            aria-checked={label === l}
            onClick={() => setLabel(l)}
            className={cn('rounded-full transition-opacity', label && label !== l && 'opacity-45 hover:opacity-80')}
          >
            <Badge tone={typeTone(l)} className={cn('h-7 px-3 text-[12px]', label === l && 'ring-2 ring-current/40')}>{TYPE_LABEL[l]}</Badge>
          </button>
        ))}
      </div>
      <Textarea
        rows={3}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder="Why? e.g. the ledger and dashboard disagree for the same day, so this is a defect."
        className="mt-3 text-[13px]"
        aria-label="Reason for the override"
      />
      <div className="mt-2.5 flex justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={onDone}>Cancel</Button>
        <Button size="sm" onClick={() => save.mutate()} loading={save.isPending} disabled={!label || reason.trim().length < 5}>
          Save override
        </Button>
      </div>
    </motion.div>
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

function AgentActivity({ id, busy }: { id: number; busy: boolean }) {
  const { data } = useQuery({ queryKey: ['steps', id], queryFn: () => api.steps(id) })
  if (!data?.length)
    return <EmptyState icon={<Activity className="h-5 w-5" />} title="No agent steps yet" body="Every model call, tool call and policy decision shows up here live, with its reason, cost and latency." />
  return <ActivityTimeline steps={data} busy={busy} />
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

function investigationCounts(inv: Investigation | undefined) {
  return {
    evidence: inv?.evidence.length ?? 0,
    hypotheses: inv?.hypotheses.length ?? 0,
    attempts: inv?.fix_attempts.length ?? 0,
    any: !!inv && inv.evidence.length + inv.hypotheses.length + inv.fix_attempts.length > 0,
  }
}

/** Inline preview of the tested change under a PR card, so reviewers see the fix without switching views. */
function DiffPreview({ attempt }: { attempt?: FixAttempt }) {
  const [open, setOpen] = useState(false)
  if (!attempt?.diff) return null
  const added = attempt.diff.split('\n').filter((l) => l.startsWith('+') && !l.startsWith('+++')).length
  const removed = attempt.diff.split('\n').filter((l) => l.startsWith('-') && !l.startsWith('---')).length
  return (
    <div className="ml-[42px] mt-2">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-[12px] font-medium text-fg-muted hover:bg-white/[0.04] hover:text-fg"
      >
        <ChevronRight className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-90')} />
        {open ? 'Hide' : 'Preview'} the change
        <span className="font-mono text-[11px] text-ok">+{added}</span>
        <span className="font-mono text-[11px] text-danger">−{removed}</span>
        {attempt.test_passed && <span className="flex items-center gap-1 text-[11px] font-normal text-ok"><CheckCircle2 className="h-3 w-3" /> tests passed</span>}
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
            <div className="mt-2 max-h-[420px] overflow-auto rounded-xl border border-line">
              <DiffView diff={attempt.diff} />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

/**
 * The step a paused case was on. An approval records it; for an escalation we infer it from
 * the work done so far (fix attempts mean fixing, evidence means investigating, a PRD means product).
 */
function pausedOn(stage: string | undefined, prod: Product | undefined, inv: Investigation | undefined): string | null {
  if (stage === 'awaiting_approval') {
    const pending = prod?.approvals.find((a) => a.status === 'pending')
    const before = pending?.details?.stage_before
    return typeof before === 'string' ? before : null
  }
  if (stage === 'escalated') {
    if (inv?.fix_attempts.length) return 'fixing'
    if (inv?.evidence.length) return 'investigating'
    if (prod?.prds.length) return 'product'
    return 'intake'
  }
  return null
}
