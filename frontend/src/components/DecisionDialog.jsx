import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'

const MATCHERS = [['name', 'Name'], ['meaning', 'Meaning'], ['values', 'Values']]

function ScoreBars({ scores }) {
  return (
    <div className="bars" aria-label="Matcher scores">
      {MATCHERS.map(([k, label]) => (
        <div key={k} className="bar-row">
          <span>{label}</span>
          <span className="bar" role="img" aria-label={`${label} ${(scores[k] ?? 0).toFixed(2)}`}>
            <span style={{ width: `${Math.round((scores[k] ?? 0) * 100)}%` }} />
          </span>
          <span>{scores[k] == null ? '–' : scores[k].toFixed(2)}</span>
        </div>
      ))}
    </div>
  )
}

function Candidate({ c, selected, onSelect, showAll }) {
  const samples = showAll ? c.samples : c.samples.slice(0, 5)
  return (
    <label className={`cand${selected ? ' selected' : ''}`}>
      <input type="radio" name="cand" checked={selected} onChange={onSelect} />
      <div className="cand-body">
        <div className="cand-head">
          <strong>{c.source_table}.{c.source_column}</strong>
          {c.is_top && <span className="key-badge">best guess</span>}
          <span className="muted">{c.data_type}</span>
          <span className="cand-score" title="Combined score">{c.combined.toFixed(2)}</span>
        </div>
        <ScoreBars scores={c.scores} />
        {c.rationale && <p className="rationale">“{c.rationale}”</p>}
        <div className="muted" style={{ fontSize: '0.8rem' }}>
          {c.null_rate != null && <>nulls {(c.null_rate * 100).toFixed(1)}% · distinct {(c.distinct_ratio * 100).toFixed(0)}%</>}
          {c.min != null && <> · range {c.min} → {c.max}</>}
          {c.format && <> · format <code>{c.format.pattern}</code></>}
        </div>
        <div style={{ marginTop: '0.3rem' }}>
          {samples.length ? samples.map((s) => <code key={s} className="chip">{s}</code>) : <span className="muted">no sample values</span>}
        </div>
      </div>
    </label>
  )
}

// The decision dialog: global column beside the candidates, with evidence, rationale and the four actions + a command box.
export default function DecisionDialog({ questionId, onClose, onAnswered }) {
  const { data: q, error, loading } = useFetch(`/questions/${questionId}`)
  const [selected, setSelected] = useState(null)
  const [showSamples, setShowSamples] = useState(false)
  const [editing, setEditing] = useState(false)
  const [editRef, setEditRef] = useState('')
  const [command, setCommand] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const dialogRef = useRef(null)
  const clicks = useRef(0) // interactions spent on this question, reported for the effort metric
  const tick = () => { clicks.current += 1 }

  useEffect(() => {
    if (q) setSelected(q.candidates.find((c) => c.is_top)?.id ?? q.candidates[0]?.id ?? null)
  }, [q])
  useEffect(() => { dialogRef.current?.focus() }, [])
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  async function answer(body) {
    setBusy(true); setErr('')
    try {
      await api(`/questions/${questionId}/answer`, { method: 'POST', body: { ...body, clicks: clicks.current + 1 } })
      onAnswered()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }

  const chosen = q?.candidates.find((c) => c.id === selected)
  const accept = () => {
    if (editing && editRef) {
      const [t, ...rest] = editRef.split('.')
      return answer({ action: 'accept', source_table: t, source_column: rest.join('.') })
    }
    if (!chosen) return setErr('Pick a candidate, or use Edit to choose another column.')
    return answer({ action: 'accept', source_table: chosen.source_table, source_column: chosen.source_column })
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="dd-title" tabIndex={-1} ref={dialogRef}>
        <div className="modal-head">
          <div>
            <h2 id="dd-title" style={{ margin: 0 }}>The agent needs your decision</h2>
            {q && <span className="muted">Step {q.step_no} · source {q.source}</span>}
          </div>
          <button className="btn secondary" onClick={onClose}>Decide later</button>
        </div>
        {loading && <p>Loading…</p>}
        {error && <div className="error" role="alert">{error}</div>}
        {q && (
          <div className="modal-body">
            <aside className="card global-card">
              <h3>Global column</h3>
              <p style={{ margin: 0 }}><strong>{q.global.table}.{q.global.column}</strong>{q.global.is_key && <span className="key-badge">key</span>}</p>
              <p className="muted" style={{ margin: '0.2rem 0' }}>{q.global.data_type}</p>
              <p>{q.global.description || <span className="muted">No description.</span>}</p>
              <div className="banner" style={{ marginTop: '0.75rem' }}>
                <strong>Why asking:</strong> {q.reason}
              </div>
            </aside>
            <div className="cands">
              <h3>Candidate source columns</h3>
              {q.candidates.length === 0 && <div className="empty-state">No candidates. Use Reject, or Edit to pick a column.</div>}
              {q.candidates.slice(0, 5).map((c) => (
                <Candidate key={c.id} c={c} selected={!editing && selected === c.id} showAll={showSamples}
                           onSelect={() => { tick(); setEditing(false); setSelected(c.id) }} />
              ))}
              {editing && (
                <div className="field" style={{ marginTop: '0.75rem' }}>
                  <label htmlFor="edit-col">Choose any source column</label>
                  <select id="edit-col" value={editRef} onChange={(e) => { tick(); setEditRef(e.target.value) }}>
                    <option value="">Select…</option>
                    {q.source_columns.map((c) => <option key={`${c.table}.${c.column}`} value={`${c.table}.${c.column}`}>{c.table}.{c.column} ({c.data_type})</option>)}
                  </select>
                </div>
              )}
            </div>
          </div>
        )}
        {q && (
          <div className="modal-foot">
            {err && <div className="error" role="alert">{err}</div>}
            <div className="row">
              <button className="btn" onClick={accept} disabled={busy || (editing && !editRef)}>Accept</button>
              <button className="btn secondary" onClick={() => answer({ action: 'reject' })} disabled={busy}>Reject</button>
              <button className="btn secondary" onClick={() => { tick(); setEditing(!editing) }} aria-pressed={editing}>Edit</button>
              <button className="btn secondary" onClick={() => { tick(); setShowSamples(!showSamples) }} aria-pressed={showSamples}>
                {showSamples ? 'Hide samples' : 'Show samples'}
              </button>
            </div>
            <form className="row" style={{ marginTop: '0.75rem', flexWrap: 'nowrap' }}
                  onSubmit={(e) => { e.preventDefault(); if (command.trim()) answer({ action: 'command', command }) }}>
              <input className="search" style={{ margin: 0 }} aria-label="Command" value={command}
                     placeholder="Command, e.g. use bd; it means birth date" onChange={(e) => setCommand(e.target.value)} />
              <button className="btn" type="submit" disabled={busy || !command.trim()}>Send</button>
            </form>
          </div>
        )}
      </div>
    </div>
  )
}
