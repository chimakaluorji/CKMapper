import { useFetch } from '../api/useFetch.js'
import { useProject } from '../state/ProjectContext.jsx'
import { useEffect } from 'react'

export default function DecisionQueue() {
  const { project, version, openQuestion } = useProject()
  const { data, error, loading, reload } = useFetch(project ? `/questions?project_id=${project.id}` : null)
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!project) return <section><h1>Decision queue</h1><div className="empty-state">Create a project first (Create Project page).</div></section>
  return (
    <section>
      <h1>Decision queue</h1>
      <p className="muted">Open questions for <strong>{project.name}</strong>, most important first: key columns, then the least certain.</p>
      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p>Loading…</p>}
      {data && data.length === 0 && <div className="empty-state">Nothing is waiting for you. 🎉 Start a run on the Create Live Match page to get questions.</div>}
      {data?.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th>Priority</th><th>Step</th><th>Global column</th><th>Source</th><th>Best guess</th><th>Score</th><th>Why asked</th><th /></tr></thead>
            <tbody>
              {data.map((q) => (
                <tr key={q.id} className="row-ask">
                  <td>{q.priority.toFixed(1)}</td>
                  <td>#{q.step_no}</td>
                  <td><strong>{q.global_table}.{q.global_column}</strong>{q.is_key && <span className="key-badge">key</span>}</td>
                  <td>{q.source}</td>
                  <td>{q.best_guess || <span className="muted">none</span>}</td>
                  <td>{q.best_score != null ? q.best_score.toFixed(2) : '–'}</td>
                  <td>{q.reason}</td>
                  <td><button className="btn" style={{ padding: '0.25rem 0.9rem' }} onClick={() => openQuestion(q.id)}>Decide</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
