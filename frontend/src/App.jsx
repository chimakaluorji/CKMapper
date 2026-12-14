import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth/AuthContext.jsx'
import Login from './auth/Login.jsx'
import AdminLayout from './layout/AdminLayout.jsx'
import Schemas from './pages/Schemas.jsx'
import Datasets from './pages/Datasets.jsx'
import Projects from './pages/Projects.jsx'
import Overview from './pages/Overview.jsx'
import LiveRun from './pages/LiveRun.jsx'
import DecisionQueue from './pages/DecisionQueue.jsx'
import Provenance from './pages/Provenance.jsx'
import Mappings from './pages/Mappings.jsx'
import Evaluation from './pages/Evaluation.jsx'
import Settings from './pages/Settings.jsx'

function Protected({ children }) {
  const { user, loading } = useAuth()
  if (loading) return <p style={{ padding: '2rem' }} role="status">Loading…</p>
  return user ? children : <Navigate to="/login" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Protected><AdminLayout /></Protected>}>
        <Route index element={<Navigate to="/overview" replace />} />
        <Route path="overview" element={<Overview />} />
        <Route path="schemas" element={<Schemas />} />
        <Route path="projects" element={<Projects />} />
        <Route path="live-run" element={<LiveRun />} />
        <Route path="decisions" element={<DecisionQueue />} />
        <Route path="mappings" element={<Mappings />} />
        <Route path="provenance" element={<Provenance />} />
        <Route path="evaluation" element={<Evaluation />} />
        <Route path="datasets" element={<Datasets />} />
        <Route path="settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/overview" replace />} />
    </Routes>
  )
}
