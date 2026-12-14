import { useState } from 'react'
import { api } from '../api/client.js'
import { useFetch } from '../api/useFetch.js'
import ColumnTable from '../components/ColumnTable.jsx'

function TableBrowser({ tables, emptyHint }) {
  const [filter, setFilter] = useState('')
  const [selected, setSelected] = useState(null)
  if (!tables.length) return <div className="empty-state">{emptyHint}</div>
  const shown = tables.filter((t) => t.table.includes(filter.toLowerCase()))
  const current = tables.find((t) => t.table === selected) || shown[0] || tables[0]
  return (
    <div className="browser">
      <div className="browser-list">
        <input className="search" placeholder={`Filter ${tables.length} tables…`} aria-label="Filter tables"
               value={filter} onChange={(e) => setFilter(e.target.value)} />
        <ul>
          {shown.map((t) => (
            <li key={t.table}>
              <button className={t.table === current.table ? 'active' : ''} onClick={() => setSelected(t.table)}>
                {t.table} <span className="muted">{t.columns.length}</span>
              </button>
            </li>
          ))}
          {!shown.length && <li className="muted" style={{ padding: '0.5rem' }}>No match</li>}
        </ul>
      </div>
      <div className="browser-detail">
        <h2>{current.table}</h2>
        {current.description && <p className="muted">{current.description}</p>}
        <ColumnTable columns={current.columns} />
      </div>
    </div>
  )
}

// One-file CSV import with a result line (descriptions, schema-only sources)
function CsvImport({ title, help, path, extra, onDone }) {
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  async function go() {
    const fd = new FormData()
    fd.append('file', file)
    Object.entries(extra || {}).forEach(([k, v]) => fd.append(k, String(v)))
    setBusy(true); setMsg(null)
    try {
      const r = await api(path, { method: 'POST', body: fd })
      setMsg({ type: 'ok', text: Object.entries(r).map(([k, v]) => `${k}: ${v}`).join(' · ') })
      setFile(null)
      onDone?.()
    } catch (e) { setMsg({ type: 'error', text: e.message }) } finally { setBusy(false) }
  }
  return (
    <div style={{ marginTop: '1rem' }}>
      <strong>{title}</strong> <span className="muted">{help}</span>
      <div className="row" style={{ marginTop: '0.4rem' }}>
        <input type="file" accept=".csv" aria-label={title} onChange={(e) => setFile(e.target.files[0] || null)} />
        <button className="btn secondary" disabled={!file || busy} onClick={go}>{busy ? 'Working…' : 'Import'}</button>
      </div>
      {msg && <div className={msg.type === 'error' ? 'error' : 'banner'} role="status" style={{ marginTop: '0.5rem' }}>{msg.text}</div>}
    </div>
  )
}

function GlobalPanel() {
  const { data, error, loading, reload } = useFetch('/schemas/global')
  const [file, setFile] = useState(null)
  const [replace, setReplace] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState({ type: '', text: '' })

  async function run(action, okText) {
    setBusy(true); setMsg({ type: '', text: '' })
    try {
      const r = await action()
      setMsg({ type: 'ok', text: okText(r) })
      setFile(null)
      await reload()
    } catch (e) {
      setMsg({ type: 'error', text: e.message })
    } finally { setBusy(false) }
  }

  const importDdl = () => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('replace', String(replace))
    return run(() => api('/schemas/global/import', { method: 'POST', body: fd }),
               (r) => `Imported ${r.imported_tables} tables into global_schema (${r.total_tables} tables in total).`)
  }
  const loadDemo = () => run(() => api('/schemas/demo', { method: 'POST' }),
                             () => 'Demo loaded: global person table and source clinic_b (see the Sources tab).')

  return (
    <div>
      <div className="card" style={{ marginBottom: '1rem' }}>
        <h2>Import global schema (DDL file)</h2>
        <p className="muted">
          For example the OHDSI OMOP CDM PostgreSQL DDL file. Its CREATE TABLE statements are read (not run) into the
          schema catalog in MongoDB: tables, columns, types, keys and comments. Each table's data will live in the
          collection <code>global_schema.&lt;table&gt;</code>, every loaded document tagged with <code>load_step_id</code>.
          Several files can be imported one after the other: each adds its tables. Tick <em>Replace</em> to start over.
        </p>
        <div className="row">
          <input type="file" accept=".sql,.ddl,.txt" aria-label="DDL file"
                 onChange={(e) => setFile(e.target.files[0] || null)} />
          <label className="inline"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />
            Replace existing global_schema</label>
          <button className="btn" disabled={!file || busy} onClick={importDdl}>{busy ? 'Working…' : 'Import DDL'}</button>
          <span className="muted">or</span>
          <button className="btn secondary" disabled={busy} onClick={loadDemo}>Load demo data</button>
        </div>
        {msg.text && <div className={msg.type === 'error' ? 'error' : 'banner'} role="status" style={{ marginTop: '0.75rem' }}>{msg.text}</div>}
        <CsvImport title="Descriptions (CSV)" help="columns: table, column, description (leave column empty for a table description). They feed the meaning matcher and the LLM."
                   path="/schemas/descriptions" extra={{ scope: 'global' }} onDone={reload} />
      </div>
      {loading && <p>Loading global schema…</p>}
      {error && <div className="error" role="alert">{error}</div>}
      {!loading && !error && (
        <TableBrowser tables={data?.tables || []}
                      emptyHint="No global schema yet. Import a DDL file above, or load the demo data." />
      )}
    </div>
  )
}

function UploadResults({ results }) {
  return (
    <ul className="results">
      {results.map((r, i) => (
        <li key={i} className={r.status === 'ok' ? 'ok' : 'bad'}>
          <strong>{r.file}</strong>:{' '}
          {r.status === 'ok'
            ? (r.table ? `table ${r.table} created (${r.rows} rows, ${r.columns} columns)` : `${r.tables} table(s) defined, ${r.rows} row(s) added`)
            : r.error}
        </li>
      ))}
    </ul>
  )
}

function SourceDetail({ id, onDeleted, onChanged }) {
  const { data, error, loading, reload } = useFetch(`/sources/${id}`)
  const [files, setFiles] = useState([])
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState(null)
  const [err, setErr] = useState('')

  async function upload() {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    setBusy(true); setErr(''); setResults(null)
    try {
      const r = await api(`/sources/${id}/upload`, { method: 'POST', body: fd })
      setResults(r.results); setFiles([])
      await reload()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  async function reprofile() {
    setBusy(true); setErr('')
    try { await api(`/sources/${id}/profile`, { method: 'POST' }); await reload() }
    catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  async function remove() {
    if (!window.confirm(`Delete source "${data.name}" and its schema ${data.schema_name}? This cannot be undone.`)) return
    try { await api(`/sources/${id}`, { method: 'DELETE' }); onDeleted() }
    catch (e) { setErr(e.message) }
  }

  if (loading && !data) return <p>Loading source…</p>
  if (error) return <div className="error" role="alert">{error}</div>
  return (
    <div>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <div>
          <h2 style={{ marginBottom: 0 }}>{data.name}</h2>
          <span className="muted">schema <code>{data.schema_name}</code>{data.description ? ` · ${data.description}` : ''}</span>
        </div>
        <div className="row">
          <button className="btn secondary" disabled={busy} onClick={reprofile}>Re-profile</button>
          <button className="btn secondary" disabled={busy} onClick={remove}>Delete source</button>
        </div>
      </div>
      <div className="card" style={{ margin: '1rem 0' }}>
        <h2>Upload data</h2>
        <p className="muted">CSV files (one table each, types inferred from the data) or a <code>.sql</code> dump
          (CREATE TABLE / INSERT statements, e.g. from <code>pg_dump --inserts --no-owner</code>; the statements are read,
          never executed). Each table is stored in MongoDB as the collection <code>{data.schema_name}.&lt;table&gt;</code>.</p>
        <div className="row">
          <input type="file" multiple accept=".csv,.sql" aria-label="Source files"
                 onChange={(e) => setFiles([...e.target.files])} />
          <button className="btn" disabled={!files.length || busy} onClick={upload}>{busy ? 'Working…' : `Upload ${files.length || ''} file(s)`}</button>
        </div>
        {err && <div className="error" role="alert" style={{ marginTop: '0.75rem' }}>{err}</div>}
        {results && <UploadResults results={results} />}
        <CsvImport title="Schema only (CSV)" help="columns: table, column, type. Creates empty tables for a source whose values cannot be shared; the name and meaning matchers still work."
                   path={`/sources/${id}/schema`} onDone={reload} />
        <CsvImport title="Descriptions (CSV)" help="columns: table, column, description."
                   path="/schemas/descriptions" extra={{ scope: 'source', source_id: id }} onDone={reload} />
      </div>
      <TableBrowser tables={data.tables} emptyHint="This source has no tables yet. Upload CSV files above." />
    </div>
  )
}

function SourcesPanel() {
  const { data, error, loading, reload } = useFetch('/sources')
  const [selected, setSelected] = useState(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [err, setErr] = useState('')

  async function create(e) {
    e.preventDefault(); setErr('')
    try {
      const s = await api('/sources', { method: 'POST', body: { name, description: description || null } })
      setName(''); setDescription('')
      await reload(); setSelected(s.id)
    } catch (e2) { setErr(e2.message) }
  }

  const sources = data || []
  const activeId = selected ?? sources[0]?.id
  return (
    <div className="browser">
      <div className="browser-list">
        <form onSubmit={create} className="card" style={{ padding: '0.75rem', marginBottom: '0.75rem' }}>
          <div className="field" style={{ marginBottom: '0.5rem' }}>
            <label htmlFor="src-name">New source name</label>
            <input id="src-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. clinic_a" required />
          </div>
          <div className="field" style={{ marginBottom: '0.5rem' }}>
            <label htmlFor="src-desc">Description (optional)</label>
            <input id="src-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>
          {err && <div className="error" role="alert">{err}</div>}
          <button className="btn" type="submit" style={{ width: '100%' }}>Create source</button>
        </form>
        {loading && <p>Loading…</p>}
        {error && <div className="error" role="alert">{error}</div>}
        <ul>
          {sources.map((s) => (
            <li key={s.id}>
              <button className={s.id === activeId ? 'active' : ''} onClick={() => setSelected(s.id)}>{s.name}</button>
            </li>
          ))}
        </ul>
      </div>
      <div className="browser-detail">
        {activeId
          ? <SourceDetail key={activeId} id={activeId} onDeleted={() => { setSelected(null); reload() }} />
          : <div className="empty-state">No sources yet. Create one on the left, or load the demo data on the Global schema tab.</div>}
      </div>
    </div>
  )
}

export default function Schemas() {
  const [tab, setTab] = useState('global')
  return (
    <section>
      <h1>Schemas</h1>
      <p className="muted">The global (target) schema and the source schemas, with column profiles.</p>
      <div className="tabs" role="tablist">
        {[['global', 'Global schema'], ['sources', 'Sources']].map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>
      {tab === 'global' ? <GlobalPanel /> : <SourcesPanel />}
    </section>
  )
}
