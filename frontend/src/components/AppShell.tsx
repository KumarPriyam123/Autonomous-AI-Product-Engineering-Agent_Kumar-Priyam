import { useQuery } from '@tanstack/react-query'
import { BookOpen, CheckSquare, FlaskConical, Inbox, LayoutDashboard, LogOut, Plus, ShieldAlert, Ticket } from 'lucide-react'
import type { ReactNode } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, ROLE_LABEL } from '@/lib/utils'
import { NotificationBell } from './ownership'
import { Avatar, Button, Wordmark } from './ui'

interface NavItem {
  to: string
  label: string
  icon: typeof Inbox
  permission?: string
  soon?: boolean
  badge?: 'inbox'
}

const NAV: NavItem[] = [
  { to: '/cases', label: 'Cases', icon: Inbox },
  { to: '/approvals', label: 'Approvals', icon: CheckSquare, badge: 'inbox' },
  { to: '/tickets', label: 'Tickets', icon: Ticket },
  { to: '/knowledge', label: 'Knowledge', icon: BookOpen, permission: 'knowledge.read' },
  { to: '/insights', label: 'Insights', icon: LayoutDashboard, permission: 'metrics.read' },
  { to: '/evals', label: 'Evaluations', icon: FlaskConical, permission: 'eval.run', soon: true },
  { to: '/control', label: 'Control room', icon: ShieldAlert, permission: 'faults.manage' },
]

export default function AppShell() {
  const { user, logout, can } = useAuth()
  const navigate = useNavigate()
  const { data: health } = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 60_000 })
  const { data: inbox } = useQuery({ queryKey: ['inbox'], queryFn: api.inbox, refetchInterval: 20_000, enabled: !!user })
  if (!user) return null

  return (
    <div className="flex h-full">
      <aside className="hidden w-[248px] shrink-0 flex-col border-r border-line bg-[#0b0b0f] md:flex">
        <div className="flex items-center justify-between px-4 pb-3 pt-4">
          <Wordmark />
          <NotificationBell />
        </div>
        <div className="px-3">
          <Button className="w-full justify-center" icon={<Plus className="h-4 w-4" />} onClick={() => navigate('/cases/new')}>
            New request
          </Button>
        </div>

        <nav className="mt-5 flex-1 space-y-0.5 px-3">
          {NAV.filter((n) => !n.permission || can(n.permission)).map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                cn(
                  'group flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium transition-colors',
                  isActive ? 'bg-white/[0.07] text-fg' : 'text-fg-muted hover:bg-white/[0.04] hover:text-fg',
                )
              }
            >
              <n.icon className="h-4 w-4" />
              <span className="flex-1">{n.label}</span>
              {n.soon && <span className="rounded bg-white/[0.05] px-1.5 text-[10px] font-medium text-fg-subtle">soon</span>}
              {n.badge === 'inbox' && !!inbox?.total && (
                <span className="grid h-[18px] min-w-[18px] place-items-center rounded-full bg-warn/90 px-1 font-mono text-[10.5px] font-semibold text-black" aria-label={`${inbox.total} waiting`}>
                  {inbox.total}
                </span>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="mx-3 mb-3 rounded-xl border border-line bg-surface px-3 py-2.5 text-[12px]">
          <div className="flex items-center gap-2">
            <span className={cn('h-2 w-2 rounded-full', health?.llm_configured ? 'bg-ok' : 'bg-warn')} />
            <span className="text-fg-muted">{health?.llm_configured ? 'Agent online' : 'Model key not set'}</span>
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
      </aside>

      <main className="min-w-0 flex-1 overflow-hidden">
        <Outlet />
      </main>
    </div>
  )
}

export function PageHeader({ title, subtitle, actions, children }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children?: ReactNode }) {
  return (
    <header className="border-b border-line bg-bg/80 px-8 pb-5 pt-7 backdrop-blur">
      <div className="flex items-end justify-between gap-6">
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
          {subtitle && <p className="mt-1 text-[13.5px] text-fg-muted">{subtitle}</p>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  )
}
