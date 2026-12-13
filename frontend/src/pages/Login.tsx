import { useQuery } from '@tanstack/react-query'
import { ArrowRight } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Avatar, Button, Input, Spinner, Wordmark } from '@/components/ui'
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
    <div className="grid min-h-full lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      {/* ---------------------------------------------------- about panel */}
      <section className="hidden border-r border-line bg-sidebar lg:block">
        <div className="flex h-full flex-col justify-between px-12 py-10 xl:px-16">
          <Wordmark />

          <div className="max-w-[540px]">
            <p className="text-[12.5px] font-medium text-fg-subtle">Autonomous product &amp; engineering agent</p>
            <h1 className="mt-3 text-[34px] font-semibold leading-[1.12] tracking-[-0.025em] text-fg">
              Takes a vague request and owns it until the person who asked says it&rsquo;s solved.
            </h1>
            <p className="mt-4 max-w-[480px] text-[14.5px] leading-relaxed text-fg-muted">
              It asks what an engineer would ask, checks logs, data and code before guessing, ships a tested fix or a
              signed-off PRD, and keeps following up after that.
            </p>

            <CaseLog />

            <dl className="mt-8 grid grid-cols-3 gap-6 border-t border-line pt-6">
              {PRINCIPLES.map((p) => (
                <div key={p.t}>
                  <dt className="text-[13px] font-semibold text-fg">{p.t}</dt>
                  <dd className="mt-1 text-[12.5px] leading-relaxed text-fg-subtle">{p.d}</dd>
                </div>
              ))}
            </dl>
          </div>

          <p className="text-[12px] text-fg-subtle">Built for the CredResolve AI engineering assignment · runs on Gemini</p>
        </div>
      </section>

      {/* ---------------------------------------------------- sign in */}
      <section className="flex items-center justify-center bg-surface px-6 py-12">
        <div className="w-full max-w-[420px]">
          <div className="mb-8 lg:hidden"><Wordmark /></div>
          <h2 className="text-[20px] font-semibold tracking-[-0.015em]">Sign in as a demo persona</h2>
          <p className="mt-1.5 text-[13.5px] leading-relaxed text-fg-muted">
            Each account has a different role, so you can see the same cases from every side.
          </p>

          <div className="mt-6 overflow-hidden rounded-lg border border-line-strong shadow-[var(--shadow-card)]">
            {(users ?? Array.from({ length: 7 }, () => null)).map((u, i) =>
              u ? (
                <PersonaRow key={u.id} user={u} busy={busy === u.email} onClick={() => signIn(u.email, DEMO_PASSWORD)} />
              ) : (
                <div key={i} className="shimmer h-[56px] border-b border-line last:border-0" />
              ),
            )}
          </div>

          <div className="mt-5">
            {!showForm ? (
              <button onClick={() => setShowForm(true)} className="text-[13px] font-medium text-fg-muted underline decoration-line-strong underline-offset-4 hover:text-fg hover:decoration-fg-subtle">
                Sign in with email and password
              </button>
            ) : (
              <form onSubmit={onSubmit} className="space-y-2.5">
                <Input type="email" placeholder="you@credresolve.dev" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus required aria-label="Email" />
                <Input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} required aria-label="Password" />
                <Button type="submit" className="w-full justify-center" loading={busy === email}>Sign in</Button>
              </form>
            )}
          </div>

          <div className="mt-8 border-t border-line pt-5 text-[12.5px] leading-relaxed text-fg-muted">
            <span className="font-medium text-fg">Reviewing the assignment?</span> Pick any persona, then open{' '}
            <span className="font-medium text-fg">Demo scenarios</span> to run each of the five scenarios with one click.
            Platform Admin can also inject faults. All demo accounts use the password{' '}
            <code className="rounded-[3px] bg-fg/[0.06] px-1 font-mono text-[12px] text-fg">{DEMO_PASSWORD}</code>.
          </div>
        </div>
      </section>
    </div>
  )
}

function PersonaRow({ user, busy, onClick }: { user: User; busy: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      disabled={busy}
      className="group flex w-full items-center gap-3 border-b border-line bg-surface px-3.5 py-2.5 text-left transition-colors last:border-0 hover:bg-surface-2"
    >
      <Avatar name={user.name} color={user.avatar_color} size={30} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className="truncate text-[13.5px] font-medium">{user.name}</span>
          <span className="shrink-0 text-[12px] text-fg-subtle">{ROLE_LABEL[user.role]}</span>
        </div>
        <div className="truncate text-[12px] text-fg-subtle">{ROLE_BLURB[user.role]}</div>
      </div>
      {busy ? <Spinner /> : <ArrowRight className="h-3.5 w-3.5 text-fg-subtle opacity-0 transition-opacity group-hover:opacity-100" />}
    </button>
  )
}

const PRINCIPLES = [
  { t: 'Asks before assuming', d: 'At most two sharp questions, after checking what it can find itself.' },
  { t: 'Proves before fixing', d: 'Hypotheses are tested against logs, SQL and code, with evidence kept.' },
  { t: 'Never writes production', d: 'Every tool call passes a policy engine; every step is audited.' },
]

const LOG = [
  { t: '09:41', who: 'Priya', text: '\u201cThe collection dashboard is showing incorrect numbers.\u201d', quote: true },
  { t: '09:41', who: 'Agent', text: 'Asked which number and which day' },
  { t: '09:43', who: 'Agent', text: 'Compared dashboard API with the ledger: \u20b925,600 gap' },
  { t: '09:46', who: 'Agent', text: 'Root cause: reversals counted, UTC day boundary' },
  { t: '09:52', who: 'Agent', text: 'Fix PR opened, 26 tests passing', ok: true },
]

/** An example case, set as a plain log: what the agent actually does, without decoration. */
function CaseLog() {
  return (
    <figure className="mt-8 overflow-hidden rounded-lg border border-line-strong bg-surface shadow-[var(--shadow-card)]">
      <div className="flex items-center gap-2 border-b border-line px-4 py-2.5 text-[12.5px]">
        <span className="tabular text-fg-subtle">CR-1010</span>
        <span className="truncate font-medium text-fg">Dashboard collected amount doesn&rsquo;t match the ledger</span>
        <span className="ml-auto inline-flex h-5 shrink-0 items-center rounded-[4px] border border-bug/20 bg-bug/[0.07] px-1.5 text-[11.5px] font-medium text-bug">Bug</span>
      </div>
      <ol className="px-4 py-3">
        {LOG.map((l, i) => (
          <li key={i} className="grid grid-cols-[42px_48px_minmax(0,1fr)] items-baseline gap-2 py-1 text-[12.5px]">
            <span className="tabular font-mono text-[11.5px] text-fg-subtle">{l.t}</span>
            <span className={cn('font-medium', l.who === 'Agent' ? 'text-fg' : 'text-fg-muted')}>{l.who}</span>
            <span className={cn('text-fg-muted', l.quote && 'italic', l.ok && 'text-ok')}>{l.text}</span>
          </li>
        ))}
      </ol>
      <figcaption className="border-t border-line px-4 py-2 text-[11.5px] text-fg-subtle">
        Illustrative. The live agent chooses each step itself.
      </figcaption>
    </figure>
  )
}
