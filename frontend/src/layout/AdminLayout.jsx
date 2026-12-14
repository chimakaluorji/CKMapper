import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext.jsx'
import ErrorBoundary from '../components/ErrorBoundary.jsx'
import DecisionDialog from '../components/DecisionDialog.jsx'
import RevertDialog from '../components/RevertDialog.jsx'
import StatusBadge from '../components/StatusBadge.jsx'
import { ProjectProvider, useProject } from '../state/ProjectContext.jsx'

export const SECTIONS = [
  { path: 'overview', label: 'Overview' },
  { path: 'schemas', label: 'Schemas' },
  { path: 'projects', label: 'Create Project' },
  { path: 'live-run', label: 'Create Live Match' },
  { path: 'decisions', label: 'Decision queue' },
  { path: 'mappings', label: 'Map & Transfer Data' },
  { path: 'provenance', label: 'Decision History' },
  { path: 'evaluation', label: 'Evaluation' },
  { path: 'datasets', label: 'Datasets' },
  { path: 'settings', label: 'Settings' },
]

function Shell() {
  const location = useLocation()
  const { user, logout } = useAuth()
  const { projects, projectId, setProjectId, run, dialogId, closeDialog, bump, revertStep, closeRevert, adoptRun } = useProject()
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">Skip to content</a>
      <aside className="sidebar">
        <div className="brand">
          <div className="wordmark">CKMapper</div>
          <div className="org">McMaster University</div>
        </div>
        <nav className="nav" aria-label="Main">
          {SECTIONS.map((s) => (
            <NavLink key={s.path} to={`/${s.path}`}
                     className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              {s.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <label className="muted" htmlFor="project">Project</label>
          <select id="project" value={projectId ?? ''} onChange={(e) => setProjectId(Number(e.target.value))}>
            {projects.length === 0 && <option value="">No project yet</option>}
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <span title="Run status">{run ? <StatusBadge status={run.status} /> : <span className="pill">No run</span>}</span>
          <span className="spacer" />
          <span className="muted">{user?.email}</span>
          <button className="btn secondary" onClick={logout}>Logout</button>
        </header>
        <main className="content" id="main" tabIndex={-1}>
          <ErrorBoundary key={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
      {revertStep != null && (
        <RevertDialog key={revertStep} projectId={projectId} stepNo={revertStep} onClose={closeRevert}
                      onDone={(r) => { closeRevert(); if (r?.run) adoptRun(r.run); bump() }} />
      )}
      {dialogId && (
        <DecisionDialog key={dialogId} questionId={dialogId} onClose={closeDialog}
                        onAnswered={() => { closeDialog(); bump() }} />
      )}
    </div>
  )
}

export default function AdminLayout() {
  return (
    <ProjectProvider>
      <Shell />
    </ProjectProvider>
  )
}
