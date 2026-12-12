import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import AppShell from '@/components/AppShell'
import { Spinner } from '@/components/ui'
import { useAuth } from '@/lib/auth'
import Login from '@/pages/Login'

// Screens load on first visit so the first paint stays small.
const Home = lazy(() => import('@/pages/Home'))
const Cases = lazy(() => import('@/pages/Cases'))
const CaseView = lazy(() => import('@/pages/CaseView'))
const NewCase = lazy(() => import('@/pages/NewCase'))
const Approvals = lazy(() => import('@/pages/Approvals'))
const Tickets = lazy(() => import('@/pages/Tickets'))
const Knowledge = lazy(() => import('@/pages/Knowledge'))
const Insights = lazy(() => import('@/pages/Insights'))
const Demo = lazy(() => import('@/pages/Demo'))
const ControlRoom = lazy(() => import('@/pages/ControlRoom'))
const Soon = lazy(() => import('@/pages/Soon'))

function ScreenLoading() {
  return (
    <div className="grid h-full place-items-center" role="status" aria-label="Loading">
      <Spinner className="h-5 w-5" />
    </div>
  )
}

export default function App() {
  const { user, ready } = useAuth()
  if (!ready) {
    return (
      <div className="grid h-full place-items-center">
        <Spinner className="h-5 w-5" />
      </div>
    )
  }
  if (!user) {
    return (
      <Routes>
        <Route path="*" element={<Login />} />
      </Routes>
    )
  }
  return (
    <Suspense fallback={<ScreenLoading />}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<Navigate to="/home" replace />} />
          <Route path="/home" element={<Home />} />
          <Route path="/demo" element={<Demo />} />
          <Route path="/cases" element={<Cases />} />
          <Route path="/cases/new" element={<NewCase />} />
          <Route path="/cases/:id" element={<CaseView />} />
          <Route path="/knowledge" element={<Knowledge />} />
          <Route path="/control" element={<ControlRoom />} />
          <Route path="/approvals" element={<Approvals />} />
          <Route path="/tickets" element={<Tickets />} />
          <Route path="/insights" element={<Insights />} />
          <Route path="/evals" element={<Soon title="Evaluations" subtitle="Scenario suite results and quality trends." phase="Phase 7" />} />
          <Route path="*" element={<Navigate to="/home" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
