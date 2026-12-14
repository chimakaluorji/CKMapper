import { useEffect, useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'
import { useProject } from '../state/ProjectContext.jsx'

// A sandbox for the decision-making process: pick a project, change tau_high / tau_low and switch matchers on or off,
// then re-decide every column. Nothing is saved and the live match is untouched; the result is compared with it.

const MATCHERS = [
  ['name', 'Name (RapidFuzz)', 'how alike the column names look'],
  ['meaning', 'Meaning (MiniLM)', 'how alike the names, types, descriptions and examples read'],
  ['values', 'Values', 'type fit, key-likeness and value shape'],
]
const DECISION = {
  accept: ['accepted', '✓', 'Accept'],
  ask: ['asked', '?', 'Ask you'],
  reject: ['rejected', '✕', 'Reject'],
}
const FILTERS = [['all', 'All'], ['accept', 'Accept'], ['ask', 'Ask you'], ['reject', 'Reject'], ['differs', 'Differs from live match']]
const n2 = (x) => (x == null ? '–' : Number(x).toFixed(2))

function Decision({ d }) {
  const [cls, glyph, label] = DECISION[d] || ['rejected', '•', d]
  return <span className={`status ${cls}`}><span aria-hidden="true">{glyph} </span>{label}</span>
}

function Stat({ label, value, hint }) {
  return (
    <div className="card kpi" title={hint}>
      <div className="kpi-value" style={{ fontSize: '1.5rem' }}>{value}</div>
      <div className="muted">{label}</div>
    </div>
  )
}

function Settings({ form, setForm, busy, onRun, error }) {
  const set = (k, v) => setForm({ ...form, [k]: v })
  const errs = []
  if (!(form.tau_low < form.tau_high)) errs.push('tau_low must be smaller than tau_high.')
  if (form.tau_high > 1 || form.tau_low < 0) errs.push('Thresholds must be between 0 and 1.')
  if (!MATCHERS.some(([k]) => form.matchers[k])) errs.push('Switch on at least one matcher.')
  return (
    <div className="card" style={{ marginBottom: '1.25rem' }}>
      <div className="row" style={{ alignItems: 'flex-end', gap: '1.25rem' }}>
        <div className="field" style={{ width: 150 }}>
          <label htmlFor="ev-th">tau_high (accept at or above)</label>
          <input id="ev-th" type="number" min="0" max="1" step="0.01" value={form.tau_high} onChange={(e) => set('tau_high', Number(e.target.value))} />
        </div>
        <div className="field" style={{ width: 150 }}>
          <label htmlFor="ev-tl">tau_low (reject below)</label>
          <input id="ev-tl" type="number" min="0" max="1" step="0.01" value={form.tau_low} onChange={(e) => set('tau_low', Number(e.target.value))} />
        </div>
        <fieldset className="checks" style={{ margin: 0 }}>
          <legend>Matchers</legend>
          {MATCHERS.map(([k, label, help]) => (
            <label key={k} className="inline" title={help}>
              <input type="checkbox" checked={form.matchers[k]} onChange={(e) => set('matchers', { ...form.matchers, [k]: e.target.checked })} /> {label}
            </label>
          ))}
        </fieldset>
      </div>
      <label className="inline" style={{ marginTop: '0.75rem' }}>
        <input type="checkbox" checked={form.disagreement_rule} onChange={(e) => set('disagreement_rule', e.target.checked)} />
        Disagreement rule: ask when the matchers pick different columns
      </label>
      {errs.length > 0 && <div className="error" role="alert" style={{ marginTop: '0.75rem' }}>{errs.map((x) => <div key={x}>{x}</div>)}</div>}
      {error && <div className="error" role="alert" style={{ marginTop: '0.75rem' }}>{error}</div>}
      <div className="row" style={{ marginTop: '1rem' }}>
        <button className="btn" onClick={onRun} disabled={busy || errs.length > 0}>{busy ? 'Running… (the first run computes the scores)' : 'Run evaluation'}</button>
      </div>
    </div>
  )
}

function History({ runs, current, onPick }) {
  if (runs.length < 2) return null
  return (
    <>
      <h2 style={{ marginTop: '1.5rem' }}>Runs this session</h2>
      <p className="muted">Compare the settings you tried. Click a row to see its columns again.</p>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>#</th><th>tau_high</th><th>tau_low</th><th>Matchers</th><th>Disagreement rule</th><th>Accept</th><th>Ask you</th><th>Reject</th><th>Differs from live</th></tr></thead>
          <tbody>
            {runs.map((r, i) => (
              <tr key={i} onClick={() => onPick(i)} style={{ cursor: 'pointer', fontWeight: i === current ? 600 : undefined }} className={i === current ? 'row-ask' : ''}>
                <td>{runs.length - i}</td><td>{r.params.tau_high}</td><td>{r.params.tau_low}</td>
                <td>{r.params.matchers.map((m) => MATCHERS.find(([k]) => k === m)?.[1].split(' ')[0]).join(' + ')}</td>
                <td>{r.params.disagreement_rule ? 'on' : 'off'}</td>
                <td>{r.summary.accept}</td><td>{r.summary.ask}</td><td>{r.summary.reject}</td>
                <td>{r.summary.live_available ? r.summary.differs_from_live : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

function Results({ run }) {
  const [filter, setFilter] = useState('all')
  const s = run.summary
  const rows = run.rows.filter((r) => filter === 'all' || (filter === 'differs' ? r.differs : r.decision === filter))
  return (
    <>
      <h2 style={{ marginTop: '1.5rem' }}>Result</h2>
      <p className="muted">
        tau_high {run.params.tau_high} · tau_low {run.params.tau_low} · matchers: {run.params.matchers.map((m) => MATCHERS.find(([k]) => k === m)?.[1]).join(', ')}
        {' '}· disagreement rule {run.params.disagreement_rule ? 'on' : 'off'} · {s.columns} column(s) in {s.seconds}s
      </p>
      <div className="kpis">
        <Stat label="Accepted automatically" value={s.accept} />
        <Stat label="Would ask you" value={s.ask} />
        <Stat label="Rejected automatically" value={s.reject} />
        <Stat label="Differs from live match" value={s.live_available ? s.differs_from_live : '–'}
              hint={s.live_available ? 'Columns whose decision or chosen column is not the same as in the live match' : 'This project has no live match yet'} />
      </div>
      <div className="row" style={{ margin: '1rem 0 0.5rem' }}>
        <label htmlFor="ev-filter" className="muted">Show</label>
        <select id="ev-filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
          {FILTERS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <span className="muted">{rows.length} column(s)</span>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>Global column</th><th>Decision</th><th>Best candidate</th><th>Score</th><th>Name</th><th>Meaning</th><th>Values</th><th>Why</th><th>Live match</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.source}-${r.global}`} className={r.differs ? 'row-ask' : ''}>
                <td><strong>{r.global}</strong>{r.is_key && <span className="key-badge">key</span>}<div className="muted" style={{ fontSize: '0.75rem' }}>from {r.source}</div></td>
                <td><Decision d={r.decision} /></td>
                <td>{r.best || <span className="muted">none</span>}</td>
                <td>{n2(r.score)}</td>
                {MATCHERS.map(([k]) => <td key={k} className={run.params.matchers.includes(k) ? '' : 'muted'}>{n2(r.scores?.[k])}</td>)}
                <td style={{ fontSize: '0.85rem' }}>{r.reason}</td>
                <td>{r.live ? <><Decision d={r.live.decision} />{r.live.column && r.live.column !== r.best && <div className="muted" style={{ fontSize: '0.75rem' }}>{r.live.column}</div>}</> : <span className="muted">–</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted" style={{ fontSize: '0.8rem', marginTop: '0.5rem' }}>
        Scores of switched-off matchers are shown greyed for reference; they do not count. The live match can also differ because it
        uses the LLM rerank, the question budget, learned rules and your answers, which this evaluation leaves out.
      </p>
    </>
  )
}

export default function Evaluation() {
  const ctx = useProject()
  const settings = useFetch('/settings')
  const [pid, setPid] = useState(null)
  const [form, setForm] = useState(null)
  const [runs, setRuns] = useState([])
  const [current, setCurrent] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const projects = ctx?.projects || []
  const project = projects.find((p) => p.id === pid) || null

  useEffect(() => { if (pid == null && ctx?.projectId) setPid(ctx.projectId) }, [ctx?.projectId]) // eslint-disable-line
  // start from the project's own thresholds (its overrides, else Settings)
  useEffect(() => {
    if (!settings.data || !project) return
    const s = { ...settings.data.settings, ...project.params }
    setForm({ tau_high: s.tau_high, tau_low: s.tau_low, disagreement_rule: s.disagreement_rule ?? true,
              matchers: { name: true, meaning: true, values: true } })
    setRuns([]); setCurrent(0); setError('')
  }, [settings.data, pid]) // eslint-disable-line

  async function run() {
    setBusy(true); setError('')
    try {
      const r = await api(`/projects/${pid}/evaluation/sandbox`, { method: 'POST', body: form })
      setRuns((prev) => [r, ...prev].slice(0, 20)); setCurrent(0)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  return (
    <section>
      <h1>Evaluation</h1>
      <p className="muted">
        Try other settings on a project and see how its decisions change. Each run re-decides every column with the thresholds and
        matchers you choose. Nothing is saved and the live match is not affected.
      </p>
      {settings.error && <div className="error" role="alert">{settings.error}</div>}
      {projects.length === 0 ? (
        <div className="empty-state">No project yet. Create one on the Create Project page.</div>
      ) : (
        <>
          <div className="row" style={{ marginBottom: '1rem' }}>
            <label htmlFor="ev-project" className="muted">Project</label>
            <select id="ev-project" value={pid ?? ''} onChange={(e) => setPid(Number(e.target.value))}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
          {form && <Settings form={form} setForm={setForm} busy={busy} onRun={run} error={error} />}
          {runs.length === 0 && !busy && <div className="empty-state">Set the thresholds and matchers, then click “Run evaluation”.</div>}
          <History runs={runs} current={current} onPick={setCurrent} />
          {runs[current] && <Results key={current + '-' + runs.length} run={runs[current]} />}
        </>
      )}
    </section>
  )
}
