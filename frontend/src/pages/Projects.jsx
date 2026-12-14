import { useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'
import { useProject } from '../state/ProjectContext.jsx'

function ProjectForm({ initial, tables, sources, onSaved, onCancel }) {
  const [f, setF] = useState({
    name: initial?.name || '', description: initial?.description || '',
    global_tables: initial?.global_tables || [], source_ids: initial?.source_ids || [],
    params: initial?.params || {},
  })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const toggle = (k, v) => setF({ ...f, [k]: f[k].includes(v) ? f[k].filter((x) => x !== v) : [...f[k], v] })
  const param = (k) => (e) => setF({ ...f, params: { ...f.params, [k]: e.target.value === '' ? undefined : Number(e.target.value) } })

  async function save(e) {
    e.preventDefault(); setBusy(true); setErr('')
    try {
      const saved = await api(initial ? `/projects/${initial.id}` : '/projects', { method: initial ? 'PUT' : 'POST', body: f })
      onSaved(saved)
    } catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return (
    <form className="card" onSubmit={save}>
      <h2>{initial ? 'Edit project' : 'New project'}</h2>
      {err && <div className="error" role="alert">{err}</div>}
      <div className="field"><label htmlFor="pname">Name</label>
        <input id="pname" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
      <div className="field"><label htmlFor="pdesc">Description</label>
        <input id="pdesc" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></div>
      <fieldset className="checks"><legend>Global tables <span className="muted">(none ticked = all)</span></legend>
        {tables.length === 0 && <span className="muted">No global schema yet. Import one on the Schemas page.</span>}
        {tables.map((t) => (
          <label key={t} className="inline"><input type="checkbox" checked={f.global_tables.includes(t)} onChange={() => toggle('global_tables', t)} /> {t}</label>
        ))}
      </fieldset>
      <fieldset className="checks"><legend>Sources</legend>
        {sources.length === 0 && <span className="muted">No sources yet. Create one on the Schemas page.</span>}
        {sources.map((s) => (
          <label key={s.id} className="inline"><input type="checkbox" checked={f.source_ids.includes(s.id)} onChange={() => toggle('source_ids', s.id)} /> {s.name}</label>
        ))}
      </fieldset>
      <details>
        <summary>Parameter overrides (empty = use Settings)</summary>
        <div className="row" style={{ marginTop: '0.75rem' }}>
          {[['tau_high', 'tau_high', 0.01], ['tau_low', 'tau_low', 0.01], ['top_k', 'Top-k', 1], ['question_budget', 'Question budget', 1], ['sample_values', 'Samples', 1]].map(([k, label, step]) => (
            <div className="field" key={k} style={{ width: 130 }}>
              <label htmlFor={`o-${k}`}>{label}</label>
              <input id={`o-${k}`} type="number" step={step} value={f.params[k] ?? ''} onChange={param(k)} />
            </div>
          ))}
        </div>
      </details>
      <div className="row" style={{ marginTop: '1rem' }}>
        <button className="btn" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save project'}</button>
        <button className="btn secondary" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function ProjectCard({ p, srcName, inUse, onEdit, onDelete }) {
  const overrides = Object.entries(p.params || {})
  const tables = p.global_tables.length ? p.global_tables : null
  return (
    <div className="card project-card" style={inUse ? { boxShadow: 'inset 0 4px 0 var(--mac-gold)' } : undefined}>
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'baseline' }}>
        <h2 style={{ margin: 0 }}>{p.name}</h2>
        {inUse && <span className="pill">Current project</span>}
      </div>
      {p.description && <p style={{ margin: '0.5rem 0 0' }}>{p.description}</p>}
      <dl className="project-facts">
        <dt>Global tables</dt>
        <dd>{tables ? (tables.length > 6 ? `${tables.slice(0, 6).join(', ')} +${tables.length - 6} more` : tables.join(', ')) : 'all'}</dd>
        <dt>Sources</dt>
        <dd>{p.source_ids.map(srcName).join(', ') || 'none'}</dd>
        <dt>Parameters</dt>
        <dd>{overrides.length ? overrides.map(([k, v]) => `${k} = ${v ?? 'no limit'}`).join(', ') : 'Settings defaults'}</dd>
      </dl>
      <div className="row" style={{ marginTop: 'auto', paddingTop: '1rem' }}>
        <button className="btn secondary" onClick={onEdit}>Edit</button>
        <button className="btn secondary" onClick={onDelete}>Delete</button>
      </div>
    </div>
  )
}

export default function Projects() {
  const projects = useFetch('/projects')
  const global = useFetch('/schemas/global')
  const sources = useFetch('/sources')
  const [editing, setEditing] = useState(null) // null | 'new' | project id
  const ctx = useProject()
  // keep the top-bar project list in step with this page
  const refreshAll = async (selectId) => {
    projects.reload()
    await ctx?.reloadProjects()
    if (selectId) ctx?.setProjectId(selectId)
  }

  const list = projects.data || []
  const tables = (global.data?.tables || []).map((t) => t.table)
  const srcName = (id) => sources.data?.find((s) => s.id === id)?.name || `#${id}`
  const editedProject = typeof editing === 'number' ? list.find((p) => p.id === editing) : null

  async function remove(p) {
    if (!window.confirm(`Delete project "${p.name}" and its matching results?`)) return
    await api(`/projects/${p.id}`, { method: 'DELETE' })
    if (editing === p.id) setEditing(null)
    refreshAll()
  }

  return (
    <section>
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
        <h1 style={{ margin: 0 }}>Create Project</h1>
        <button className="btn" onClick={() => setEditing('new')} disabled={editing === 'new'}>New Project</button>
      </div>
      <p className="muted">A project picks global tables and sources, and may override the default parameters. Matching happens on the Create Live Match page.</p>
      {projects.error && <div className="error" role="alert">{projects.error}</div>}

      {editing === 'new' && (
        <div style={{ marginBottom: '1.25rem' }}>
          <ProjectForm tables={tables} sources={sources.data || []} onCancel={() => setEditing(null)}
                       onSaved={(p) => { setEditing(null); refreshAll(p.id) }} />
        </div>
      )}
      {editedProject && (
        <div style={{ marginBottom: '1.25rem' }}>
          <ProjectForm key={editedProject.id} initial={editedProject} tables={tables} sources={sources.data || []}
                       onCancel={() => setEditing(null)} onSaved={() => { setEditing(null); refreshAll() }} />
        </div>
      )}

      {projects.loading && !projects.data && <p>Loading…</p>}
      {!projects.loading && list.length === 0 && editing !== 'new' && (
        <div className="empty-state">No projects yet. Click “New Project”. (Load the demo on the Schemas page first for a ready-made example.)</div>
      )}
      {list.length > 0 && (
        <div className="grid">
          {list.map((p) => (
            <ProjectCard key={p.id} p={p} srcName={srcName} inUse={p.id === ctx?.projectId}
                         onEdit={() => { setEditing(p.id); window.scrollTo({ top: 0, behavior: 'smooth' }) }}
                         onDelete={() => remove(p)} />
          ))}
        </div>
      )}
    </section>
  )
}
