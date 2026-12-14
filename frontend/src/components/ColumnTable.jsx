import { useState } from 'react'

const pct = (x) => `${(x * 100).toFixed(x > 0 && x < 0.01 ? 2 : 1)}%`

function Samples({ values }) {
  const [all, setAll] = useState(false)
  if (!values?.length) return <span className="muted">no values</span>
  const shown = all ? values : values.slice(0, 5)
  return (
    <span>
      {shown.map((v) => <code key={v} className="chip">{v}</code>)}
      {values.length > 5 && (
        <button className="link-btn" onClick={() => setAll(!all)}>
          {all ? 'show fewer' : `show all ${values.length}`}
        </button>
      )}
    </span>
  )
}

// Columns of one table. With profiles (sources) it also shows nulls, distinct values, range and samples.
export default function ColumnTable({ columns }) {
  const profiled = columns.some((c) => c.profile)
  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th>Column</th><th>Type</th>
            {profiled ? (<><th>Nulls</th><th>Distinct</th><th>Range</th><th>Format</th><th>Sample values</th></>)
                      : <th>Description</th>}
          </tr>
        </thead>
        <tbody>
          {columns.map((c) => {
            const p = c.profile
            return (
              <tr key={c.name}>
                <td>
                  <strong>{c.name}</strong>
                  {c.is_key && <span className="key-badge" title="Key column: asked about first">key</span>}
                </td>
                <td>{c.data_type}</td>
                {profiled ? (
                  p ? (<>
                    <td>{pct(p.null_rate)}</td>
                    <td>{p.distinct_count} <span className="muted">({pct(p.distinct_ratio)})</span></td>
                    <td>{p.min != null ? `${p.min} → ${p.max}` : <span className="muted">n/a</span>}</td>
                    <td>{p.format ? <code>{p.format.pattern}</code> : '–'}</td>
                    <td><Samples values={p.samples} /></td>
                  </>) : <td colSpan={5} className="muted">Not profiled yet</td>
                ) : (
                  <td>{c.description || <span className="muted">–</span>}</td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
