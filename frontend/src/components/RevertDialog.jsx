import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'

const REASONS = [
  ['wrong_match', 'Wrong match', 'The agent mapped the wrong source column.'],
  ['wrong_rule', 'Wrong rule', 'A rule or assumption the agent applied was wrong.'],
  ['other', 'Other', 'Something else.'],
]

const list = (steps) => steps.map((s) => s.step_no).join(', ') || 'none'

// Stage 1: choose the scope and see exactly what will roll back. Stage 2 (after the revert): why, and what to do instead.
export default function RevertDialog({ projectId, stepNo, onClose, onDone }) {
  const [stage, setStage] = useState('scope')
  const [mode, setMode] = useState('dependent')
  const [revert, setRevert] = useState(null)
  const [reason, setReason] = useState('wrong_match')
  const [text, setText] = useState('')
  const [instruction, setInstruction] = useState('')
  const [rerun, setRerun] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const ref = useRef(null)
  const { data: prev, error, loading } = useFetch(stage === 'scope' ? `/projects/${projectId}/steps/${stepNo}/revert-preview?mode=${mode}` : null)

  useEffect(() => { ref.current?.focus() }, [])
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') (stage === 'scope' ? onClose : onDone)() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [stage, onClose, onDone])

  async function doRevert() {
    setBusy(true); setErr('')
    try {
      const r = await api(`/projects/${projectId}/steps/${stepNo}/revert`, { method: 'POST', body: { mode } })
      setRevert(r)
      // Only column mappings can teach a rule. A reverted load (rows deleted) has nothing to ask about.
      if (prev && !prev.rollback.some((s) => s.type === 'map_column')) onDone()
      else setStage('why')
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }

  async function sendFeedback() {
    setBusy(true); setErr('')
    try {
      const r = await api(`/reverts/${revert.id}/feedback`, {
        method: 'POST', body: { reason_type: reason, reason_text: text || null, instruction: instruction || null, rerun },
      })
      onDone(r)
    } catch (e) { setErr(e.message); setBusy(false) }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && stage === 'scope') onClose() }}>
      <div className="modal narrow" role="dialog" aria-modal="true" aria-labelledby="rv-title" tabIndex={-1} ref={ref}>
        <div className="modal-head">
          <h2 id="rv-title" style={{ margin: 0 }}>{stage === 'scope' ? `Revert step ${stepNo}` : 'Why did you revert?'}</h2>
        </div>
        <div className="modal-body single">
          {stage === 'scope' && (
            <>
              <fieldset className="choices">
                <legend>What should be rolled back?</legend>
                <label><input type="radio" name="mode" checked={mode === 'dependent'} onChange={() => setMode('dependent')} />
                  <span><strong>This step and the steps that depend on it</strong><br /><span className="muted">Independent steps are kept.</span></span></label>
                <label><input type="radio" name="mode" checked={mode === 'full'} onChange={() => setMode('full')} />
                  <span><strong>Full rollback after this step</strong><br /><span className="muted">Every step from #{stepNo} on, dependent or not.</span></span></label>
              </fieldset>
              {loading && <p>Working out what is affected…</p>}
              {error && <div className="error" role="alert">{error}</div>}
              {prev && (
                <div className="card" aria-live="polite">
                  <p style={{ margin: 0 }}><strong>These steps will roll back: {list(prev.rollback)}.</strong></p>
                  <ul className="step-list">{prev.rollback.map((s) => <li key={s.step_no}>#{s.step_no} {s.message}</li>)}</ul>
                  <p style={{ margin: '0.5rem 0 0' }}><strong>These stay: {list(prev.keep)}.</strong></p>
                  <ul className="step-list muted">{prev.keep.map((s) => <li key={s.step_no}>#{s.step_no} {s.message}</li>)}</ul>
                </div>
              )}
            </>
          )}
          {stage === 'why' && (
            <>
              <p className="muted" style={{ marginTop: 0 }}>Rolled back: steps {list(revert.reverted_steps.map((n) => ({ step_no: n })))}. Your answer becomes a learned rule, and only those steps are re-run.</p>
              <fieldset className="choices">
                <legend>Why?</legend>
                {REASONS.map(([k, label, help]) => (
                  <label key={k}><input type="radio" name="reason" checked={reason === k} onChange={() => setReason(k)} />
                    <span><strong>{label}</strong> <span className="muted">{help}</span></span></label>
                ))}
              </fieldset>
              <div className="field"><label htmlFor="rv-text">Tell the agent more (optional)</label>
                <input id="rv-text" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. that column is the admission date" /></div>
              <div className="field"><label htmlFor="rv-instr">What should it do instead?</label>
                <input id="rv-instr" value={instruction} onChange={(e) => setInstruction(e.target.value)}
                       placeholder="e.g. use bd; it means birth date   (or: reject)" />
                <span className="muted" style={{ fontSize: '0.8rem' }}>“use &lt;column&gt;” and “reject” become rules; any other text is kept as guidance for the LLM.</span></div>
              <label className="inline"><input type="checkbox" checked={rerun} onChange={(e) => setRerun(e.target.checked)} /> Re-run the rolled-back steps now</label>
            </>
          )}
        </div>
        <div className="modal-foot">
          {err && <div className="error" role="alert">{err}</div>}
          <div className="row">
            {stage === 'scope' ? (
              <>
                <button className="btn" onClick={doRevert} disabled={busy || !prev}>{busy ? 'Reverting…' : 'Revert'}</button>
                <button className="btn secondary" onClick={onClose}>Cancel</button>
              </>
            ) : (
              <>
                <button className="btn" onClick={sendFeedback} disabled={busy}>{busy ? 'Saving…' : rerun ? 'Save rule and re-run' : 'Save rule'}</button>
                <button className="btn secondary" onClick={() => onDone()} disabled={busy}>Skip (no rule)</button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
