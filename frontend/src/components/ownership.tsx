import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import {
  AlarmClock,
  Bell,
  BellRing,
  Brain,
  CheckCheck,
  CheckCircle2,
  CircleSlash,
  GitMerge,
  GitPullRequestClosed,
  Lightbulb,
  RotateCcw,
  ThumbsDown,
  ThumbsUp,
  Ticket as TicketIcon,
  Trash2,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { api, type CaseDetail, type Feedback, type Followup, type Message, type Notification } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, formatTime, timeAgo } from '@/lib/utils'
import { AgentRow } from './agent'
import { Badge, Button, SectionLabel, Textarea, type Tone } from './ui'

/* ------------------------------------------------------------------ ticket status vocabulary */
export const TICKET_STATUS: Record<string, { label: string; tone: Tone; dot: string }> = {
  todo: { label: 'To do', tone: 'neutral', dot: 'bg-fg-subtle' },
  in_progress: { label: 'In progress', tone: 'brand', dot: 'bg-brand' },
  blocked: { label: 'Blocked', tone: 'danger', dot: 'bg-danger' },
  in_review: { label: 'In review', tone: 'enhancement', dot: 'bg-enhancement' },
  done: { label: 'Done', tone: 'ok', dot: 'bg-ok' },
}
export const TICKET_ORDER = ['todo', 'in_progress', 'blocked', 'in_review', 'done'] as const

export const FOLLOWUP_LABEL: Record<string, string> = {
  chase_approval: 'Chase approval',
  ask_info: 'Missing information',
  check_ticket: 'Delivery check',
  validate_fix: "Confirm it's solved",
  custom: 'Agent follow-up',
}

function when(iso: string): string {
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  const diff = d.getTime() - Date.now()
  if (diff <= 0) return 'due now'
  const m = Math.round(diff / 60000)
  if (m < 60) return `in ${m} min`
  const h = Math.round(m / 60)
  if (h < 48) return `in ${h} h`
  return `in ${Math.round(h / 24)} days`
}

/* ------------------------------------------------------------------ validation (chat) */
export function ValidationCard({ m, c, live }: { m: Message; c: CaseDetail; live: boolean }) {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [notSolved, setNotSolved] = useState(false)
  const [reason, setReason] = useState('')
  const canAnswer = live && c.stage === 'validating' && (user?.id === c.requester.id || user?.role === 'admin')
  const decide = useMutation({
    mutationFn: (solved: boolean) => api.validate(c.id, solved, solved ? '' : reason.trim()),
    onSuccess: (_, solved) => {
      toast.success(solved ? 'Thanks. Case closed.' : 'Reopened. The agent is on it.')
      qc.invalidateQueries({ queryKey: ['case', c.id] })
      qc.invalidateQueries({ queryKey: ['followups', c.id] })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  return (
    <AgentRow time={m.created_at}>
      <div className="overflow-hidden rounded-2xl rounded-tl-md border border-brand-2/25 bg-[linear-gradient(180deg,rgb(45_212_191/0.07),rgb(45_212_191/0.012))]">
        <div className="flex items-start gap-3 px-4 py-3.5">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-brand-2/30 bg-brand-2/10 text-brand-2">
            <CheckCheck className="h-4.5 w-4.5" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-brand-2">Is it solved for you?</div>
            <p className="mt-1 whitespace-pre-line text-[13.5px] leading-relaxed text-fg-muted">{m.content.replaceAll('**', '')}</p>
            {canAnswer && !notSolved && (
              <div className="mt-3 flex gap-2">
                <Button size="sm" onClick={() => decide.mutate(true)} loading={decide.isPending && decide.variables === true} icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
                  Solved
                </Button>
                <Button size="sm" variant="outline" onClick={() => setNotSolved(true)} icon={<RotateCcw className="h-3.5 w-3.5" />}>
                  Not solved
                </Button>
              </div>
            )}
            {canAnswer && notSolved && (
              <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="mt-3">
                <Textarea
                  autoFocus
                  rows={2}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="What is still wrong? e.g. Jaipur's total is still 12k off for 10 Dec."
                  className="text-[13px]"
                  aria-label="What is still wrong"
                />
                <div className="mt-2 flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setNotSolved(false)}>Cancel</Button>
                  <Button size="sm" variant="danger" onClick={() => decide.mutate(false)} loading={decide.isPending} disabled={reason.trim().length < 3}>
                    Reopen with this reason
                  </Button>
                </div>
              </motion.div>
            )}
            {!canAnswer && live && c.stage === 'validating' && (
              <p className="mt-2 text-[12px] text-fg-subtle">Waiting for {c.requester.name} to confirm.</p>
            )}
          </div>
        </div>
      </div>
    </AgentRow>
  )
}

/* ------------------------------------------------------------------ lifecycle events (chat) */
export function LifecycleEvent({ m }: { m: Message }) {
  const k = m.meta.kind
  if (k === 'case_closed') {
    const confirmed = (m.meta.outcome as string) === 'confirmed'
    return (
      <motion.div initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="flex items-center gap-3">
        <div className="h-px flex-1 bg-gradient-to-r from-transparent to-ok/30" />
        <div className={cn('flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-[12.5px] font-medium', confirmed ? 'border-ok/30 bg-ok/10 text-ok' : 'border-line-strong bg-surface-2 text-fg-muted')}>
          {confirmed ? <CheckCircle2 className="h-3.5 w-3.5" /> : <CircleSlash className="h-3.5 w-3.5" />}
          {confirmed ? `Resolved · confirmed by ${String(m.meta.actor_name ?? 'the requester')}` : 'Closed without confirmation'}
          <span className="font-normal text-fg-subtle">{formatTime(m.created_at)}</span>
        </div>
        <div className="h-px flex-1 bg-gradient-to-l from-transparent to-ok/30" />
      </motion.div>
    )
  }
  if (k === 'case_reopened') {
    return (
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="rounded-xl border border-warn/25 bg-warn/[0.05] px-4 py-3">
        <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-warn">
          <RotateCcw className="h-3.5 w-3.5" /> Reopened{Number(m.meta.reopen_count) > 1 ? ` (${m.meta.reopen_count}x)` : ''}
          <span className="ml-auto font-normal normal-case tracking-normal text-fg-subtle">{formatTime(m.created_at)}</span>
        </div>
        <p className="mt-1.5 text-[13.5px] text-fg">&ldquo;{String(m.meta.reason)}&rdquo;</p>
        <p className="mt-1 text-[12px] text-fg-subtle">{String(m.meta.actor_name)} · back to {String(m.meta.stage_to).replace('_', ' ')} · saved as a fact the agent must address first</p>
      </motion.div>
    )
  }
  const icon =
    k === 'followup' ? <BellRing className="h-3.5 w-3.5 text-warn" /> :
    k === 'pr_closed' ? <GitPullRequestClosed className="h-3.5 w-3.5 text-danger" /> :
    k === 'ticket_update' ? <TicketIcon className={cn('h-3.5 w-3.5', m.meta.to === 'blocked' ? 'text-danger' : m.meta.to === 'done' ? 'text-ok' : 'text-brand-ink')} /> :
    <GitMerge className="h-3.5 w-3.5 text-ok" />
  const parts = m.content.split(/(\*\*[^*]+\*\*)/g)
  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-start gap-3 pl-[42px]">
      <div className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border border-line bg-surface-2">{icon}</div>
      <div className="min-w-0 flex-1 text-[12.5px] leading-relaxed">
        {k === 'followup' && <span className="mr-1.5 font-medium text-warn">Follow-up</span>}
        <span className="text-fg-muted">{parts.map((p, i) => (p.startsWith('**') ? <strong key={i} className="font-semibold text-fg">{p.slice(2, -2)}</strong> : p))}</span>
        <span className="ml-2 text-fg-subtle">{formatTime(m.created_at)}</span>
        {k === 'ticket_update' && m.meta.actor_name ? <div className="text-fg-subtle">by {String(m.meta.actor_name)}</div> : null}
      </div>
    </motion.div>
  )
}

/** The agent's own follow-up nudge (author agent, kind followup) renders as a compact agent bubble. */
export function FollowupNudge({ m }: { m: Message }) {
  return (
    <AgentRow time={m.created_at}>
      <div className="inline-flex items-start gap-2.5 rounded-2xl rounded-tl-md border border-warn/20 bg-warn/[0.04] px-4 py-3">
        <AlarmClock className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-warn">Follow-up {m.meta.attempt ? `· ${m.meta.attempt} of ${m.meta.max_attempts}` : ''}</div>
          <p className="mt-0.5 text-[13.5px] leading-relaxed text-fg-muted">{m.content}</p>
        </div>
      </div>
    </AgentRow>
  )
}

/* ------------------------------------------------------------------ feedback on agent messages */
export function useMyFeedback(caseId: number) {
  const { data } = useQuery({ queryKey: ['feedback', caseId], queryFn: () => api.myFeedback(caseId) })
  return useMemo(() => new Map((data ?? []).filter((f) => f.target_type === 'message').map((f) => [f.target_id, f])), [data])
}

export function FeedbackBar({ caseId, messageId, mine }: { caseId: number; messageId: number; mine?: Feedback }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const send = useMutation({
    mutationFn: (v: { verdict: 'up' | 'down'; correction?: string }) => api.feedback(caseId, { target_type: 'message', target_id: messageId, ...v }),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ['feedback', caseId] })
      if (v.correction) toast.success('Saved as a lesson', { description: 'The agent will use it on similar requests.' })
      setOpen(false)
      setText('')
    },
    onError: (e) => toast.error((e as Error).message),
  })
  const verdict = mine?.verdict
  return (
    <div className="mt-1.5">
      <div className={cn('flex items-center gap-1 transition-opacity', verdict || open ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 focus-within:opacity-100')}>
        <button
          type="button"
          aria-label="Helpful"
          aria-pressed={verdict === 'up'}
          onClick={() => send.mutate({ verdict: 'up' })}
          className={cn('grid h-6 w-6 place-items-center rounded-md text-fg-subtle hover:bg-white/[0.06] hover:text-fg', verdict === 'up' && 'text-ok')}
        >
          <ThumbsUp className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          aria-label="Not helpful, correct the agent"
          aria-pressed={verdict === 'down'}
          onClick={() => setOpen((o) => !o)}
          className={cn('grid h-6 w-6 place-items-center rounded-md text-fg-subtle hover:bg-white/[0.06] hover:text-fg', verdict === 'down' && 'text-danger')}
        >
          <ThumbsDown className="h-3.5 w-3.5" />
        </button>
        {verdict === 'down' && mine?.correction && (
          <span className="flex items-center gap-1 text-[11.5px] text-fg-subtle"><Lightbulb className="h-3 w-3 text-warn" /> lesson saved</span>
        )}
      </div>
      {open && (
        <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="mt-2 max-w-[520px] rounded-xl border border-line-strong bg-surface-2 p-2.5">
          <Textarea
            autoFocus
            rows={2}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="What should the agent have said or done? This becomes a lesson for similar requests."
            className="border-0 bg-transparent p-1.5 text-[13px] focus:ring-0"
            aria-label="Correction"
          />
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => send.mutate({ verdict: 'down' })}>Just thumbs down</Button>
            <Button size="sm" onClick={() => send.mutate({ verdict: 'down', correction: text.trim() })} disabled={text.trim().length < 5} loading={send.isPending}>
              Save correction
            </Button>
          </div>
        </motion.div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ case inspector: follow-ups + memory */
export function FollowupsPanel({ caseId }: { caseId: number }) {
  const { data } = useQuery({ queryKey: ['followups', caseId], queryFn: () => api.caseFollowups(caseId), refetchInterval: 30000 })
  const rows = data ?? []
  const pending = rows.filter((f) => f.status === 'pending')
  const past = rows.filter((f) => f.status !== 'pending').slice(-4).reverse()
  return (
    <div>
      <SectionLabel>Follow-ups the agent owns</SectionLabel>
      {rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line-strong p-3.5 text-[13px] text-fg-subtle">
          Nothing to chase. Pending approvals, unanswered questions, open tickets and fix validation are chased automatically.
        </div>
      ) : (
        <div className="space-y-1.5">
          {pending.map((f) => <FollowupRow key={f.id} f={f} />)}
          {past.map((f) => <FollowupRow key={f.id} f={f} />)}
        </div>
      )}
    </div>
  )
}

export function FollowupRow({ f, showCase }: { f: Followup; showCase?: boolean }) {
  const tone: Tone = f.status === 'pending' ? 'warn' : f.status === 'lapsed' ? 'danger' : f.status === 'done' ? 'ok' : 'neutral'
  return (
    <div className={cn('rounded-lg border border-line bg-surface px-3 py-2', f.status !== 'pending' && 'opacity-75')}>
      <div className="flex items-center justify-between gap-2 text-[12px]">
        <span className="flex min-w-0 items-center gap-1.5 font-medium text-fg">
          <AlarmClock className={cn('h-3.5 w-3.5 shrink-0', f.status === 'pending' ? 'text-warn' : 'text-fg-subtle')} />
          {showCase && <span className="font-mono text-fg-subtle">{f.case_key}</span>}
          <span className="truncate">{FOLLOWUP_LABEL[f.kind] ?? f.kind}</span>
        </span>
        <Badge tone={tone} className="h-5 text-[10.5px]">{f.status === 'pending' ? when(f.due_at) : f.status}</Badge>
      </div>
      <div className="mt-1 flex items-center justify-between gap-2 text-[11.5px] text-fg-subtle">
        <span className="truncate">→ {f.target_name || f.target_role || 'requester'}</span>
        <span className="flex shrink-0 items-center gap-1" title={`${f.attempts} of ${f.max_attempts} reminders sent`}>
          {Array.from({ length: f.max_attempts }).map((_, i) => (
            <span key={i} className={cn('h-1.5 w-1.5 rounded-full', i < f.attempts ? 'bg-warn' : 'bg-white/10')} />
          ))}
        </span>
      </div>
      {f.result && f.status !== 'pending' && <div className="mt-1 truncate text-[11.5px] text-fg-subtle">{f.result}</div>}
      {f.result.startsWith('error') && f.status === 'pending' && <div className="mt-1 truncate text-[11.5px] text-danger">Last attempt failed, retrying: {f.result.slice(7)}</div>}
    </div>
  )
}

export function MemoryPanel({ c }: { c: CaseDetail }) {
  const { user } = useAuth()
  const qc = useQueryClient()
  const forget = useMutation({
    mutationFn: (key: string) => api.forget(key),
    onSuccess: () => {
      toast.success('Forgotten')
      qc.invalidateQueries({ queryKey: ['case', c.id] })
    },
  })
  const own = user?.id === c.requester.id
  return (
    <div>
      <SectionLabel>{own ? 'What the agent remembers about you' : `Remembered about ${c.requester.name.split(' ')[0]}`}</SectionLabel>
      {c.requester_memory.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line-strong p-3.5 text-[13px] text-fg-subtle">
          Stable preferences (systems used, report format, centre) are remembered across cases so nobody is asked twice.
        </div>
      ) : (
        <div className="space-y-1.5">
          {c.requester_memory.map((e) => (
            <div key={e.key} className="group flex items-start gap-2.5 rounded-lg border border-line bg-surface px-3 py-2">
              <Brain className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-ink" />
              <div className="min-w-0 flex-1">
                <div className="font-mono text-[11.5px] text-fg-subtle">{e.key}</div>
                <div className="text-[13px] text-fg">{e.value}</div>
                {e.case && <div className="text-[11px] text-fg-subtle">learned on {e.case}</div>}
              </div>
              {own && (
                <button type="button" onClick={() => forget.mutate(e.key)} aria-label={`Forget ${e.key}`} className="grid h-6 w-6 place-items-center rounded-md text-fg-subtle opacity-0 hover:bg-white/[0.06] hover:text-danger focus:opacity-100 group-hover:opacity-100">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ PR actions for local patches */
export function PrActions({ caseId, attemptId }: { caseId: number; attemptId?: number }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const { data: inv } = useQuery({ queryKey: ['investigation', caseId], queryFn: () => api.investigation(caseId) })
  const attempt = inv?.fix_attempts.find((f) => f.id === attemptId)
  const mark = useMutation({
    mutationFn: (action: 'merged' | 'closed') => api.markFix(attemptId!, action),
    onSuccess: (_, a) => {
      toast.success(a === 'merged' ? 'Marked merged. The requester is asked to confirm.' : 'Marked closed. Engineering is notified.')
      qc.invalidateQueries({ queryKey: ['case', caseId] })
      qc.invalidateQueries({ queryKey: ['investigation', caseId] })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  if (!attempt) return null
  if (attempt.status === 'merged')
    return <div className="ml-[42px] mt-2 flex items-center gap-1.5 text-[12px] text-ok"><GitMerge className="h-3.5 w-3.5" /> Merged</div>
  if (!['pr_open', 'pr_local'].includes(attempt.status) || !can('fix.review')) return null
  return (
    <div className="ml-[42px] mt-2 flex flex-wrap items-center gap-2 text-[12px] text-fg-subtle">
      <span>{attempt.status === 'pr_local' ? 'Applied the patch?' : 'No webhook yet?'}</span>
      <Button size="sm" variant="secondary" onClick={() => mark.mutate('merged')} loading={mark.isPending && mark.variables === 'merged'} icon={<GitMerge className="h-3.5 w-3.5" />}>Mark merged</Button>
      <Button size="sm" variant="ghost" onClick={() => mark.mutate('closed')} icon={<X className="h-3.5 w-3.5" />}>Close without merging</Button>
    </div>
  )
}

/* ------------------------------------------------------------------ notification bell */
const NOTIF_ICON: Record<string, string> = { approval: 'text-warn', escalation: 'text-danger', followup: 'text-warn', validation: 'text-brand-2', ticket: 'text-brand-ink' }

export function NotificationBell() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const { data: summary } = useQuery({ queryKey: ['notif-summary'], queryFn: api.notificationSummary, refetchInterval: 15000 })
  const { data: items } = useQuery({ queryKey: ['notifications'], queryFn: api.notifications, enabled: open })
  const readAll = useMutation({
    mutationFn: api.readAllNotifications,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['notif-summary'] })
      qc.invalidateQueries({ queryKey: ['notifications'] })
    },
  })
  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false)
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  const go = async (n: Notification) => {
    if (!n.read) await api.readNotification(n.id).catch(() => undefined)
    qc.invalidateQueries({ queryKey: ['notif-summary'] })
    qc.invalidateQueries({ queryKey: ['notifications'] })
    setOpen(false)
    if (n.case_id) navigate(`/cases/${n.case_id}`)
  }
  const unread = summary?.unread ?? 0
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'}
        aria-expanded={open}
        className="relative grid h-8 w-8 place-items-center rounded-lg text-fg-muted hover:bg-white/[0.06] hover:text-fg"
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-brand px-1 font-mono text-[9.5px] font-semibold text-white ring-2 ring-[#0b0b0f]">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>
      {open && (
        <motion.div
          initial={{ opacity: 0, y: -4, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          className="absolute left-0 top-10 z-50 w-[380px] overflow-hidden rounded-2xl max-md:fixed max-md:inset-x-3 max-md:top-14 max-md:w-auto border border-line-strong bg-surface-2 shadow-[0_24px_64px_-16px_rgb(0_0_0/0.8)]"
          role="dialog"
          aria-label="Notifications"
        >
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <div className="text-[13.5px] font-semibold">Notifications</div>
            <button type="button" onClick={() => readAll.mutate()} disabled={!unread} className="text-[12px] font-medium text-brand-ink hover:underline disabled:text-fg-subtle disabled:no-underline">
              Mark all read
            </button>
          </div>
          <div className="max-h-[420px] overflow-y-auto">
            {!items ? (
              <div className="p-6 text-center text-[13px] text-fg-subtle">Loading…</div>
            ) : items.length === 0 ? (
              <div className="p-8 text-center text-[13px] text-fg-subtle">You're all caught up. Approvals, follow-ups and escalations show up here.</div>
            ) : (
              items.slice(0, 40).map((n) => (
                <button key={n.id} type="button" onClick={() => go(n)} className={cn('flex w-full gap-3 border-b border-line px-4 py-3 text-left last:border-0 hover:bg-white/[0.03]', !n.read && 'bg-brand/[0.04]')}>
                  <span className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full', n.read ? 'bg-transparent' : 'bg-brand')} />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2">
                      <span className={cn('text-[10.5px] font-semibold uppercase tracking-[0.08em]', NOTIF_ICON[n.kind] ?? 'text-fg-subtle')}>{n.kind}</span>
                      <span className="ml-auto shrink-0 text-[11px] text-fg-subtle">{timeAgo(n.created_at)}</span>
                    </span>
                    <span className="mt-0.5 block text-[13px] font-medium leading-snug text-fg">{n.title}</span>
                    {n.body && <span className="mt-0.5 line-clamp-2 text-[12px] leading-snug text-fg-subtle">{n.body}</span>}
                  </span>
                </button>
              ))
            )}
          </div>
        </motion.div>
      )}
    </div>
  )
}
