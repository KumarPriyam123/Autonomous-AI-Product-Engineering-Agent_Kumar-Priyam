import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { BookOpen, CheckSquare, FlaskConical, Home, Inbox, LayoutDashboard, LogOut, Menu, Plus, PlayCircle, Search, ShieldAlert, Ticket, X } from 'lucide-react'
import { Suspense, useEffect, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, ROLE_LABEL } from '@/lib/utils'
import { CommandPalette } from './CommandPalette'
import { NotificationBell } from './ownership'
import { Avatar, Button, ErrorBoundary, Kbd, Spinner, Wordmark } from './ui'

interface NavItem {
  to: string
  label: string
  icon: typeof Inbox
  permission?: string
  soon?: boolean
  badge?: 'inbox'
  section?: 'work' | 'platform'
}

const NAV: NavItem[] = [
  { to: '/home', label: 'Home', icon: Home },
  { to: '/cases', label: 'Cases', icon: Inbox },
  { to: '/approvals', label: 'Approvals', icon: CheckSquare, badge: 'inbox' },
  { to: '/tickets', label: 'Tickets', icon: Ticket },
  { to: '/knowledge', label: 'Knowledge', icon: BookOpen, permission: 'knowledge.read' },
  { to: '/demo', label: 'Demo scenarios', icon: PlayCircle, permission: 'case.create', section: 'platform' },
  { to: '/insights', label: 'Insights', icon: LayoutDashboard, permission: 'metrics.read', section: 'platform' },
  { to: '/evals', label: 'Evaluations', icon: FlaskConical, permission: 'eval.run', soon: true, section: 'platform' },
  { to: '/control', label: 'Control room', icon: ShieldAlert, permission: 'faults.manage', section: 'platform' },
]

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

export default function AppShell() {
  const { user, can } = useAuth()
  const location = useLocation()
  const [drawer, setDrawer] = useState(false)
  const [palette, setPalette] = useState(false)
  const items = NAV.filter((n) => !n.permission || can(n.permission))

  // Close the mobile drawer whenever the route changes (state adjusted during render).
  const [path, setPath] = useState(location.pathname)
  if (path !== location.pathname) {
    setPath(location.pathname)
    setDrawer(false)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPalette((p) => !p)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  if (!user) return null

  return (
    <div className="flex h-full flex-col md:flex-row">
      <a href="#main" className="sr-only z-[70] rounded-lg bg-brand px-3 py-2 text-white focus:not-sr-only focus:fixed focus:left-3 focus:top-3">
        Skip to content
      </a>

      {/* mobile top bar */}
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-line bg-[#0b0b0f] px-3 md:hidden">
        <Button variant="ghost" size="icon" onClick={() => setDrawer(true)} aria-label="Open menu">
          <Menu className="h-5 w-5" />
        </Button>
        <Wordmark />
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="icon" onClick={() => setPalette(true)} aria-label="Search">
            <Search className="h-4.5 w-4.5" />
          </Button>
          <NotificationBell />
        </div>
      </div>

      <aside className="hidden w-[248px] shrink-0 flex-col border-r border-line bg-[#0b0b0f] md:flex" aria-label="Main">
        <Sidebar items={items} onSearch={() => setPalette(true)} />
      </aside>

      <AnimatePresence>
        {drawer && (
          <motion.div className="fixed inset-0 z-50 md:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setDrawer(false)} aria-hidden />
            <motion.aside
              role="dialog"
              aria-modal="true"
              aria-label="Menu"
              initial={{ x: -280 }}
              animate={{ x: 0 }}
              exit={{ x: -280 }}
              transition={{ type: 'spring', damping: 30, stiffness: 320 }}
              className="absolute inset-y-0 left-0 flex w-[272px] flex-col border-r border-line bg-[#0b0b0f]"
            >
              <Button variant="ghost" size="icon" className="absolute right-2 top-3" onClick={() => setDrawer(false)} aria-label="Close menu">
                <X className="h-4 w-4" />
              </Button>
              <Sidebar items={items} onSearch={() => { setDrawer(false); setPalette(true) }} mobile />
            </motion.aside>
          </motion.div>
        )}
      </AnimatePresence>

      <main id="main" className="min-h-0 min-w-0 flex-1 overflow-hidden">
        <ErrorBoundary key={location.pathname}>
          <Suspense fallback={<div className="grid h-full place-items-center" role="status" aria-label="Loading"><Spinner className="h-5 w-5" /></div>}>
            <Outlet />
          </Suspense>
        </ErrorBoundary>
      </main>

      <CommandPalette open={palette} onClose={() => setPalette(false)} nav={items.filter((n) => !n.soon)} />
    </div>
  )
}

function Sidebar({ items, onSearch, mobile }: { items: NavItem[]; onSearch: () => void; mobile?: boolean }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const { data: health } = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 60_000 })
  const { data: inbox } = useQuery({ queryKey: ['inbox'], queryFn: api.inbox, refetchInterval: 20_000, enabled: !!user })
  if (!user) return null
  const work = items.filter((n) => n.section !== 'platform')
  const platform = items.filter((n) => n.section === 'platform')
  const link = (n: NavItem) => (
    <NavLink
      key={n.to}
      to={n.to}
      className={({ isActive }) =>
        cn(
          'group relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium transition-colors',
          isActive ? 'bg-white/[0.07] text-fg' : 'text-fg-muted hover:bg-white/[0.04] hover:text-fg',
        )
      }
    >
      {({ isActive }) => (
        <>
          {isActive && <span className="absolute -left-3 top-2 h-5 w-[3px] rounded-r-full bg-gradient-to-b from-brand to-brand-2" aria-hidden />}
          <n.icon className={cn('h-4 w-4', isActive && 'text-brand-ink')} />
          <span className="flex-1">{n.label}</span>
          {n.soon && <span className="rounded bg-white/[0.05] px-1.5 text-[10px] font-medium text-fg-subtle">soon</span>}
          {n.badge === 'inbox' && !!inbox?.total && (
            <span className="grid h-[18px] min-w-[18px] place-items-center rounded-full bg-warn/90 px-1 font-mono text-[10.5px] font-semibold text-black" aria-label={`${inbox.total} waiting`}>
              {inbox.total}
            </span>
          )}
        </>
      )}
    </NavLink>
  )
  return (
    <>
      <div className="flex items-center justify-between px-4 pb-3 pt-4">
        <Wordmark />
        {!mobile && <NotificationBell />}
      </div>
      <div className="space-y-2 px-3">
        <Button className="w-full justify-center" icon={<Plus className="h-4 w-4" />} onClick={() => navigate('/cases/new')}>
          New request
        </Button>
        <button
          type="button"
          onClick={onSearch}
          className="flex h-9 w-full items-center gap-2 rounded-[10px] border border-line bg-surface px-3 text-[13px] text-fg-subtle transition-colors hover:border-line-strong hover:text-fg-muted"
        >
          <Search className="h-3.5 w-3.5" />
          <span className="flex-1 text-left">Search</span>
          <span className="flex gap-0.5"><Kbd>{isMac ? '⌘' : 'Ctrl'}</Kbd><Kbd>K</Kbd></span>
        </button>
      </div>

      <nav className="mt-5 flex-1 space-y-0.5 overflow-y-auto px-3" aria-label="Primary">
        {work.map(link)}
        {platform.length > 0 && (
          <>
            <div className="px-2.5 pb-1.5 pt-5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-fg-subtle">Platform</div>
            {platform.map(link)}
          </>
        )}
      </nav>

      <div className="mx-3 mb-3 rounded-xl border border-line bg-surface px-3 py-2.5 text-[12px]">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2 w-2">
            {health?.llm_configured && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ok/60" />}
            <span className={cn('relative h-2 w-2 rounded-full', health?.llm_configured ? 'bg-ok' : 'bg-warn')} />
          </span>
          <span className="text-fg-muted">{!health ? 'Checking agent…' : health.llm_configured ? (health.llm_provider === 'fake' ? 'Agent online · scripted model' : 'Agent online') : 'Model key not set'}</span>
        </div>
      </div>

      <div className="flex items-center gap-2.5 border-t border-line px-3 py-3">
        <Avatar name={user.name} color={user.avatar_color} size={32} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-medium">{user.name}</div>
          <div className="truncate text-[11.5px] text-fg-subtle">{ROLE_LABEL[user.role]} · {user.team}</div>
        </div>
        <Button variant="ghost" size="icon" onClick={logout} title="Switch persona" aria-label="Sign out">
          <LogOut className="h-4 w-4" />
        </Button>
      </div>
    </>
  )
}

export function PageHeader({ title, subtitle, actions, children }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children?: ReactNode }) {
  return (
    <header className="border-b border-line bg-bg/80 px-4 pb-5 pt-5 backdrop-blur sm:px-8 sm:pt-7">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-[20px] font-semibold tracking-tight sm:text-[22px]">{title}</h1>
          {subtitle && <p className="mt-1 text-[13.5px] text-fg-muted">{subtitle}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  )
}
