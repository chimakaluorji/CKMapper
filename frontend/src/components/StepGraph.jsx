import { useMemo, useState } from 'react'

const FILL = { accepted: '#7a003c', asked: '#fdbf57', rejected: '#5e6a71', reverted: '#d9d9d9' }
const TEXT = { accepted: '#ffffff', asked: '#222222', rejected: '#ffffff', reverted: '#222222' }
const W = 190, H = 46, GX = 70, GY = 22

// Layered layout: a step sits one column to the right of its deepest dependency.
export function layout(nodes) {
  const depth = new Map()
  const byNo = new Map(nodes.map((n) => [n.step_no, n]))
  const d = (n, seen = new Set()) => {
    if (depth.has(n.step_no)) return depth.get(n.step_no)
    if (seen.has(n.step_no)) return 0
    seen.add(n.step_no)
    const v = Math.max(-1, ...n.depends_on.map((p) => (byNo.has(p) ? d(byNo.get(p), seen) : -1))) + 1
    depth.set(n.step_no, v)
    return v
  }
  nodes.forEach((n) => d(n))
  const rows = new Map()
  return nodes.map((n) => {
    const col = depth.get(n.step_no)
    const row = rows.get(col) || 0
    rows.set(col, row + 1)
    return { ...n, x: 16 + col * (W + GX), y: 16 + row * (H + GY) }
  })
}

export default function StepGraph({ nodes, edges }) {
  const [asList, setAsList] = useState(false)
  const placed = useMemo(() => layout(nodes), [nodes])
  const pos = new Map(placed.map((n) => [n.step_no, n]))
  const width = Math.max(...placed.map((n) => n.x + W), 300) + 16
  const height = Math.max(...placed.map((n) => n.y + H), 100) + 16

  if (!nodes.length) return <div className="empty-state">No steps yet. Start a run.</div>
  return (
    <div>
      <div className="row" style={{ marginBottom: '0.75rem' }}>
        <button className="btn secondary" onClick={() => setAsList(!asList)} aria-pressed={asList}>{asList ? 'Show graph' : 'Show as list'}</button>
        <span className="muted">An arrow A → B means B depends on A: reverting A also rolls back B.</span>
      </div>
      {asList ? (
        <ul className="step-list">
          {nodes.map((n) => (
            <li key={n.step_no} className={n.status === 'reverted' ? 'undone' : ''}>
              <strong>#{n.step_no}</strong> {n.label || n.type} — {n.status}
              {n.depends_on.length > 0 && <span className="muted"> · depends on {n.depends_on.map((d) => `#${d}`).join(', ')}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <div className="table-wrap" style={{ padding: '0.5rem', overflowX: 'auto' }}>
          <svg width={width} height={height} role="img" aria-label="Step dependency graph">
            <defs>
              <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M0,0 L10,5 L0,10 z" fill="#5e6a71" />
              </marker>
            </defs>
            {edges.map((e, i) => {
              const a = pos.get(e.from), b = pos.get(e.to)
              if (!a || !b) return null
              const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2
              const mx = (x1 + x2) / 2
              return <path key={i} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`} fill="none" stroke="#5e6a71" strokeWidth="1.5" markerEnd="url(#arrow)" />
            })}
            {placed.map((n) => (
              <g key={n.step_no} transform={`translate(${n.x},${n.y})`}>
                <title>{`#${n.step_no} ${n.message} (${n.status})`}</title>
                <rect width={W} height={H} rx="8" fill={FILL[n.status] || '#ccc'} stroke={n.status === 'reverted' ? '#9a9a9a' : 'none'} strokeDasharray={n.status === 'reverted' ? '4 3' : undefined} />
                <text x="10" y="19" fontSize="12" fontWeight="600" fill={TEXT[n.status] || '#222'} textDecoration={n.status === 'reverted' ? 'line-through' : undefined}>
                  #{n.step_no} {(n.label || n.type).slice(0, 22)}
                </text>
                <text x="10" y="35" fontSize="11" fill={TEXT[n.status] || '#222'}>{n.status}</text>
              </g>
            ))}
          </svg>
        </div>
      )}
    </div>
  )
}
