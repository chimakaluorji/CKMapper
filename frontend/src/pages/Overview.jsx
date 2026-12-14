import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { useFetch } from '../api/useFetch.js'
import StatusBadge from '../components/StatusBadge.jsx'
import { useProject } from '../state/ProjectContext.jsx'

const KPIS = [
  ['global_columns', 'Global columns'], ['mapped', 'Mapped'], ['auto_accepted', 'Auto-accepted'], ['asked', 'Asked'],
  ['rejected', 'Rejected'], ['reverted', 'Reverted'], ['open_questions', 'Open questions'], ['load_errors', 'Load errors'],
  ['llm_calls', 'LLM calls'], ['llm_cost_usd', 'LLM cost ($)'],
]

export default function Overview() {
  const { project, run, version, resumeRun, startRun, error } = useProject()
  const { data, error: err, loading, reload } = useFetch(project ? `/projects/${project.id}/overview` : null)
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!project) {
    return (
      <section>
        <h1>Overview</h1>
        <div className="empty-state">
          No project yet. Load the demo on <Link to="/schemas">Schemas</Link>, then create a project on{' '}
          <Link to="/projects">Create Project</Link>.
        </div>
      </section>
    )
  }
  const canResume = run && !['completed', 'running'].includes(run.status)
  return (
    <section>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <div>
          <h1 style={{ marginBottom: 0 }}>Overview</h1>
          <span className="muted">Project {project.name}{run && <> · last run <StatusBadge status={run.status} /></>}</span>
        </div>
        <button className="btn" onClick={canResume ? resumeRun : () => startRun()} disabled={run?.status === 'running'}>
          {canResume ? 'Resume run' : run?.status === 'running' ? 'Running…' : 'Start run'}
        </button>
      </div>
      {(error || err) && <div className="error" role="alert" style={{ marginTop: '1rem' }}>{error || err}</div>}
      {loading && !data && <p>Loading…</p>}
      {data && (
        <>
          <div className="kpis">
            {KPIS.map(([k, label]) => (
              <div className={`card kpi${k === 'open_questions' && data.kpis[k] > 0 ? ' needs' : ''}`} key={k}>
                <div className="kpi-value">{k === 'llm_cost_usd' ? data.kpis[k].toFixed(4) : data.kpis[k]}</div>
                <div className="muted">{label}</div>
              </div>
            ))}
          </div>
          <h2 style={{ marginTop: '1.5rem' }}>Recent activity</h2>
          {data.recent.length === 0 && <div className="empty-state">No activity yet.</div>}
          <ul className="recent">
            {data.recent.map((e) => (
              <li key={e.id}>
                <span className="muted">{new Date(e.ts).toLocaleTimeString()}</span>{' '}
                {e.step_no ? <strong>#{e.step_no} </strong> : null}{e.message}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
