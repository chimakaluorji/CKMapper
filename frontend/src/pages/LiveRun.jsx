import { useEffect, useMemo, useRef, useState } from 'react'
import StatusBadge from '../components/StatusBadge.jsx'
import { useProject } from '../state/ProjectContext.jsx'

const time = (ts) => new Date(ts).toLocaleTimeString()

// One row per step (updated in place when a step changes status), plus plain log lines.
export function buildRows(events) {
  const rows = []
  const byStep = new Map()
  const questionOf = new Map()
  for (const ev of events) {
    if (ev.kind === 'question') { questionOf.set(ev.step_no, ev.payload.question_id); continue }
    if (ev.kind === 'step') {
      const row = { key: `s${ev.step_no}`, ts: ev.ts, step_no: ev.step_no, message: ev.message, status: ev.status, kind: 'step' }
      if (byStep.has(ev.step_no)) rows[byStep.get(ev.step_no)] = row
      else { byStep.set(ev.step_no, rows.length); rows.push(row) }
    } else {
      rows.push({ key: `e${ev.id}`, ts: ev.ts, message: ev.message, status: ev.kind === 'error' ? 'failed' : ev.status, kind: ev.kind })
    }
  }
  return rows.map((r) => (r.kind === 'step' ? { ...r, question_id: questionOf.get(r.step_no) } : r))
}

export default function LiveRun() {
  const { project, run, events, error, startRun, pauseRun, resumeRun, stopRun, openQuestion, openRevert } = useProject()
  const [useLlm, setUseLlm] = useState(true)
  const rows = useMemo(() => buildRows(events), [events])
  const endRef = useRef(null)
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [rows.length])

  if (!project) return <section><h1>Create Live Match</h1><div className="empty-state">Create a project first (Create Project page).</div></section>
  const status = run?.status
  const running = status === 'running', paused = status === 'paused'

  return (
    <section>
      <h1>Create Live Match</h1>
      <p className="muted">Project <strong>{project.name}</strong>. Every action of the agent appears below as it happens.</p>
      <div className="row" style={{ margin: '1rem 0' }}>
        <button className="btn" onClick={() => (run && !['completed'].includes(status) && !running ? resumeRun() : startRun(useLlm))}
                disabled={running}>
          {paused ? 'Resume' : run && ['waiting', 'stopped', 'failed'].includes(status) ? 'Start (continue)' : 'Start'}
        </button>
        <button className="btn secondary" onClick={pauseRun} disabled={!running}>Pause</button>
        <button className="btn secondary" onClick={stopRun} disabled={!running && !paused}>Stop</button>
        <label className="inline"><input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} disabled={running || paused} /> Use LLM rerank</label>
        {status && <StatusBadge status={status} />}
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {run?.error && <div className="error" role="alert">{run.error}</div>}
      <div className="feed" role="log" aria-live="polite" aria-label="Agent activity">
        {rows.length === 0 && <div className="empty-state">No activity yet. Press Start.</div>}
        {rows.map((r) => (
          <div key={r.key} className={`feed-row ${r.kind}${r.status === 'asked' ? ' needs' : ''}${r.status === 'reverted' ? ' undone' : ''}`}>
            <span className="muted feed-time">{time(r.ts)}</span>
            <span className="feed-step">{r.step_no ? `#${r.step_no}` : ''}</span>
            <span className="feed-msg">{r.message}</span>
            <span className="feed-status">{r.kind === 'step' && <StatusBadge status={r.status} />}</span>
            <span className="feed-actions">
              {r.status === 'asked' && r.question_id && (
                <button className="btn" style={{ padding: '0.2rem 0.8rem' }} onClick={() => openQuestion(r.question_id)}>Decide</button>
              )}
              {r.kind === 'step' && (r.status === 'accepted' || r.status === 'rejected') && (
                <button className="btn secondary" style={{ padding: '0.2rem 0.8rem' }} onClick={() => openRevert(r.step_no)}>Revert</button>
              )}
            </span>
          </div>
        ))}
        <div ref={endRef} />
      </div>
    </section>
  )
}
