import { Check, Hand, Hourglass } from 'lucide-react'
import { motion } from 'framer-motion'
import { railState } from '@/lib/stages'
import { cn } from '@/lib/utils'

/**
 * Where the case is on its path (which depends on its type), and whether it is paused
 * waiting for a human. Compact enough to sit under the case header.
 */
export function StageRail({ type, stage, stageBefore, busy, className }: { type: string; stage: string; stageBefore?: string | null; busy?: boolean; className?: string }) {
  const { steps, current, waiting, done } = railState(type, stage, stageBefore)
  const label = `Progress: step ${current + 1} of ${steps.length}, ${steps[current]?.label}${waiting === 'approval' ? ', waiting for sign-off' : waiting === 'human' ? ', with a human' : ''}`
  return (
    <ol className={cn('flex items-center gap-1 overflow-x-auto', className)} aria-label={label}>
      {steps.map((s, i) => {
        const past = done || i < current
        const now = !done && i === current
        return (
          <li key={s.key} className="flex shrink-0 items-center gap-1" aria-current={now ? 'step' : undefined}>
            {i > 0 && (
              <span className="relative h-px w-5 overflow-hidden bg-line-strong sm:w-8" aria-hidden>
                {(past || now) && <motion.span className="absolute inset-0 bg-fg/45" initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} style={{ transformOrigin: 'left' }} transition={{ duration: 0.4, delay: i * 0.04 }} />}
              </span>
            )}
            <span
              className={cn(
                'flex h-6 items-center gap-1.5 rounded-md border pl-1.5 pr-2 text-[12px] font-medium transition-colors',
                past && 'border-transparent text-fg-muted',
                now && !waiting && 'border-line-strong bg-surface text-fg shadow-[var(--shadow-card)]',
                now && waiting === 'approval' && 'border-warn/30 bg-warn/[0.07] text-warn',
                now && waiting === 'human' && 'border-danger/30 bg-danger/[0.07] text-danger',
                !past && !now && 'border-transparent text-fg-subtle',
              )}
            >
              <span
                className={cn(
                  'grid h-4 w-4 place-items-center rounded-full text-[9.5px] font-semibold',
                  past ? 'text-ok' : now ? (waiting === 'approval' ? 'bg-warn text-white' : waiting === 'human' ? 'bg-danger text-white' : 'bg-brand text-white') : 'border border-line-strong',
                )}
                aria-hidden
              >
                {past ? (
                  <Check className="h-2.5 w-2.5" strokeWidth={3} />
                ) : now && waiting === 'approval' ? (
                  <Hourglass className="h-2.5 w-2.5" />
                ) : now && waiting === 'human' ? (
                  <Hand className="h-2.5 w-2.5" />
                ) : now && busy ? (
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-white" />
                ) : (
                  <span className={cn(now && 'text-current')}>{i + 1}</span>
                )}
              </span>
              {s.label}
              {now && waiting === 'approval' && <span className="font-normal opacity-80">· waiting</span>}
              {now && waiting === 'human' && <span className="font-normal opacity-80">· with a human</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

/** A compact progress bar for lists: one segment per step on the case's path. */
export function MiniRail({ type, stage, className }: { type: string; stage: string; className?: string }) {
  if (stage === 'escalated')
    return (
      <div className={cn('flex items-center gap-1.5 text-[12px] font-medium text-danger', className)}>
        <Hand className="h-3.5 w-3.5" /> Paused, with a human
      </div>
    )
  const r = railState(type, stage)
  return (
    <div className={cn('flex items-center gap-[3px]', className)} role="img" aria-label={`Step ${r.current + 1} of ${r.steps.length}: ${r.steps[r.current]?.label}`}>
      {r.steps.map((s, i) => (
        <span
          key={s.key}
          title={s.label}
          className={cn(
            'h-[5px] flex-1 rounded-[2px]',
            r.done
              ? 'bg-ok/70'
              : i < r.current
              ? 'bg-fg/45'
              : i === r.current
                ? r.waiting
                  ? 'bg-warn'
                  : 'bg-brand'
                : 'bg-fg/[0.08]',
          )}
        />
      ))}
    </div>
  )
}
