import { Link } from 'react-router-dom'

const DATASETS = [
  {
    name: 'Synthea',
    kind: 'Source data · healthcare',
    url: 'https://synthetichealth.github.io/synthea/',
    how: 'Open-source synthetic patient generator. Use its sample CSV export (12 tables such as patients, encounters and observations) as a source.',
    action: 'Upload the CSVs on Schemas → Sources.',
  },
  {
    name: 'Valentine benchmark: Open Data (CIDA projects)',
    kind: 'Source data + global schema · government',
    url: 'https://zenodo.org/records/5084605',
    how: 'Canadian aid project records from the Valentine schema-matching datasets (CC-BY-4.0). The same 51 columns appear with readable names (global schema) and abbreviated names (source).',
    action: 'Import the schema and the CSV on Schemas.',
  },
  {
    name: 'Valentine benchmark: TPC-DI (brokerage prospects)',
    kind: 'Source data + global schema · finance',
    url: 'https://zenodo.org/records/5084605',
    how: 'Potential customers of a brokerage, from the TPC-DI data-integration benchmark as packaged in the Valentine datasets: 22 columns, readable names in the global schema and abbreviated names in the source.',
    action: 'Import the schema and the CSV on Schemas.',
  },
]

export default function Datasets() {
  return (
    <section>
      <h1>Datasets</h1>
      <p className="muted">
        Free data for trying CKMapper. CKMapper never downloads anything by itself: fetch the files yourself, then import
        them on the Schemas page. Ready-made files for all three pairs, with step-by-step instructions, are in
        <code> benchmark_data\ready</code> and <code>benchmark_data\HOW_TO_IMPORT.md</code>.
      </p>
      <div className="grid">
        {DATASETS.map((d) => (
          <div className="card" key={d.name}>
            <span className="status asked">{d.kind}</span>
            <h2 style={{ marginTop: '0.5rem' }}>{d.name}</h2>
            <p>{d.how}</p>
            <p><a href={d.url} target="_blank" rel="noreferrer">{d.url}</a></p>
            <Link className="btn secondary" to="/schemas" style={{ textDecoration: 'none', display: 'inline-block' }}>
              {d.action}
            </Link>
          </div>
        ))}
      </div>
    </section>
  )
}
