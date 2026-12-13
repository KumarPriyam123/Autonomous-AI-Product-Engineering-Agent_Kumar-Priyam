import { AlertTriangle, Loader2, RotateCw } from 'lucide-react'
import { Component, forwardRef, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from 'react'
import { Link } from 'react-router-dom'
import { cn, initials } from '@/lib/utils'

/* ------------------------------------------------------------------ Button */
type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'outline'
type ButtonSize = 'sm' | 'md' | 'lg' | 'icon'

const variants: Record<ButtonVariant, string> = {
  primary:
    'bg-fg text-white shadow-[0_1px_0_0_rgb(255_255_255/0.12)_inset] hover:bg-[#33332f] active:bg-black',
  secondary: 'bg-surface text-fg border border-line-strong shadow-[var(--shadow-card)] hover:bg-surface-2',
  outline: 'bg-surface border border-line-strong text-fg hover:bg-surface-2',
  ghost: 'text-fg-muted hover:text-fg hover:bg-fg/[0.05]',
  danger: 'bg-surface text-danger border border-danger/30 hover:bg-danger/[0.06]',
}
const sizes: Record<ButtonSize, string> = {
  sm: 'h-7 px-2.5 text-[12.5px] gap-1.5 rounded-md',
  md: 'h-8 px-3 text-[13px] gap-1.5 rounded-md',
  lg: 'h-10 px-4 text-[14px] gap-2 rounded-lg',
  icon: 'h-8 w-8 rounded-md justify-center',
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
        'inline-flex select-none items-center whitespace-nowrap font-medium transition-colors duration-100 disabled:pointer-events-none disabled:opacity-50',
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
      className={cn('rounded-lg border border-line bg-surface shadow-[var(--shadow-card)]', className)}
      {...props}
    />
  )
}

export function CardHeader({ title, subtitle, action, icon }: { title: ReactNode; subtitle?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-4 py-3">
      <div className="flex items-start gap-3">
        {icon && <div className="mt-0.5 text-fg-subtle">{icon}</div>}
        <div>
          <h3 className="text-[13.5px] font-semibold text-fg">{title}</h3>
          {subtitle && <p className="mt-0.5 text-[12.5px] text-fg-subtle">{subtitle}</p>}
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
        'h-9 w-full rounded-md border border-line-strong bg-surface px-3 text-[13.5px] text-fg placeholder:text-fg-subtle shadow-[var(--shadow-card)]',
        'transition-colors focus:border-brand focus:outline-none focus:ring-3 focus:ring-brand/12',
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
          'w-full resize-none rounded-lg border border-line-strong bg-surface px-3 py-2.5 text-[14px] leading-relaxed text-fg placeholder:text-fg-subtle',
          'transition-colors focus:border-brand focus:outline-none focus:ring-3 focus:ring-brand/12',
          className,
        )}
        {...props}
      />
    )
  },
)

/* ------------------------------------------------------------------ Badge */
const tones = {
  neutral: 'bg-surface text-fg-muted border-line-strong',
  brand: 'bg-brand/[0.07] text-brand-ink border-brand/20',
  bug: 'bg-bug/[0.07] text-bug border-bug/20',
  feature: 'bg-feature/[0.07] text-feature border-feature/20',
  enhancement: 'bg-enhancement/[0.07] text-enhancement border-enhancement/20',
  config: 'bg-config/[0.07] text-config border-config/20',
  duplicate: 'bg-duplicate/[0.07] text-duplicate border-duplicate/20',
  ok: 'bg-ok/[0.07] text-ok border-ok/20',
  warn: 'bg-warn/[0.07] text-warn border-warn/20',
  danger: 'bg-danger/[0.07] text-danger border-danger/20',
} as const
export type Tone = keyof typeof tones

export function Badge({ tone = 'neutral', className, children, dot }: { tone?: Tone; className?: string; children: ReactNode; dot?: boolean }) {
  return (
    <span
      className={cn(
        'inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-[4px] border px-1.5 text-[11.5px] font-medium',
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
      className={cn('grid shrink-0 place-items-center rounded-full font-medium text-white', className)}
      style={{
        width: size,
        height: size,
        fontSize: size * 0.36,
        letterSpacing: '0.02em',
        background: color ?? '#55554f',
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
      <div className="grid h-full w-full place-items-center rounded-full bg-fg">
        <Logo size={size * 0.62} bare />
      </div>
      {thinking && (
        <span className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 animate-pulse-soft rounded-full border-2 border-bg bg-brand" aria-hidden />
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ Logo */
/** The mark: an open "C" that closes on a settled square. Monochrome by design. */
export function Logo({ size = 28, bare }: { size?: number; bare?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden>
      {!bare && <rect width="32" height="32" rx="7" fill="#1c1c1a" />}
      <path d="M20.5 11a7 7 0 1 0 0 10" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
      <rect x="19.4" y="14.4" width="3.2" height="3.2" rx="0.6" fill="#fff" />
    </svg>
  )
}

export function Wordmark() {
  return (
    <div className="flex items-center gap-2">
      <Logo size={22} />
      <span className="text-[14px] font-semibold tracking-[-0.01em] text-fg">CredResolve</span>
    </div>
  )
}

/* ------------------------------------------------------------------ Misc */
export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-4 w-4 animate-spin text-fg-subtle', className)} />
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-[4px] border border-line-strong bg-surface px-1 font-sans text-[10.5px] font-medium text-fg-subtle">
      {children}
    </kbd>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('shimmer rounded-md bg-fg/[0.04]', className)} />
}

export function EmptyState({ icon, title, body, action }: { icon: ReactNode; title: string; body: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
      <div className="mb-3 text-fg-subtle [&_svg]:h-5 [&_svg]:w-5">{icon}</div>
      <h3 className="text-[14px] font-semibold">{title}</h3>
      <p className="mt-1 max-w-sm text-[13px] leading-relaxed text-fg-subtle">{body}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return <div className="mb-2 text-[12px] font-medium text-fg-subtle">{children}</div>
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
        checked ? 'border-danger bg-danger' : 'border-line-strong bg-surface-3',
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
      <div className="mb-3 text-danger">
        <AlertTriangle className="h-5 w-5" />
      </div>
      <h3 className="text-[14px] font-semibold">{title}</h3>
      <p className="mt-1 max-w-sm text-[13px] leading-relaxed text-fg-subtle">{msg}</p>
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
      <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-fg-muted [&_svg]:text-fg-subtle">
        {icon}
        {label}
      </div>
      <div className="mt-2.5 flex items-baseline gap-2">
        <span className="tabular text-[26px] font-semibold leading-none tracking-[-0.02em] text-fg">{value}</span>
        {tone && (
          <span
            className={cn(
              'h-1.5 w-1.5 -translate-y-1 rounded-full',
              tone === 'warn' && 'bg-warn',
              tone === 'danger' && 'bg-danger',
              tone === 'ok' && 'bg-ok',
              tone === 'brand' && 'bg-brand',
            )}
            aria-hidden
          />
        )}
      </div>
      {sub && <div className="mt-1.5 text-[12px] leading-snug text-fg-subtle">{sub}</div>}
    </>
  )
  const cls = 'block bg-surface px-4 py-3.5'
  return to ? (
    <Link to={to} className={cn(cls, 'transition-colors hover:bg-surface-2')}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  )
}

/** A row of stat tiles sharing one frame and hairline dividers, rather than separate floating cards. */
export function StatGrid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn('grid gap-px overflow-hidden rounded-lg border border-line bg-line shadow-[var(--shadow-card)]', className)}>
      {children}
    </div>
  )
}
