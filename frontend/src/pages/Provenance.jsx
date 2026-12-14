import { useEffect, useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'
import StatusBadge from '../components/StatusBadge.jsx'
import StepGraph from '../components/StepGraph.jsx'
import { useProject } from '../state/ProjectContext.jsx'

const when = (ts) => new Date(ts).toLocaleString()
const OUTCOME = { accept: 'accepted', reject: 'rejected', ask: 'asked', revert: 'reverted' }

function DecisionLog({ pid, version }) {
  const [actor, setActor] = useState('')
  const [outcome, setOutcome] = useState('')
  const [q, setQ] = useState('')
  const qs = new URLSearchParams({ ...(actor && { actor }), ...(outcome && { outcome }), ...(q && { q }) }).toString()
  const { data, error, loading, reload } = useFetch(`/projects/${pid}/decisions${qs ? `?${qs}` : ''}`)
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <div className="row" style={{ marginBottom: '1rem' }}>
        <input className="search" style={{ margin: 0, maxWidth: 260 }} aria-label="Search decisions" placeholder="Search column or reason…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Actor" value={actor} onChange={(e) => setActor(e.target.value)}>
          <option value="">Any actor</option><option value="agent">Agent</option><option value="user">User</option>
        </select>
        <select aria-label="Outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
          <option value="">Any outcome</option><option value="accept">Accept</option><option value="reject">Reject</option>
          <option value="ask">Ask</option><option value="revert">Revert</option>
        </select>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p>Loading…</p>}
      {data && !data.length && <div className="empty-state">No decisions match.</div>}
      {data?.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th>Time</th><th>Step</th><th>Global column</th><th>Outcome</th><th>Actor</th><th>Source column</th><th>Reason</th><th>Evidence</th></tr></thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.id}>
                  <td>{when(d.created_at)}</td><td>#{d.step_no}</td><td>{d.global}</td>
                  <td><StatusBadge status={OUTCOME[d.outcome]} /></td><td>{d.actor}</td>
                  <td>{d.source_column || <span className="muted">–</span>}</td><td>{d.reason}</td>
                  <td><details><summary>view</summary><pre className="evidence">{JSON.stringify(d.evidence, null, 2)}</pre></details></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function Graph({ pid, version }) {
  const { data, error, loading, reload } = useFetch(`/projects/${pid}/graph`)
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <div className="error" role="alert">{error}</div>
  if (loading && !data) return <p>Loading…</p>
  return data ? <StepGraph nodes={data.nodes} edges={data.edges} /> : null
}

function Reverts({ pid, version }) {
  const { data, error, reload } = useFetch(`/projects/${pid}/reverts`)
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <div className="error" role="alert">{error}</div>
  if (data && !data.length) return <div className="empty-state">Nothing has been reverted yet.</div>
  return data ? (
    <div className="table-wrap">
      <table className="data-table">
        <thead><tr><th>Time</th><th>Step</th><th>Mode</th><th>Rolled back</th><th>Kept</th><th>Why</th><th>What instead</th><th>Rules</th></tr></thead>
        <tbody>
          {data.map((r) => (
            <tr key={r.id}>
              <td>{when(r.created_at)}</td><td>#{r.root_step_no}</td>
              <td>{r.mode === 'full' ? 'Full rollback' : 'Dependants only'}</td>
              <td>{r.reverted_steps.map((n) => `#${n}`).join(', ')}</td>
              <td>{r.kept_steps.map((n) => `#${n}`).join(', ') || '–'}</td>
              <td>{r.reason_type ? <><strong>{r.reason_type.replace('_', ' ')}</strong>{r.reason_text ? `: ${r.reason_text}` : ''}</> : <span className="muted">no answer</span>}</td>
              <td>{r.instruction || <span className="muted">–</span>}</td>
              <td>{r.rule_ids.map((n) => `#${n}`).join(', ') || '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : null
}

const KIND = { avoid: 'Avoid', prefer: 'Prefer', forbid: 'No mapping', note: 'Guidance' }

function Rules({ pid, version }) {
  const { data, error, reload } = useFetch(`/projects/${pid}/rules`)
  const [err, setErr] = useState('')
  useEffect(() => { reload() }, [version]) // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = async (r) => { setErr(''); try { await api(`/rules/${r.id}`, { method: 'PATCH', body: { active: !r.active } }); reload() } catch (e) { setErr(e.message) } }
  const remove = async (r) => {
    if (!window.confirm(`Delete rule #${r.id}? Future runs will no longer follow it.`)) return
    try { await api(`/rules/${r.id}`, { method: 'DELETE' }); reload() } catch (e) { setErr(e.message) }
  }
  if (error) return <div className="error" role="alert">{error}</div>
  if (data && !data.length) return <div className="empty-state">No learned rules yet. They appear when you answer “why” after a revert.</div>
  return data ? (
    <div>
      {err && <div className="error" role="alert">{err}</div>}
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>#</th><th>Kind</th><th>Applies to</th><th>Rule</th><th>Active</th><th /></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.id} className={r.active ? '' : 'undone'}>
                <td>{r.id}</td><td>{KIND[r.kind] || r.kind}</td>
                <td>{r.global_table ? `${r.global_table}.${r.global_column ?? '*'}` : 'all columns'}</td>
                <td>{r.text}</td>
                <td><label className="inline"><input type="checkbox" checked={r.active} onChange={() => toggle(r)} aria-label={`Rule ${r.id} active`} /> {r.active ? 'on' : 'off'}</label></td>
                <td><button className="btn secondary" style={{ padding: '0.2rem 0.8rem' }} onClick={() => remove(r)}>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  ) : null
}

const TABS = [['log', 'Decision log'], ['graph', 'Step graph'], ['reverts', 'Revert history'], ['rules', 'Learned rules']]

export default function Provenance() {
  const { project, version } = useProject()
  const [tab, setTab] = useState('log')
  if (!project) return <section><h1>Decision History</h1><div className="empty-state">Create a project first (Create Project page).</div></section>
  return (
    <section>
      <h1>Decision History</h1>
      <p className="muted">Every decision and revert for <strong>{project.name}</strong>, with its evidence, actor and reason (the project’s provenance).</p>
      <div className="tabs" role="tablist">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>
      {tab === 'log' && <DecisionLog pid={project.id} version={version} />}
      {tab === 'graph' && <Graph pid={project.id} version={version} />}
      {tab === 'reverts' && <Reverts pid={project.id} version={version} />}
      {tab === 'rules' && <Rules pid={project.id} version={version} />}
    </section>
  )
}
