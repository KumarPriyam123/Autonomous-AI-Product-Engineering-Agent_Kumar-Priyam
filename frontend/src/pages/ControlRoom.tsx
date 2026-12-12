import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlarmClock, Cpu, Fingerprint, GitPullRequest, Play, ShieldAlert, ShieldCheck, ShieldX, Zap } from 'lucide-react'
import { FollowupRow } from '@/components/ownership'
import { toast } from 'sonner'
import { PageHeader } from '@/components/AppShell'
import { Badge, Button, Card, CardHeader, Switch } from '@/components/ui'
import { api } from '@/lib/api'

export default function ControlRoom() {
  const qc = useQueryClient()
  const { data: faults } = useQuery({ queryKey: ['faults'], queryFn: api.faults })
  const { data: platform } = useQuery({ queryKey: ['platform'], queryFn: api.platform })
  const verify = useMutation({ mutationFn: api.verifyAudit })
  const toggle = useMutation({
    mutationFn: ({ name, enabled }: { name: string; enabled: boolean }) => api.setFault(name, enabled),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ['faults'] })
      toast(v.enabled ? 'Fault injected' : 'Fault cleared', { description: v.name })
    },
    onError: (e) => toast.error((e as Error).message),
  })
  const active = faults?.filter((f) => f.enabled).length ?? 0
  const { data: fus } = useQuery({ queryKey: ['followups-all'], queryFn: () => api.followups('pending'), refetchInterval: 15000 })
  const run = useMutation({
    mutationFn: api.runFollowups,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['followups-all'] })
      toast.success(`Follow-ups run: ${r.acted} sent, ${r.settled} settled, ${r.lapsed} handed to a human${r.errors ? `, ${r.errors} failed (will retry)` : ''}`)
    },
    onError: (e) => toast.error((e as Error).message),
  })

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Control room" subtitle="Break things on purpose, check the audit chain, and see how the agent is configured." />
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
          <Card>
            <CardHeader
              icon={<Zap className="h-4 w-4" />}
              title="Fault injection"
              subtitle="Each switch makes a dependency fail so you can watch the agent retry, change approach or escalate."
              action={active > 0 ? <Badge tone="danger" dot>{active} active</Badge> : <Badge tone="ok" dot>All healthy</Badge>}
            />
            <div className="divide-y divide-line">
              {faults?.map((f) => (
                <div key={f.name} className="flex items-center gap-4 px-5 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="text-[13.5px] font-medium">{f.label}</div>
                    <div className="font-mono text-[11.5px] text-fg-subtle">{f.name}</div>
                  </div>
                  <Badge>{f.group}</Badge>
                  <Switch checked={f.enabled} label={f.label || f.name} onChange={(v) => toggle.mutate({ name: f.name, enabled: v })} />
                </div>
              ))}
            </div>
          </Card>

          <div className="space-y-4">
            <Card>
              <CardHeader
                icon={<AlarmClock className="h-4 w-4" />}
                title="Follow-up scheduler"
                subtitle="Runs every 30 s with exponential backoff. Fire everything now to demo chasing without waiting hours."
                action={<Button size="sm" variant="secondary" className="shrink-0 whitespace-nowrap" loading={run.isPending} onClick={() => run.mutate()} icon={<Play className="h-3.5 w-3.5" />}>Run now</Button>}
              />
              <div className="max-h-[280px] space-y-1.5 overflow-y-auto px-5 pb-4">
                {fus?.length ? fus.map((f) => <FollowupRow key={f.id} f={f} showCase />) : <div className="text-[13px] text-fg-subtle">Nothing pending.</div>}
              </div>
            </Card>
            <Card>
              <CardHeader icon={<Fingerprint className="h-4 w-4" />} title="Audit chain" subtitle="Recomputes every hash from the first entry." />
              <div className="flex items-center justify-between gap-4 px-5 py-4">
                {verify.data ? (
                  verify.data.ok ? (
                    <div className="flex items-center gap-2 text-[13.5px] text-ok"><ShieldCheck className="h-4 w-4" /> Intact · {verify.data.checked} entries verified</div>
                  ) : (
                    <div className="flex items-center gap-2 text-[13.5px] text-danger"><ShieldX className="h-4 w-4" /> Broken at entry #{verify.data.broken_at}</div>
                  )
                ) : (
                  <div className="text-[13px] text-fg-subtle">Not checked in this session.</div>
                )}
                <Button variant="secondary" size="sm" loading={verify.isPending} onClick={() => verify.mutate()}>Verify now</Button>
              </div>
            </Card>

            <Card>
              <CardHeader icon={<Cpu className="h-4 w-4" />} title="Agent configuration" />
              <dl className="divide-y divide-line text-[13px]">
                {platform && (
                  <>
                    <Row k="Agent model" v={platform.models.agent} />
                    <Row k="Strong model" v={platform.models.strong} />
                    <Row k="Cheap model" v={platform.models.cheap} />
                    <Row k="Gemini key" v={platform.llm_configured ? 'configured' : 'missing'} tone={platform.llm_configured ? 'ok' : 'warn'} />
                    <Row k="GitHub PRs" v={platform.github_configured ? 'configured' : 'local branches only'} tone={platform.github_configured ? 'ok' : 'warn'} icon={<GitPullRequest className="h-3.5 w-3.5" />} />
                    {Object.entries(platform.budgets).map(([k, v]) => <Row key={k} k={k.replaceAll('_', ' ')} v={String(v)} />)}
                  </>
                )}
              </dl>
            </Card>

            <div className="flex items-start gap-3 rounded-2xl border border-warn/20 bg-warn/[0.06] p-4 text-[12.5px] leading-relaxed text-fg-muted">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
              The agent has no tool that writes to production. Fixes land only as pull requests, and merging is always a human action.
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function Row({ k, v, tone, icon }: { k: string; v: string; tone?: 'ok' | 'warn'; icon?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between px-5 py-2.5">
      <dt className="capitalize text-fg-subtle">{k}</dt>
      <dd className={tone === 'ok' ? 'flex items-center gap-1.5 text-ok' : tone === 'warn' ? 'flex items-center gap-1.5 text-warn' : 'font-mono text-fg'}>
        {icon}
        {v}
      </dd>
    </div>
  )
}
