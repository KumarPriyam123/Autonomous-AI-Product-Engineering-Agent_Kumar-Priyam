import { Navigate, Route, Routes } from 'react-router-dom'
import AppShell from '@/components/AppShell'
import Approvals from '@/pages/Approvals'
import { Spinner } from '@/components/ui'
import { useAuth } from '@/lib/auth'
import CaseView from '@/pages/CaseView'
import Cases from '@/pages/Cases'
import ControlRoom from '@/pages/ControlRoom'
import Knowledge from '@/pages/Knowledge'
import Login from '@/pages/Login'
import NewCase from '@/pages/NewCase'
import Insights from '@/pages/Insights'
import Soon from '@/pages/Soon'
import Tickets from '@/pages/Tickets'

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
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<Navigate to="/cases" replace />} />
        <Route path="/cases" element={<Cases />} />
        <Route path="/cases/new" element={<NewCase />} />
        <Route path="/cases/:id" element={<CaseView />} />
        <Route path="/knowledge" element={<Knowledge />} />
        <Route path="/control" element={<ControlRoom />} />
        <Route path="/approvals" element={<Approvals />} />
        <Route path="/tickets" element={<Tickets />} />
        <Route path="/insights" element={<Insights />} />
        <Route path="/evals" element={<Soon title="Evaluations" subtitle="Scenario suite results and quality trends." phase="Phase 7" />} />
        <Route path="*" element={<Navigate to="/cases" replace />} />
      </Route>
    </Routes>
  )
}
