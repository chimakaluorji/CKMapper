import { useEffect, useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'

const MATCHERS = ['name', 'meaning', 'values']
const MATCHER_HELP = {
  name: 'Name: how alike the identifiers look (fuzzy text, initials, abbreviations)',
  meaning: 'Meaning: sentence-embedding similarity of name, type, description and example values',
  values: 'Values: type compatibility, key-likeness and value shape/overlap',
}

function validate(f) {
  const errs = []
  if (!(f.tau_low < f.tau_high)) errs.push('tau_low must be smaller than tau_high.')
  if (f.tau_high > 1 || f.tau_low < 0) errs.push('Thresholds must be between 0 and 1.')
  if (!(f.top_k >= 1)) errs.push('Top-k must be at least 1.')
  if (MATCHERS.every((m) => !(Number(f.weights[m]) > 0))) errs.push('At least one matcher weight must be above 0.')
  return errs
}

export default function Settings() {
  const { data, error, loading, reload } = useFetch('/settings')
  const [form, setForm] = useState(null)
  const [unlimited, setUnlimited] = useState(false)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const [test, setTest] = useState(null)

  useEffect(() => {
    if (data) {
      setForm(data.settings)
      setUnlimited(data.settings.question_budget === null)
    }
  }, [data])

  if (loading && !form) return <p>Loading settings…</p>
  if (error) return <div className="error" role="alert">{error}</div>
  if (!form) return null

  const set = (k, v) => setForm({ ...form, [k]: v })
  const num = (k) => (e) => set(k, e.target.value === '' ? '' : Number(e.target.value))
  const errs = validate(form)
  if (!unlimited && (form.question_budget === '' || form.question_budget === null || !(form.question_budget >= 0))) {
    errs.push('Enter a question budget (0 or more), or tick No limit.')
  }
  const keys = data.api_keys_configured

  async function save(e) {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      await api('/settings', { method: 'PUT', body: { ...form, question_budget: unlimited ? null : Number(form.question_budget) } })
      setMsg({ type: 'ok', text: 'Settings saved.' })
      reload()
    } catch (err) { setMsg({ type: 'error', text: err.message }) } finally { setBusy(false) }
  }

  async function testLlm() {
    setTest({ pending: true })
    try { setTest(await api('/settings/test-llm', { method: 'POST' })) }
    catch (err) { setTest({ ok: false, error: err.message }) }
  }

  const field = (id, label, input, help) => (
    <div className="field" key={id}>
      <label htmlFor={id}>{label}</label>
      {input}
      {help && <span className="muted" style={{ fontSize: '0.8rem' }}>{help}</span>}
    </div>
  )

  return (
    <section>
      <h1>Settings</h1>
      <p className="muted">Defaults for every project. A project can override the thresholds, top-k, budget, samples and weights.</p>
      <form onSubmit={save}>
        <div className="grid">
          <div className="card">
            <h2>LLM</h2>
            {field('provider', 'Provider',
              <select id="provider" value={form.llm_provider} onChange={(e) => set('llm_provider', e.target.value)}>
                <option value="anthropic">Claude (Anthropic)</option>
                <option value="openai">ChatGPT (OpenAI)</option>
                <option value="openrouter">OpenRouter (e.g. NVIDIA Nemotron)</option>
                <option value="stub">None (use matcher scores only)</option>
              </select>)}
            {field('model', 'Model name', <input id="model" value={form.llm_model} onChange={(e) => set('llm_model', e.target.value)} />)}
            <p>
              API keys (stored only in <code>backend/.env</code>):{' '}
              <span className={`status ${keys.anthropic ? 'accepted' : 'rejected'}`}>Anthropic {keys.anthropic ? 'set' : 'missing'}</span>{' '}
              <span className={`status ${keys.openai ? 'accepted' : 'rejected'}`}>OpenAI {keys.openai ? 'set' : 'missing'}</span>{' '}
              <span className={`status ${keys.openrouter ? 'accepted' : 'rejected'}`}>OpenRouter {keys.openrouter ? 'set' : 'missing'}</span>
            </p>
            {field('temp', 'Temperature', <input id="temp" type="number" min="0" max="1" step="0.1" value={form.temperature} onChange={num('temperature')} />, 'Keep at 0 for repeatable results.')}
            {field('pin', 'Price per million input tokens (USD)', <input id="pin" type="number" min="0" step="0.01" value={form.price_in_per_mtok} onChange={num('price_in_per_mtok')} />, 'Used only to estimate cost. Take it from your provider’s price list; 0 means cost is not tracked.')}
            {field('pout', 'Price per million output tokens (USD)', <input id="pout" type="number" min="0" step="0.01" value={form.price_out_per_mtok} onChange={num('price_out_per_mtok')} />)}
            <button type="button" className="btn secondary" onClick={testLlm} disabled={test?.pending}>
              {test?.pending ? 'Testing…' : 'Test LLM connection'}
            </button>
            {test && !test.pending && (
              <div className={test.ok ? 'banner' : 'error'} role="status" style={{ marginTop: '0.75rem' }}>
                {test.ok ? `Connected. Model replied “${test.reply}” (${test.tokens_in} in / ${test.tokens_out} out tokens).` : test.error}
              </div>
            )}
            <p className="muted" style={{ fontSize: '0.8rem' }}>Tests use the saved settings, so save first.</p>
          </div>

          <div className="card">
            <h2>Deferral policy</h2>
            {field('th', 'tau_high (accept at or above)', <input id="th" type="number" min="0" max="1" step="0.01" value={form.tau_high} onChange={num('tau_high')} />, 'Accepted only if the matchers also agree on the top candidate.')}
            {field('tl', 'tau_low (reject below)', <input id="tl" type="number" min="0" max="1" step="0.01" value={form.tau_low} onChange={num('tau_low')} />, 'Between tau_low and tau_high the agent asks you.')}
            {field('topk', 'Top-k shortlist', <input id="topk" type="number" min="1" max="50" value={form.top_k} onChange={num('top_k')} />)}
            {field('budget', 'Question budget per source',
              <div className="row">
                <input id="budget" type="number" min="0" disabled={unlimited} value={unlimited ? '' : form.question_budget} onChange={num('question_budget')} />
                <label className="inline"><input type="checkbox" checked={unlimited} onChange={(e) => {
                  setUnlimited(e.target.checked)
                  if (!e.target.checked && !(form.question_budget >= 0 && form.question_budget !== null && form.question_budget !== '')) set('question_budget', 25)
                }} /> No limit</label>
              </div>, 'No limit by default: you are asked about every uncertain column. Untick to set a cap; uncertain columns beyond it are decided automatically and marked as such.')}
            {field('samples', 'Sample values per column', <input id="samples" type="number" min="0" max="1000" value={form.sample_values} onChange={num('sample_values')} />, 'Used for profiling. The LLM sees at most 20 of them per column (fewer if this is set lower).')}
            <label className="inline">
              <input type="checkbox" checked={form.disagreement_rule} onChange={(e) => set('disagreement_rule', e.target.checked)} />
              Disagreement rule: always ask when matchers pick different candidates
            </label>
            <label className="inline" style={{ marginTop: '0.6rem' }}>
              <input type="checkbox" checked={form.llm_cache} onChange={(e) => set('llm_cache', e.target.checked)} />
              Reuse stored LLM replies for identical requests (reproducible, no repeat cost)
            </label>
          </div>

          <div className="card">
            <h2>Matcher weights</h2>
            <p className="muted">Equal by default. Set a weight to 0 to switch a matcher off for the live match. To try this without affecting anything, use the Evaluation page.</p>
            {MATCHERS.map((m) => field(`w-${m}`, MATCHER_HELP[m],
              <input id={`w-${m}`} type="number" min="0" step="0.1" value={form.weights[m]}
                     onChange={(e) => set('weights', { ...form.weights, [m]: e.target.value === '' ? '' : Number(e.target.value) })} />))}
          </div>
        </div>
        {errs.length > 0 && <div className="error" role="alert" style={{ marginTop: '1rem' }}>{errs.map((x) => <div key={x}>{x}</div>)}</div>}
        {msg && <div className={msg.type === 'error' ? 'error' : 'banner'} role="status" style={{ marginTop: '1rem' }}>{msg.text}</div>}
        <button className="btn" type="submit" disabled={busy || errs.length > 0} style={{ marginTop: '1rem' }}>
          {busy ? 'Saving…' : 'Save settings'}
        </button>
      </form>
      <ResetCard />
    </section>
  )
}

// Danger zone: put the database back to a fresh install (only the login accounts are kept).
function ResetCard() {
  const [word, setWord] = useState('')
  const [state, setState] = useState(null)

  async function reset() {
    if (!window.confirm('Delete ALL data and go back to a fresh install? This cannot be undone.')) return
    setState({ pending: true })
    try {
      const r = await api('/settings/reset', { method: 'POST', body: { confirm: word } })
      setState({ ok: true, text: `Reset done: ${r.dropped} collections deleted. Reloading…` })
      try { localStorage.removeItem('ckmapper.project') } catch { /* storage unavailable: fine */ }
      setTimeout(() => window.location.assign('/'), 1200)
    } catch (err) { setState({ ok: false, text: err.message }) }
  }

  return (
    <div className="card" style={{ marginTop: '2rem', borderColor: '#C8102E', borderWidth: 2 }}>
      <h2 style={{ color: '#C8102E' }}>Reset everything</h2>
      <p>
        Puts the app back to its initial state, as on the very first start. This <strong>permanently deletes</strong>:
        the global schema and every source with all their imported tables and rows, projects, runs, steps, questions,
        decisions, mappings and rules, loads (and the loaded rows), reverts, the LLM call log
        and reply cache, and your saved settings (they return to the defaults).
      </p>
      <p className="muted">Kept: your login account. A run that is running or paused must be stopped first.</p>
      <div className="field">
        <label htmlFor="reset-word">Type RESET to confirm</label>
        <input id="reset-word" value={word} onChange={(e) => setWord(e.target.value)} autoComplete="off" />
      </div>
      <button type="button" className="btn" style={{ background: '#C8102E' }}
              disabled={word !== 'RESET' || state?.pending || state?.ok} onClick={reset}>
        {state?.pending ? 'Resetting…' : 'Reset everything'}
      </button>
      {state && !state.pending && (
        <div className={state.ok ? 'banner' : 'error'} role="status" style={{ marginTop: '0.75rem' }}>{state.text}</div>
      )}
    </div>
  )
}
