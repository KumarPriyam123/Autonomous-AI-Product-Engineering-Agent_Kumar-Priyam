import { AlertTriangle, Loader2, RotateCw } from 'lucide-react'
import { Component, forwardRef, useId, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from 'react'
import { Link } from 'react-router-dom'
import { cn, initials } from '@/lib/utils'

/* ------------------------------------------------------------------ Button */
type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'outline'
type ButtonSize = 'sm' | 'md' | 'lg' | 'icon'

const variants: Record<ButtonVariant, string> = {
  primary:
    'bg-gradient-to-b from-[#9d90ff] to-[#7a68ff] text-white shadow-[0_1px_0_0_rgb(255_255_255/0.25)_inset,0_8px_24px_-8px_rgb(139_123_255/0.6)] hover:brightness-110 active:brightness-95',
  secondary: 'bg-surface-3 text-fg border border-line-strong hover:bg-[#23232e]',
  outline: 'border border-line-strong text-fg hover:bg-white/[0.04]',
  ghost: 'text-fg-muted hover:text-fg hover:bg-white/[0.05]',
  danger: 'bg-danger/15 text-danger border border-danger/25 hover:bg-danger/25',
}
const sizes: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 text-[13px] gap-1.5 rounded-lg',
  md: 'h-9 px-4 text-sm gap-2 rounded-[10px]',
  lg: 'h-11 px-5 text-[15px] gap-2 rounded-xl',
  icon: 'h-9 w-9 rounded-[10px] justify-center',
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  loading?: boolean
  icon?: ReactNode
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant = 'primary', size = 'md', loading, icon, children, disabled, ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      disabled={disabled || loading}
      className={cn(
        'inline-flex select-none items-center font-medium transition-all duration-150 disabled:pointer-events-none disabled:opacity-50',
        variants[variant],
        sizes[size],
        className,
      )}
      {...props}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : icon}
      {children}
    </button>
  )
})

/* ------------------------------------------------------------------ Card */
export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn('rounded-2xl border border-line bg-surface shadow-[var(--shadow-card)]', className)}
      {...props}
    />
  )
}

export function CardHeader({ title, subtitle, action, icon }: { title: ReactNode; subtitle?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
      <div className="flex items-start gap-3">
        {icon && <div className="mt-0.5 text-fg-subtle">{icon}</div>}
        <div>
          <h3 className="text-[14px] font-semibold tracking-tight text-fg">{title}</h3>
          {subtitle && <p className="mt-0.5 text-[13px] text-fg-subtle">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

/* ------------------------------------------------------------------ Inputs */
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input(
  { className, ...props },
  ref,
) {
  return (
    <input
      ref={ref}
      className={cn(
        'h-10 w-full rounded-[10px] border border-line-strong bg-surface-2 px-3 text-sm text-fg placeholder:text-fg-subtle',
        'transition-colors focus:border-brand/60 focus:bg-surface-3 focus:outline-none focus:ring-4 focus:ring-brand/15',
        className,
      )}
      {...props}
    />
  )
})

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(
  function Textarea({ className, ...props }, ref) {
    return (
      <textarea
        ref={ref}
        className={cn(
          'w-full resize-none rounded-xl border border-line-strong bg-surface-2 px-3.5 py-3 text-[14.5px] leading-relaxed text-fg placeholder:text-fg-subtle',
          'transition-colors focus:border-brand/60 focus:outline-none focus:ring-4 focus:ring-brand/15',
          className,
        )}
        {...props}
      />
    )
  },
)

/* ------------------------------------------------------------------ Badge */
const tones = {
  neutral: 'bg-white/[0.06] text-fg-muted border-white/[0.08]',
  brand: 'bg-brand/12 text-brand-ink border-brand/25',
  bug: 'bg-bug/10 text-bug border-bug/25',
  feature: 'bg-feature/10 text-feature border-feature/25',
  enhancement: 'bg-enhancement/10 text-enhancement border-enhancement/25',
  config: 'bg-config/10 text-config border-config/25',
  duplicate: 'bg-duplicate/10 text-duplicate border-duplicate/25',
  ok: 'bg-ok/10 text-ok border-ok/25',
  warn: 'bg-warn/10 text-warn border-warn/25',
  danger: 'bg-danger/10 text-danger border-danger/25',
} as const
export type Tone = keyof typeof tones

export function Badge({ tone = 'neutral', className, children, dot }: { tone?: Tone; className?: string; children: ReactNode; dot?: boolean }) {
  return (
    <span
      className={cn(
        'inline-flex h-[22px] items-center gap-1.5 whitespace-nowrap rounded-full border px-2 text-[11.5px] font-medium',
        tones[tone],
        className,
      )}
    >
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  )
}

export function typeTone(type: string): Tone {
  return (['bug', 'feature', 'enhancement', 'config', 'duplicate'] as const).includes(type as never)
    ? (type as Tone)
    : 'neutral'
}

export function stageTone(stage: string): Tone {
  if (['resolved', 'closed'].includes(stage)) return 'ok'
  if (stage === 'escalated') return 'danger'
  if (stage === 'awaiting_approval') return 'warn'
  return 'brand'
}

/* ------------------------------------------------------------------ Avatar */
export function Avatar({ name, color, size = 32, className }: { name: string; color?: string; size?: number; className?: string }) {
  return (
    <div
      className={cn('grid shrink-0 place-items-center rounded-full font-semibold text-white ring-1 ring-white/10', className)}
      style={{
        width: size,
        height: size,
        fontSize: size * 0.38,
        background: `linear-gradient(135deg, ${color ?? '#6366f1'}, ${color ?? '#6366f1'}99)`,
      }}
      aria-hidden
    >
      {initials(name)}
    </div>
  )
}

export function AgentAvatar({ size = 32, thinking }: { size?: number; thinking?: boolean }) {
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      {thinking && <div className="absolute -inset-1 animate-pulse-soft rounded-full bg-brand/30 blur-md" />}
      <div className="relative grid h-full w-full place-items-center rounded-full bg-[#14141c] ring-1 ring-brand/40">
        <Logo size={size * 0.62} />
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ Logo */
export function Logo({ size = 28 }: { size?: number }) {
  // Unique gradient id per instance: a shared id breaks when the first copy sits in a hidden element.
  const id = `cr-g-${useId().replace(/:/g, '')}`
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#a99dff" />
          <stop offset="1" stopColor="#2dd4bf" />
        </linearGradient>
      </defs>
      <path d="M22 9.5a9 9 0 1 0 0 13" stroke={`url(#${id})`} strokeWidth="3.4" strokeLinecap="round" />
      <circle cx="22.6" cy="16" r="2.6" fill={`url(#${id})`} />
    </svg>
  )
}

export function Wordmark() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="grid h-8 w-8 place-items-center rounded-[10px] bg-[#111117] ring-1 ring-white/10">
        <Logo size={20} />
      </div>
      <span className="text-[15px] font-semibold tracking-tight">
        Cred<span className="text-gradient">Resolve</span>
      </span>
    </div>
  )
}

/* ------------------------------------------------------------------ Misc */
export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-4 w-4 animate-spin text-fg-subtle', className)} />
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded-md border border-line-strong bg-surface-3 px-1.5 font-mono text-[10.5px] text-fg-muted">
      {children}
    </kbd>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('shimmer rounded-lg bg-white/[0.04]', className)} />
}

export function EmptyState({ icon, title, body, action }: { icon: ReactNode; title: string; body: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
      <div className="mb-4 grid h-12 w-12 place-items-center rounded-2xl border border-line bg-surface-2 text-fg-muted">{icon}</div>
      <h3 className="text-[15px] font-semibold">{title}</h3>
      <p className="mt-1.5 max-w-sm text-[13.5px] leading-relaxed text-fg-subtle">{body}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return <div className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">{children}</div>
}

export function Switch({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative h-5 w-9 shrink-0 rounded-full border transition-colors disabled:opacity-50',
        checked ? 'border-danger/40 bg-danger/70' : 'border-line-strong bg-surface-3',
      )}
    >
      <span
        className={cn(
          'absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white shadow transition-all',
          checked ? 'left-[18px]' : 'left-0.5',
        )}
      />
    </button>
  )
}

/* ------------------------------------------------------------------ Errors */
export function ErrorState({ error, onRetry, compact }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  const msg = error instanceof Error ? error.message : 'Something went wrong.'
  const status = (error as { status?: number } | null)?.status
  const title = status === 403 ? 'You don’t have access to this' : status === 404 ? 'Not found' : 'Couldn’t load this'
  return (
    <div role="alert" className={cn('flex flex-col items-center justify-center px-6 text-center', compact ? 'py-6' : 'py-16')}>
      <div className="mb-4 grid h-12 w-12 place-items-center rounded-2xl border border-danger/25 bg-danger/10 text-danger">
        <AlertTriangle className="h-5 w-5" />
      </div>
      <h3 className="text-[15px] font-semibold">{title}</h3>
      <p className="mt-1.5 max-w-sm text-[13.5px] leading-relaxed text-fg-subtle">{msg}</p>
      {onRetry && status !== 403 && status !== 404 && (
        <Button variant="outline" size="sm" className="mt-5" icon={<RotateCw className="h-3.5 w-3.5" />} onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}

/** Last line of defence: a render error shows a calm card instead of a blank page. Key it by route to reset. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  render() {
    if (this.state.error)
      return (
        <div className="grid h-full place-items-center">
          <ErrorState error={new Error('This screen hit an unexpected error. Your data is safe; reload to continue.')} onRetry={() => window.location.reload()} />
        </div>
      )
    return this.props.children
  }
}

/* ------------------------------------------------------------------ Tiles */
export function StatTile({ icon, label, value, sub, tone, to }: { icon?: ReactNode; label: string; value: ReactNode; sub?: ReactNode; tone?: 'warn' | 'danger' | 'ok' | 'brand'; to?: string }) {
  const body = (
    <>
      <div className="flex items-center gap-1.5 text-[12px] text-fg-subtle">
        {icon}
        {label}
      </div>
      <div
        className={cn(
          'mt-2 font-mono text-[26px] font-semibold leading-none tracking-tight',
          tone === 'warn' && 'text-warn',
          tone === 'danger' && 'text-danger',
          tone === 'ok' && 'text-ok',
          tone === 'brand' && 'text-brand-ink',
        )}
      >
        {value}
      </div>
      {sub && <div className="mt-2 text-[12px] leading-snug text-fg-subtle">{sub}</div>}
    </>
  )
  const cls = 'block rounded-2xl border border-line bg-surface p-4 shadow-[var(--shadow-card)]'
  return to ? (
    <Link to={to} className={cn(cls, 'transition-colors hover:border-line-strong hover:bg-surface-2')}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  )
}
