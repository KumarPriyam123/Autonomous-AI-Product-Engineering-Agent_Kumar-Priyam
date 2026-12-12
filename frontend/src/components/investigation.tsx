// Investigation workspace: hypothesis board, fix attempts (diff + test output, PR link) and evidence cards.
import { AnimatePresence, motion } from 'framer-motion'
import {
  BookOpenCheck,
  CircleCheck,
  CircleDashed,
  CircleX,
  Database,
  ExternalLink,
  FileCode2,
  FlaskConical,
  GitPullRequest,
  Globe,
  History,
  Lightbulb,
  Microscope,
  ScrollText,
  Search,
  Settings2,
  TriangleAlert,
  Wrench,
} from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { Evidence, FixAttempt, Hypothesis, Investigation } from '@/lib/api'
import { cn, formatTime } from '@/lib/utils'
import { Badge, EmptyState, type Tone } from './ui'

/* ------------------------------------------------------------------ vocabulary */
const EVIDENCE_META: Record<string, { label: string; icon: typeof Database }> = {
  query_logs: { label: 'Logs', icon: ScrollText },
  query_db_readonly: { label: 'Read replica', icon: Database },
  call_api_readonly: { label: 'API call', icon: Globe },
  search_code: { label: 'Code search', icon: Search },
  read_file: { label: 'Source file', icon: FileCode2 },
  get_config: { label: 'Config', icon: Settings2 },
  get_config_history: { label: 'Config history', icon: History },
  get_business_rule: { label: 'Business rule', icon: BookOpenCheck },
}

const HYP_TONE: Record<string, Tone> = { open: 'neutral', weakened: 'warn', confirmed: 'ok', rejected: 'danger' }
const HYP_ICON: Record<string, typeof CircleCheck> = { open: CircleDashed, weakened: TriangleAlert, confirmed: CircleCheck, rejected: CircleX }

/* ------------------------------------------------------------------ view */
export function InvestigationView({ inv, focus, onFocus }: { inv: Investigation | undefined; focus: number | null; onFocus: (id: number | null) => void }) {
  if (!inv) return <div className="p-8 text-[13px] text-fg-subtle">Loading investigation…</div>
  const { hypotheses, evidence, fix_attempts: fixes } = inv
  if (!hypotheses.length && !evidence.length && !fixes.length)
    return (
      <div className="mx-auto max-w-xl p-10">
        <EmptyState
          icon={<Microscope className="h-5 w-5" />}
          title="No investigation yet"
          body="When the agent investigates, every log query, SQL query, API call and file it reads appears here as evidence, next to its hypotheses and any fix it tests."
        />
      </div>
    )
  const confirmed = hypotheses.filter((h) => h.status === 'confirmed').length
  const pr = fixes.find((f) => f.status === 'pr_open' || f.status === 'pr_local')
  // Wide containers (inspector collapsed, big screens) put evidence side by side with the
  // reasoning, so clicking an evidence chip on a hypothesis highlights it without losing your place.
  const reasoning = (
    <>
      {hypotheses.length > 0 && (
        <Section title="Hypotheses" subtitle="Competing explanations, each tested against evidence">
          <div className="grid gap-3 @3xl:grid-cols-2 @5xl:grid-cols-1">
            {hypotheses.map((h) => (
              <HypothesisCard key={h.id} h={h} onEvidence={onFocus} />
            ))}
          </div>
        </Section>
      )}

      {fixes.length > 0 && (
        <Section title="Fix attempts" subtitle={`Each attempt runs the full CollectX test suite in a clean copy of the sandbox · max ${inv.max_fix_attempts}`}>
          <div className="space-y-3">
            {fixes.map((f, i) => (
              <FixCard key={f.id} f={f} defaultOpen={i === fixes.length - 1} />
            ))}
          </div>
        </Section>
      )}
    </>
  )
  return (
    <div className="@container">
      <div className="mx-auto max-w-[1040px] space-y-8 px-4 py-7 sm:px-6 @5xl:max-w-[1560px]">
        <div className="grid grid-cols-2 gap-2.5 @2xl:grid-cols-4">
          <Stat icon={<Lightbulb className="h-4 w-4" />} label="Hypotheses" value={`${confirmed}/${hypotheses.length}`} hint="confirmed" />
          <Stat icon={<Microscope className="h-4 w-4" />} label="Evidence" value={String(evidence.length)} hint="items collected" />
          <Stat icon={<Wrench className="h-4 w-4" />} label="Fix attempts" value={`${fixes.length}/${inv.max_fix_attempts}`} hint="limit from policy" tone={fixes.length >= inv.max_fix_attempts && !pr ? 'danger' : undefined} />
          <Stat
            icon={<GitPullRequest className="h-4 w-4" />}
            label="Pull request"
            value={pr ? (pr.pr_url ? 'Open' : 'Patch saved') : '—'}
            hint={pr ? `attempt ${pr.attempt_no}` : 'none yet'}
            tone={pr ? 'ok' : undefined}
          />
        </div>

        <div className="grid gap-8 @5xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] @5xl:items-start">
          <div className="min-w-0 space-y-8">{reasoning}</div>
          {evidence.length > 0 && (
            <div className="min-w-0 @5xl:sticky @5xl:top-4">
              <Section title="Evidence" subtitle="Everything the agent looked at, read-only, in order">
                <div className="space-y-2 @5xl:max-h-[calc(100vh-15rem)] @5xl:overflow-y-auto @5xl:pr-1">
                  {evidence.map((e) => (
                    <EvidenceCard key={e.id} e={e} focused={focus === e.id} onClose={() => onFocus(null)} />
                  ))}
                </div>
              </Section>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function Section({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <section>
      <div className="mb-3 flex items-baseline gap-3">
        <h2 className="text-[14px] font-semibold tracking-tight text-fg">{title}</h2>
        <span className="text-[12px] text-fg-subtle">{subtitle}</span>
      </div>
      {children}
    </section>
  )
}

function Stat({ icon, label, value, hint, tone }: { icon: ReactNode; label: string; value: string; hint: string; tone?: 'ok' | 'danger' }) {
  return (
    <div className="rounded-xl border border-line bg-surface px-3.5 py-3 shadow-[var(--shadow-card)]">
      <div className="flex items-center gap-1.5 text-[11.5px] text-fg-subtle">
        {icon}
        {label}
      </div>
      <div className={cn('mt-1 font-mono text-[18px] font-semibold tracking-tight', tone === 'ok' ? 'text-ok' : tone === 'danger' ? 'text-danger' : 'text-fg')}>{value}</div>
      <div className="text-[11px] text-fg-subtle">{hint}</div>
    </div>
  )
}

/* ------------------------------------------------------------------ hypotheses */
function HypothesisCard({ h, onEvidence }: { h: Hypothesis; onEvidence: (id: number) => void }) {
  const Icon = HYP_ICON[h.status] ?? CircleDashed
  const tone = HYP_TONE[h.status] ?? 'neutral'
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn(
        'relative overflow-hidden rounded-xl border bg-surface p-4',
        h.status === 'confirmed' ? 'border-ok/30' : h.status === 'rejected' ? 'border-line opacity-75' : 'border-line',
      )}
    >
      {h.status === 'confirmed' && <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-ok/70 to-transparent" />}
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11.5px] text-fg-subtle">H{h.rank} · #{h.id}</span>
        <Badge tone={tone}>
          <Icon className="h-3 w-3" />
          {h.status}
        </Badge>
      </div>
      <p className={cn('mt-2 text-[13.5px] leading-relaxed', h.status === 'rejected' ? 'text-fg-muted line-through decoration-fg-subtle/50' : 'text-fg')}>{h.statement}</p>
      {(h.evidence_for.length > 0 || h.evidence_against.length > 0) && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {h.evidence_for.map((id) => (
            <EvidenceChip key={`f${id}`} id={id} kind="for" onClick={() => onEvidence(id)} />
          ))}
          {h.evidence_against.map((id) => (
            <EvidenceChip key={`a${id}`} id={id} kind="against" onClick={() => onEvidence(id)} />
          ))}
        </div>
      )}
      {h.notes && <p className="mt-3 whitespace-pre-line border-t border-line pt-2.5 text-[12px] leading-snug text-fg-subtle">{h.notes}</p>}
    </motion.div>
  )
}

export function EvidenceChip({ id, kind, onClick, label }: { id: number; kind?: 'for' | 'against'; onClick?: () => void; label?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={label ? `E${id}: ${label}` : `Show evidence E${id}`}
      className={cn(
        'inline-flex h-6 max-w-full items-center gap-1 truncate rounded-md border px-1.5 font-mono text-[11px] transition-colors',
        kind === 'against' ? 'border-danger/25 bg-danger/[0.06] text-danger hover:bg-danger/12' : kind === 'for' ? 'border-ok/25 bg-ok/[0.06] text-ok hover:bg-ok/12' : 'border-line-strong bg-white/[0.03] text-fg-muted hover:text-fg',
      )}
    >
      {kind === 'against' ? '−' : kind === 'for' ? '+' : ''}E{id}
      {label && <span className="truncate font-sans text-fg-subtle">{label}</span>}
    </button>
  )
}

/* ------------------------------------------------------------------ fix attempts */
const FIX_STATUS: Record<string, { label: string; tone: Tone }> = {
  draft: { label: 'not tested', tone: 'neutral' },
  tested: { label: 'tests passed', tone: 'ok' },
  failed: { label: 'tests failed', tone: 'danger' },
  pr_open: { label: 'PR open', tone: 'ok' },
  pr_local: { label: 'patch saved', tone: 'ok' },
}

function FixCard({ f, defaultOpen }: { f: FixAttempt; defaultOpen: boolean }) {
  const [tab, setTab] = useState<'diff' | 'tests' | null>(defaultOpen ? 'diff' : null)
  const st = FIX_STATUS[f.status] ?? { label: f.status, tone: 'neutral' as Tone }
  const lines = f.diff.split('\n')
  const added = lines.filter((l) => l.startsWith('+') && !l.startsWith('+++')).length
  const removed = lines.filter((l) => l.startsWith('-') && !l.startsWith('---')).length
  const files = [...new Set(f.edits.map((e) => e.path))]
  const summary = f.edits[0]?.summary
  const counts = f.test_output.match(/(\d+) passed/)?.[1]
  const failedN = f.test_output.match(/(\d+) failed/)?.[1]
  return (
    <motion.div initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className={cn('overflow-hidden rounded-xl border bg-surface', f.test_passed ? 'border-ok/25' : f.test_passed === false ? 'border-danger/20' : 'border-line')}>
      <div className="flex flex-wrap items-center gap-3 px-4 py-3">
        <div className={cn('grid h-8 w-8 shrink-0 place-items-center rounded-lg border font-mono text-[12px] font-semibold', f.test_passed ? 'border-ok/30 bg-ok/10 text-ok' : f.test_passed === false ? 'border-danger/30 bg-danger/10 text-danger' : 'border-line bg-white/[0.03] text-fg-muted')}>
          #{f.attempt_no}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13.5px] font-medium text-fg">Attempt {f.attempt_no}</span>
            <Badge tone={st.tone}>{st.label}</Badge>
            {f.test_passed !== null && (
              <span className="font-mono text-[11px] text-fg-subtle">
                {counts ?? 0} passed{failedN ? ` · ${failedN} failed` : ''}
              </span>
            )}
          </div>
          {summary && <p className="mt-0.5 text-[12.5px] leading-snug text-fg-muted">{summary}</p>}
        </div>
        <div className="flex items-center gap-2 font-mono text-[11.5px]">
          <span className="text-ok">+{added}</span>
          <span className="text-danger">−{removed}</span>
          <span className="text-fg-subtle">· {files.length} file{files.length > 1 ? 's' : ''}</span>
        </div>
        {f.pr_url && (
          <a href={f.pr_url} target="_blank" rel="noreferrer" className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-ok/30 bg-ok/10 px-2.5 text-[12px] font-medium text-ok hover:bg-ok/15">
            <GitPullRequest className="h-3.5 w-3.5" /> View PR <ExternalLink className="h-3 w-3" />
          </a>
        )}
      </div>
      <div className="flex gap-1 border-t border-line px-3 py-1.5">
        {(['diff', 'tests'] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(tab === t ? null : t)}
            className={cn('flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[12px] font-medium transition-colors', tab === t ? 'bg-white/[0.07] text-fg' : 'text-fg-subtle hover:text-fg-muted')}
          >
            {t === 'diff' ? <FileCode2 className="h-3.5 w-3.5" /> : <FlaskConical className="h-3.5 w-3.5" />}
            {t === 'diff' ? 'Diff' : 'Test output'}
          </button>
        ))}
        <span className="ml-auto self-center truncate font-mono text-[11px] text-fg-subtle">{files.join(', ')}</span>
      </div>
      <AnimatePresence initial={false}>
        {tab && (
          <motion.div initial={{ height: 0 }} animate={{ height: 'auto' }} exit={{ height: 0 }} className="overflow-hidden border-t border-line">
            {tab === 'diff' ? <DiffView diff={f.diff} /> : <TestOutput text={f.test_output || 'Not run yet.'} passed={f.test_passed} />}
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  )
}

export function DiffView({ diff }: { diff: string }) {
  return (
    <div className="max-h-[420px] overflow-auto bg-black/30 py-2 font-mono text-[11.5px] leading-[1.6]">
      {diff.split('\n').map((l, i) => {
        const cls = l.startsWith('+++') || l.startsWith('---')
          ? 'text-fg-muted font-semibold'
          : l.startsWith('@@')
            ? 'text-brand-ink bg-brand/[0.06]'
            : l.startsWith('+')
              ? 'bg-ok/[0.09] text-[#a7f3d0]'
              : l.startsWith('-')
                ? 'bg-danger/[0.09] text-[#fecaca]'
                : 'text-fg-subtle'
        return (
          <div key={i} className={cn('whitespace-pre px-4', cls)}>
            {l || ' '}
          </div>
        )
      })}
    </div>
  )
}

function TestOutput({ text, passed }: { text: string; passed: boolean | null }) {
  return (
    <div className="max-h-[360px] overflow-auto bg-black/30 px-4 py-3 font-mono text-[11.5px] leading-[1.55]">
      {text.split('\n').map((l, i) => (
        <div
          key={i}
          className={cn(
            'whitespace-pre-wrap break-words',
            /^(FAILED|E\s|ERROR)/.test(l) ? 'text-danger' : /passed/.test(l) && passed ? 'text-ok' : /failed/.test(l) ? 'text-danger' : 'text-fg-muted',
          )}
        >
          {l || ' '}
        </div>
      ))}
    </div>
  )
}

/* ------------------------------------------------------------------ evidence */
function EvidenceCard({ e, focused, onClose }: { e: Evidence; focused: boolean; onClose: () => void }) {
  const [userOpen, setUserOpen] = useState(false)
  const open = userOpen || focused
  const ref = useRef<HTMLDivElement>(null)
  const meta = EVIDENCE_META[e.tool] ?? { label: e.tool, icon: Search }
  const Icon = meta.icon
  useEffect(() => {
    if (focused) {
      ref.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      const t = setTimeout(onClose, 2400)
      return () => clearTimeout(t)
    }
  }, [focused, onClose])
  const params = Object.entries(e.input).filter(([, v]) => v !== '' && v !== null && v !== false && !(Array.isArray(v) && !v.length))
  return (
    <div ref={ref} id={`evidence-${e.id}`} className={cn('rounded-xl border bg-surface transition-shadow duration-500', focused ? 'border-brand/50 shadow-[var(--shadow-glow)]' : 'border-line')}>
      <button type="button" onClick={() => setUserOpen(!open)} className="flex w-full items-start gap-3 px-4 py-3 text-left" aria-expanded={open}>
        <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-line bg-white/[0.03] text-brand-ink">
          <Icon className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-[11.5px] text-fg-subtle">
            <span className="font-mono text-fg-muted">E{e.id}</span>
            <span>·</span>
            <span className="font-medium">{meta.label}</span>
            <span className="ml-auto">{formatTime(e.created_at)}</span>
          </div>
          <p className="mt-0.5 text-[13px] leading-snug text-fg">{e.summary || e.tool}</p>
          {params.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1">
              {params.slice(0, 5).map(([k, v]) => (
                <span key={k} className="max-w-[420px] truncate rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[10.5px] text-fg-subtle" title={String(v)}>
                  {k}={typeof v === 'string' ? v.replace(/\s+/g, ' ') : JSON.stringify(v)}
                </span>
              ))}
            </div>
          )}
        </div>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0 }} animate={{ height: 'auto' }} exit={{ height: 0 }} className="overflow-hidden border-t border-line">
            <pre className="max-h-[340px] overflow-auto bg-black/30 px-4 py-3 font-mono text-[11px] leading-[1.55] text-fg-muted">{e.output}</pre>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
