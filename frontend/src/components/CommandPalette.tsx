import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { CornerDownLeft, FileText, Plus, Search, type LucideIcon } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, STAGE_LABEL } from '@/lib/utils'
import { Kbd } from './ui'

export interface PaletteNav {
  to: string
  label: string
  icon: LucideIcon
}

interface Item {
  id: string
  group: string
  label: string
  hint?: string
  icon: LucideIcon
  run: () => void
}

/** ⌘K / Ctrl+K: jump to any screen or case, or start a request, from the keyboard. */
export function CommandPalette({ open, onClose, nav }: { open: boolean; onClose: () => void; nav: PaletteNav[] }) {
  // The body mounts on open, so search text and selection start fresh every time.
  return <AnimatePresence>{open && <Palette onClose={onClose} nav={nav} />}</AnimatePresence>
}

function Palette({ onClose, nav }: { onClose: () => void; nav: PaletteNav[] }) {
  const navigate = useNavigate()
  const { can } = useAuth()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const { data: cases } = useQuery({
    queryKey: ['cases', can('case.read_all') ? 'all' : 'mine'],
    queryFn: () => api.cases(can('case.read_all') ? 'all' : 'mine'),
  })

  useEffect(() => {
    requestAnimationFrame(() => input.current?.focus())
  }, [])

  const items = useMemo<Item[]>(() => {
    const go = (to: string) => () => {
      navigate(to)
      onClose()
    }
    const all: Item[] = [
      { id: 'new', group: 'Actions', label: 'New request', hint: 'Describe a problem in your own words', icon: Plus, run: go('/cases/new') },
      ...nav.map((n) => ({ id: `nav:${n.to}`, group: 'Go to', label: n.label, icon: n.icon, run: go(n.to) })),
      ...(cases ?? []).slice(0, 40).map((c) => ({
        id: `case:${c.id}`,
        group: 'Cases',
        label: c.title,
        hint: `${c.key} · ${STAGE_LABEL[c.stage] ?? c.stage}`,
        icon: FileText,
        run: go(`/cases/${c.id}`),
      })),
    ]
    const s = q.trim().toLowerCase()
    if (!s) return all.filter((i) => i.group !== 'Cases').concat(all.filter((i) => i.group === 'Cases').slice(0, 6))
    return all.filter((i) => `${i.label} ${i.hint ?? ''}`.toLowerCase().includes(s))
  }, [q, nav, cases, navigate, onClose])

  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active])

  function onKey(e: React.KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(items.length - 1, a + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(0, a - 1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      items[active]?.run()
    } else if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
    }
  }

  let lastGroup = ''
  return (
    <motion.div className="fixed inset-0 z-[60] flex items-start justify-center bg-black/60 px-4 pt-[12vh] backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={onClose}>
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-label="Command menu"
        initial={{ opacity: 0, y: -8, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: -8, scale: 0.98 }}
        transition={{ duration: 0.16 }}
        onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-[600px] overflow-hidden rounded-2xl border border-line-strong bg-surface-2 shadow-[0_32px_96px_-24px_rgb(0_0_0/0.9),var(--shadow-glow)]"
      >
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search className="h-4 w-4 shrink-0 text-fg-subtle" aria-hidden />
          <input
            ref={input}
            value={q}
            onChange={(e) => {
              setQ(e.target.value)
              setActive(0)
            }}
            onKeyDown={onKey}
            placeholder="Search cases, screens and actions…"
            className="h-13 flex-1 bg-transparent text-[15px] text-fg placeholder:text-fg-subtle focus:outline-none"
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
            aria-activedescendant={items[active] ? `palette-${items[active]!.id}` : undefined}
            aria-label="Search"
          />
          <Kbd>Esc</Kbd>
        </div>
        <div ref={list} id="palette-list" role="listbox" className="max-h-[52vh] overflow-y-auto p-2">
          {items.length === 0 && <div className="px-3 py-8 text-center text-[13px] text-fg-subtle">Nothing matches “{q}”.</div>}
          {items.map((it, i) => {
            const header = it.group !== lastGroup ? it.group : null
            lastGroup = it.group
            return (
              <div key={it.id}>
                {header && <div className="px-3 pb-1 pt-2.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">{header}</div>}
                <button
                  id={`palette-${it.id}`}
                  data-index={i}
                  role="option"
                  aria-selected={i === active}
                  onMouseMove={() => setActive(i)}
                  onClick={it.run}
                  className={cn('flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left', i === active ? 'bg-white/[0.07]' : 'hover:bg-white/[0.04]')}
                >
                  <span className={cn('grid h-7 w-7 shrink-0 place-items-center rounded-lg border border-line bg-surface', i === active && 'border-brand/40 text-brand-ink')}>
                    <it.icon className="h-3.5 w-3.5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13.5px] font-medium text-fg">{it.label}</span>
                    {it.hint && <span className="block truncate text-[12px] text-fg-subtle">{it.hint}</span>}
                  </span>
                  {i === active && <CornerDownLeft className="h-3.5 w-3.5 text-fg-subtle" aria-hidden />}
                </button>
              </div>
            )
          })}
        </div>
        <div className="flex items-center gap-3 border-t border-line px-4 py-2 text-[11.5px] text-fg-subtle">
          <span className="flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span>
          <span className="flex items-center gap-1"><Kbd>Enter</Kbd> open</span>
        </div>
      </motion.div>
    </motion.div>
  )
}
