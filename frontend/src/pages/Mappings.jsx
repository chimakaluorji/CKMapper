import { useEffect, useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'
import StatusBadge from '../components/StatusBadge.jsx'
import { useProject } from '../state/ProjectContext.jsx'

const when = (ts) => new Date(ts).toLocaleString()
const LOAD_STATUS = { ok: 'accepted', failed: 'failed', reverted: 'reverted' }

function RuleCard({ rule, busy, onRun, onRevert }) {
  const ld = rule.loaded
  const failed = !ld && rule.last_load?.status === 'failed' ? rule.last_load : null
  return (
    <div className="card" style={{ marginBottom: '1rem' }}>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <div>
          <h3 style={{ margin: 0 }}>{rule.global_table} <span className="muted">← {rule.source}.{rule.source_table}</span></h3>
          <span className="muted">{rule.columns.length} column(s)</span>
        </div>
        <div className="row">
          {ld ? (
            <>
              <StatusBadge status="accepted" /> <span>{ld.rows} rows · load_step_id {ld.load_step_id}</span>
              <button className="btn secondary" onClick={() => onRevert(ld.step_no)}>Revert load</button>
            </>
          ) : (
            <button className="btn" disabled={busy} onClick={() => onRun(rule.id)}>{busy ? 'Loading…' : 'Execute load'}</button>
          )}
        </div>
      </div>
      {failed && (
        <div className="error" role="alert" style={{ marginTop: '0.75rem' }}>
          <strong>Last load failed.</strong> {failed.error}
          {failed.violations?.length > 0 && (
            <ul className="step-list">
              {failed.violations.map((v, i) => <li key={i}>{v.source_column} → {v.global_column}: {v.rows} row(s), {v.problem}</li>)}
            </ul>
          )}
        </div>
      )}
      <pre className="sql" aria-label={`Load pipeline for ${rule.global_table}`}>{rule.pipeline}</pre>
    </div>
  )
}

export default function Mappings() {
  const { project, version, bump, openRevert, run } = useProject()
  const { data, error, loading, reload } = useFetch(project ? `/projects/${project.id}/mappings` : null)
  const [busy, setBusy] = useState(null)
  const [msg, setMsg] = useState(null)
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!project) return <section><h1>Map &amp; Transfer Data</h1><div className="empty-state">Create a project first (Create Project page).</div></section>

  async function load(ruleId) {
    setBusy(ruleId ?? 'all'); setMsg(null)
    try {
      const r = await api(`/projects/${project.id}/loads`, { method: 'POST', body: { rule_id: ruleId ?? null } })
      const ok = r.results.filter((x) => x.status === 'ok'), bad = r.results.filter((x) => x.status === 'failed')
      const skipped = r.results.filter((x) => x.status === 'skipped')
      setMsg({ type: bad.length ? 'error' : 'ok',
        text: `${ok.length} load(s) succeeded (${ok.reduce((n, x) => n + x.rows, 0)} rows)` + (bad.length ? `, ${bad.length} failed` : '') + (skipped.length ? `, ${skipped.length} already loaded` : '') + '.' })
      await reload(); bump()
    } catch (e) { setMsg({ type: 'error', text: e.message }) } finally { setBusy(null) }
  }

  const running = run && ['running', 'paused'].includes(run.status)
  const unloaded = data?.rules.some((r) => !r.loaded)
  return (
    <section>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <div>
          <h1 style={{ marginBottom: 0 }}>Map &amp; Transfer Data</h1>
          <span className="muted">Accepted correspondences of <strong>{project.name}</strong>, the MongoDB load they compile to, and its loads.</span>
        </div>
        <button className="btn" disabled={!unloaded || busy || running} onClick={() => load(null)}>
          {busy === 'all' ? 'Loading…' : 'Execute all loads'}
        </button>
      </div>
      {running && <div className="banner" style={{ marginTop: '1rem' }}>A run is in progress. Loading is available once it finishes or is stopped.</div>}
      {msg && <div className={msg.type === 'error' ? 'error' : 'banner'} role="status" style={{ marginTop: '1rem' }}>{msg.text}</div>}
      {error && <div className="error" role="alert" style={{ marginTop: '1rem' }}>{error}</div>}
      {loading && !data && <p>Loading…</p>}
      {data && !data.rules.length && (
        <div className="empty-state" style={{ marginTop: '1rem' }}>No accepted mappings yet. Run the agent and answer its questions on the Create Live Match page.</div>
      )}
      {data?.rules.length > 0 && (
        <>
          <h2 style={{ marginTop: '1.5rem' }}>Accepted correspondences</h2>
          <div className="table-wrap">
            <table className="data-table">
              <thead><tr><th>Step</th><th>Global column</th><th>Source column</th><th>Decided by</th><th>Score</th><th>Type change</th></tr></thead>
              <tbody>
                {data.correspondences.map((c) => (
                  <tr key={c.step_no}>
                    <td>#{c.step_no}</td><td><strong>{c.global_column}</strong></td><td>{c.source}.{c.source_column}</td>
                    <td>{c.decided_by || '–'}</td><td>{c.score != null ? c.score.toFixed(2) : '–'}</td>
                    <td>{c.type_change ? <code>{c.type_change}</code> : <span className="muted">none</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h2 style={{ marginTop: '1.5rem' }}>Generated load (MongoDB pipeline)</h2>
          <p className="muted" style={{ marginTop: 0 }}>
            Each load converts the mapped values to the global column types, writes nothing if any value does not fit,
            and tags every document with <code>load_step_id</code> so a revert removes exactly that load.
          </p>
          {data.rules.map((r) => <RuleCard key={r.id} rule={r} busy={busy === r.id} onRun={load} onRevert={openRevert} />)}
        </>
      )}
      <h2 style={{ marginTop: '1.5rem' }}>Load history</h2>
      {data && !data.loads.length && <div className="empty-state">No loads yet.</div>}
      {data?.loads.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th>Time</th><th>Step</th><th>Table</th><th>load_step_id</th><th>Rows</th><th>Status</th><th>Details</th></tr></thead>
            <tbody>
              {data.loads.map((l) => (
                <tr key={l.id} className={l.status === 'reverted' ? 'undone' : ''}>
                  <td>{when(l.created_at)}</td><td>#{l.step_no}</td><td>{l.global_table} <span className="muted">← {l.source_table}</span></td>
                  <td>{l.load_step_id}</td><td>{l.rows}</td><td><StatusBadge status={LOAD_STATUS[l.status]} /></td>
                  <td>{l.status === 'failed' ? l.error : l.status === 'reverted' ? `${l.rows_deleted} row(s) deleted ${l.reverted_at ? when(l.reverted_at) : ''}` : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
