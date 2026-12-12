import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowRight, Check, Cpu, Eye, FlaskConical, Info, Play, PlayCircle, Radio, Sparkles, Zap } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { PageHeader } from '@/components/AppShell'
import { Avatar, Badge, Button, Card, ErrorState, Skeleton, stageTone, typeTone } from '@/components/ui'
import { api, type DemoScenario } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, STAGE_LABEL, timeAgo, TYPE_LABEL } from '@/lib/utils'

type Mode = 'live' | 'replay'

export default function Demo() {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['demo'], queryFn: api.demoScenarios, refetchInterval: 4000 })
  const [picked, setPicked] = useState<Mode | null>(null)
  const mode: Mode = picked ?? (data?.live_available ? 'live' : 'replay')

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title={<span className="flex items-center gap-2.5">Demo scenarios <Badge tone="brand"><Sparkles className="h-3 w-3" /> one click each</Badge></span>}
        subtitle="The five situations from the brief. Start one and you land in its case, where the agent works live in front of you."
        actions={data && <ModeSwitch mode={mode} onChange={setPicked} liveAvailable={data.live_available} />}
      />
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
        {error && !data ? (
          <ErrorState error={error} onRetry={() => refetch()} />
        ) : isLoading || !data ? (
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2 2xl:grid-cols-3">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-[320px]" />)}</div>
        ) : (
          <div className="space-y-5">
            <ModeNote mode={mode} live={data.live_available} pace={data.replay_pace_s} />
            <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2 2xl:grid-cols-3">
              {data.scenarios.map((s, i) => (
                <motion.div key={s.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05 }}>
                  <ScenarioCard s={s} mode={mode} />
                </motion.div>
              ))}
              <LiveSessionCard />
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

function ModeSwitch({ mode, onChange, liveAvailable }: { mode: Mode; onChange: (m: Mode) => void; liveAvailable: boolean }) {
  return (
    <div className="flex rounded-[10px] border border-line bg-surface p-0.5" role="radiogroup" aria-label="How to run">
      {([
        ['live', 'Live with Gemini', Radio],
        ['replay', 'Scripted replay', PlayCircle],
      ] as const).map(([k, label, Icon]) => (
        <button
          key={k}
          role="radio"
          aria-checked={mode === k}
          disabled={k === 'live' && !liveAvailable}
          title={k === 'live' && !liveAvailable ? 'Set GEMINI_API_KEY on the server to run live' : undefined}
          onClick={() => onChange(k)}
          className={cn(
            'flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12.5px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40',
            mode === k ? 'bg-white/[0.08] text-fg' : 'text-fg-subtle hover:text-fg-muted',
          )}
        >
          <Icon className="h-3.5 w-3.5" /> {label}
        </button>
      ))}
    </div>
  )
}

function ModeNote({ mode, live, pace }: { mode: Mode; live: boolean; pace: number }) {
  return (
    <div className={cn('flex items-start gap-3 rounded-2xl border px-4 py-3 text-[13px] leading-relaxed', mode === 'live' ? 'border-ok/25 bg-ok/[0.05]' : 'border-brand/20 bg-brand/[0.05]')}>
      {mode === 'live' ? <Cpu className="mt-0.5 h-4 w-4 shrink-0 text-ok" /> : <Info className="mt-0.5 h-4 w-4 shrink-0 text-brand-ink" />}
      <p className="text-fg-muted">
        {mode === 'live' ? (
          <><span className="font-medium text-fg">Live:</span> the case is opened as the scenario's requester and Gemini drives the agent. Answers and outcomes can differ from run to run; reply in the chat as the requester would.</>
        ) : (
          <><span className="font-medium text-fg">Scripted replay:</span> the real agent loop, policy engine, tools and sandbox run end to end; only the model's decisions are pre-written, one every ~{pace.toFixed(1)} s so you can follow along.{' '}
            {!live && 'Live runs unlock when GEMINI_API_KEY is set on the server.'} Replays are for showing the product, never for eval results.</>
        )}
      </p>
    </div>
  )
}

function ScenarioCard({ s, mode }: { s: DemoScenario; mode: Mode }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const start = useMutation({
    mutationFn: () => api.startDemo(s.id, mode),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['demo'] })
      qc.invalidateQueries({ queryKey: ['cases'] })
      if (r.already_played) toast('Scenario 4 has already played on CR-1004', { description: 'Opening the case so you can walk through it.' })
      else toast.success(`Scenario ${s.number} started`, { description: mode === 'live' ? 'Gemini is on it.' : 'Watch the agent work step by step.' })
      navigate(`/cases/${r.case_id}`)
    },
    onError: (e) => toast.error((e as Error).message),
  })
  const latest = s.latest
  return (
    <Card className="group flex h-full flex-col transition-colors hover:border-line-strong">
      <div className="flex items-start gap-3 px-5 pt-5">
        <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-line-strong bg-surface-2 font-mono text-[15px] font-semibold">
          <span className="text-gradient">{s.number}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">
            Scenario {s.number}
            <Badge tone={typeTone(s.kind)} className="normal-case tracking-normal">{TYPE_LABEL[s.kind]}</Badge>
          </div>
          <h3 className="mt-1 text-[15.5px] font-semibold leading-snug tracking-tight">{s.title}</h3>
        </div>
      </div>

      {s.requester && (
        <figure className="mx-5 mt-4 rounded-xl border border-line bg-surface-2/60 p-3">
          <blockquote className="text-[13px] leading-relaxed text-fg">“{s.message}”</blockquote>
          <figcaption className="mt-2.5 flex items-center gap-2 text-[12px] text-fg-subtle">
            <Avatar name={s.requester.name} color={s.requester.avatar_color} size={18} />
            <span className="text-fg-muted">{s.requester.name}</span> · {s.requester.title}
          </figcaption>
        </figure>
      )}

      <ul className="mx-5 mt-4 flex-1 space-y-1.5">
        {s.proves.map((p) => (
          <li key={p} className="flex items-start gap-2 text-[12.5px] leading-snug text-fg-muted">
            <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" /> {p}
          </li>
        ))}
      </ul>

      <div className="mt-5 flex items-center justify-between gap-3 border-t border-line px-5 py-3.5">
        {latest ? (
          <Link to={`/cases/${latest.case_id}`} className="flex min-w-0 items-center gap-2 text-[12px] text-fg-subtle hover:text-fg">
            {latest.agent_busy || s.running ? <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-brand" /> : <Eye className="h-3.5 w-3.5 shrink-0" />}
            <span className="font-mono text-fg-muted">{latest.case_key}</span>
            <Badge tone={stageTone(latest.stage)} dot>{STAGE_LABEL[latest.stage] ?? latest.stage}</Badge>
            <span className="hidden truncate sm:inline">{timeAgo(latest.started_at)}</span>
          </Link>
        ) : (
          <span className="text-[12px] text-fg-subtle">Not run yet</span>
        )}
        <Button size="sm" onClick={() => start.mutate()} loading={start.isPending} disabled={s.running} icon={<Play className="h-3.5 w-3.5" />}>
          {s.running ? 'Playing…' : latest ? 'Run again' : 'Run'}
        </Button>
      </div>
    </Card>
  )
}

function LiveSessionCard() {
  const { can } = useAuth()
  return (
    <Card className="flex h-full flex-col border-dashed bg-transparent p-5">
      <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle"><FlaskConical className="h-3.5 w-3.5" /> Live evaluation</div>
      <h3 className="mt-2 text-[15.5px] font-semibold tracking-tight">Push it off the happy path</h3>
      <ul className="mt-3 flex-1 space-y-2.5 text-[12.5px] leading-snug text-fg-muted">
        <li className="flex gap-2"><Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" /> Break a tool, slow the model or fail tests on purpose in the Control room, then start a scenario.</li>
        <li className="flex gap-2"><Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" /> Contradict an agreed requirement in a product case and watch it raise a conflict instead of overwriting.</li>
        <li className="flex gap-2"><Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" /> Say “not solved” on a fixed case: it reopens with your reason as a new fact.</li>
      </ul>
      {can('faults.manage') ? (
        <Link to="/control" className="mt-4 inline-flex items-center gap-1 text-[12.5px] font-medium text-brand-ink hover:underline">Open the Control room <ArrowRight className="h-3.5 w-3.5" /></Link>
      ) : (
        <p className="mt-4 text-[12px] text-fg-subtle">Fault injection needs the Platform Admin persona.</p>
      )}
    </Card>
  )
}
