import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowRight, PlayCircle, Bug, CheckCircle2, Database, FileSearch, FileText, GitPullRequest, KeyRound, ScrollText, ShieldCheck, Sparkles } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Avatar, Button, Input, Wordmark } from '@/components/ui'
import { api, type User } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, ROLE_LABEL } from '@/lib/utils'

const ROLE_BLURB: Record<string, string> = {
  requester: 'Raises issues in plain language and confirms fixes',
  pm: 'Shapes PRDs, resolves conflicting asks, overrides labels',
  engineer: 'Reviews fix PRs, owns escalations and tickets',
  approver: 'Signs off PRDs and business trade-offs',
  compliance: 'Owns regulatory rules such as calling hours',
  admin: 'Runs evals, injects faults, audits everything',
}

const DEMO_PASSWORD = 'demo1234'

export default function Login() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const { data: users } = useQuery({ queryKey: ['demo-users'], queryFn: api.demoUsers })
  const [busy, setBusy] = useState<string | null>(null)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showForm, setShowForm] = useState(false)

  async function signIn(e: string, p: string) {
    setBusy(e)
    try {
      await login(e, p)
      navigate('/home')
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setBusy(null)
    }
  }

  function onSubmit(ev: FormEvent) {
    ev.preventDefault()
    void signIn(email, password)
  }

  return (
    <div className="relative grid min-h-full lg:grid-cols-[1.1fr_1fr]">
      {/* ---------------------------------------------------- brand panel */}
      <section className="relative hidden overflow-hidden border-r border-line lg:block">
        <div className="bg-grid absolute inset-0 [mask-image:radial-gradient(ellipse_at_30%_40%,black,transparent_75%)]" />
        <div className="absolute -left-40 -top-40 h-[520px] w-[520px] rounded-full bg-brand/20 blur-[120px]" />
        <div className="absolute -bottom-48 right-0 h-[420px] w-[420px] rounded-full bg-brand-2/10 blur-[120px]" />

        <div className="relative flex h-full flex-col justify-between p-12">
          <Wordmark />

          <div className="max-w-xl">
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
              <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-brand/25 bg-brand/10 px-3 py-1 text-[12px] font-medium text-brand-ink">
                <Sparkles className="h-3.5 w-3.5" /> Autonomous product & engineering agent
              </div>
              <h1 className="text-[44px] font-semibold leading-[1.05] tracking-[-0.03em]">
                Vague requests in.
                <br />
                <span className="text-gradient">Resolved work out.</span>
              </h1>
              <p className="mt-5 max-w-md text-[15.5px] leading-relaxed text-fg-muted">
                CredResolve asks the questions an engineer would, investigates logs, data and code, ships a tested
                fix or a signed-off PRD, and stays on the case until the requester says it is solved.
              </p>
            </motion.div>

            <PipelineVisual />
          </div>

          <div className="flex items-center gap-6 text-[12.5px] text-fg-subtle">
            <span className="flex items-center gap-1.5"><ShieldCheck className="h-3.5 w-3.5" /> No production writes, ever</span>
            <span className="flex items-center gap-1.5"><ScrollText className="h-3.5 w-3.5" /> Every decision audited</span>
          </div>
        </div>
      </section>

      {/* ---------------------------------------------------- sign in */}
      <section className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-[440px]">
          <div className="mb-8 lg:hidden"><Wordmark /></div>
          <h2 className="text-[26px] font-semibold tracking-tight">Choose a persona</h2>
          <p className="mt-1.5 text-[14px] text-fg-muted">
            Each demo account has a different role, so you can see the platform from every side.
          </p>

          <div className="mt-7 space-y-2">
            {(users ?? Array.from({ length: 7 }, () => null)).map((u, i) =>
              u ? (
                <PersonaRow key={u.id} user={u} busy={busy === u.email} onClick={() => signIn(u.email, DEMO_PASSWORD)} index={i} />
              ) : (
                <div key={i} className="shimmer h-[62px] rounded-xl border border-line bg-surface" />
              ),
            )}
          </div>

          <div className="mt-6">
            {!showForm ? (
              <button onClick={() => setShowForm(true)} className="flex items-center gap-2 text-[13px] text-fg-subtle hover:text-fg-muted">
                <KeyRound className="h-3.5 w-3.5" /> Sign in with email instead
              </button>
            ) : (
              <form onSubmit={onSubmit} className="space-y-3 rounded-2xl border border-line bg-surface p-4">
                <Input type="email" placeholder="you@credresolve.dev" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus required />
                <Input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} required />
                <Button type="submit" className="w-full" loading={busy === email}>Sign in</Button>
              </form>
            )}
          </div>
          <div className="mt-8 flex items-start gap-2.5 rounded-xl border border-brand/20 bg-brand/[0.06] px-3.5 py-3 text-[12.5px] leading-relaxed text-fg-muted">
            <PlayCircle className="mt-0.5 h-4 w-4 shrink-0 text-brand-ink" />
            <span>
              <span className="font-medium text-fg">Reviewing?</span> Pick any persona, then open <span className="font-medium text-fg">Demo scenarios</span> to run each of the five scenarios with one click. Platform Admin can also inject faults.
            </span>
          </div>
          <p className="mt-4 text-[12px] text-fg-subtle">Demo accounts share the password <code className="font-mono text-fg-muted">{DEMO_PASSWORD}</code>.</p>
        </div>
      </section>
    </div>
  )
}

function PersonaRow({ user, busy, onClick, index }: { user: User; busy: boolean; onClick: () => void; index: number }) {
  return (
    <motion.button
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.03 * index, duration: 0.3 }}
      onClick={onClick}
      disabled={busy}
      className={cn(
        'group flex w-full items-center gap-3.5 rounded-xl border border-line bg-surface px-3.5 py-3 text-left transition-all',
        'hover:border-brand/40 hover:bg-surface-2 hover:shadow-[var(--shadow-glow)]',
      )}
    >
      <Avatar name={user.name} color={user.avatar_color} size={36} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[14px] font-medium">{user.name}</span>
          <span className="rounded-md bg-white/[0.06] px-1.5 py-px text-[10.5px] font-medium uppercase tracking-wide text-fg-muted">
            {ROLE_LABEL[user.role]}
          </span>
        </div>
        <div className="truncate text-[12.5px] text-fg-subtle">{user.title} · {ROLE_BLURB[user.role]}</div>
      </div>
      <ArrowRight className={cn('h-4 w-4 text-fg-subtle transition-transform group-hover:translate-x-0.5 group-hover:text-brand-ink', busy && 'animate-pulse')} />
    </motion.button>
  )
}

const STEPS = [
  { icon: FileSearch, label: 'Asked which number and which day', tone: 'text-brand-ink' },
  { icon: Database, label: 'Compared dashboard API with the ledger: ₹25,600 gap', tone: 'text-enhancement' },
  { icon: Bug, label: 'Root cause: reversals counted, UTC day boundary', tone: 'text-bug' },
  { icon: GitPullRequest, label: 'Fix PR opened · 26 tests passing', tone: 'text-ok' },
]

function PipelineVisual() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.2, duration: 0.6 }}
      className="glass mt-10 rounded-2xl border border-line-strong p-5 shadow-[var(--shadow-card)]"
    >
      <div className="flex items-center gap-3 border-b border-line pb-4">
        <Avatar name="Priya Sharma" color="#f97316" size={28} />
        <p className="text-[13.5px] text-fg">"The collection dashboard is showing incorrect numbers."</p>
      </div>
      <ol className="mt-4 space-y-3">
        {STEPS.map((s, i) => (
          <motion.li
            key={s.label}
            initial={{ opacity: 0, x: -6 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ delay: 0.5 + i * 0.35, duration: 0.35 }}
            className="flex items-center gap-3 text-[13px]"
          >
            <div className="grid h-7 w-7 place-items-center rounded-lg border border-line bg-surface-2">
              <s.icon className={cn('h-3.5 w-3.5', s.tone)} />
            </div>
            <span className="text-fg-muted">{s.label}</span>
            {i === STEPS.length - 1 && <CheckCircle2 className="ml-auto h-4 w-4 text-ok" />}
          </motion.li>
        ))}
      </ol>
      <div className="mt-4 flex items-center gap-2 border-t border-line pt-4 text-[12px] text-fg-subtle">
        <FileText className="h-3.5 w-3.5" /> Illustrative flow · the live agent decides each step itself
      </div>
    </motion.div>
  )
}
