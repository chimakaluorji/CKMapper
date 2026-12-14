import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Evaluation from '../pages/Evaluation.jsx'

vi.mock('../state/ProjectContext.jsx', () => ({
  useProject: () => ({ projects: [{ id: 1, name: 'Map One', params: { tau_high: 0.8 } }, { id: 2, name: 'Other', params: {} }], projectId: 1 }),
}))

const RESULT = (params) => ({
  params: { matchers: ['name', 'meaning', 'values'], disagreement_rule: true, ...params },
  summary: { accept: 1, ask: 1, reject: 0, columns: 2, differs_from_live: 1, live_available: true, seconds: 0.4 },
  rows: [
    { global: 'cida_project.fiscal_year', source: 'open_data', is_key: false, decision: 'accept', reason: 'score 0.62 >= 0.60 and matchers agree',
      best: 'projects.fis_ye', score: 0.62, scores: { name: 0.64, meaning: 0.61, values: 0.7 }, live: { decision: 'ask', column: 'projects.fis_ye' }, differs: true },
    { global: 'cida_project.sector_id', source: 'open_data', is_key: false, decision: 'ask', reason: 'matchers disagree on the best candidate',
      best: 'projects.sector_id', score: 0.71, scores: { name: 1, meaning: 0.78, values: 0.36 }, live: { decision: 'ask', column: 'projects.sector_id' }, differs: false },
  ],
})

function mockFetch(calls) {
  global.fetch = vi.fn(async (url, opts = {}) => {
    calls.push([url, opts.method || 'GET', opts.body])
    let body = {}
    if (url === '/api/settings') body = { settings: { tau_high: 0.85, tau_low: 0.3, disagreement_rule: true } }
    if (url.endsWith('/evaluation/sandbox')) body = RESULT({ tau_high: JSON.parse(opts.body).tau_high, tau_low: JSON.parse(opts.body).tau_low })
    return { ok: true, status: 200, json: async () => body }
  })
}

test('starts from the project thresholds and shows no answer key', async () => {
  mockFetch([])
  render(<Evaluation />)
  expect(await screen.findByLabelText('tau_high (accept at or above)')).toHaveValue(0.8)     // project override
  expect(screen.getByLabelText('tau_low (reject below)')).toHaveValue(0.3)                    // from Settings
  expect(screen.queryByText(/answer key/i)).not.toBeInTheDocument()
})

test('runs with the chosen thresholds and matchers and compares with the live match', async () => {
  const calls = []
  mockFetch(calls)
  render(<Evaluation />)
  const th = await screen.findByLabelText('tau_high (accept at or above)')
  await userEvent.clear(th); await userEvent.type(th, '0.6')
  await userEvent.click(screen.getByLabelText('Values'))
  await userEvent.click(screen.getByRole('button', { name: 'Run evaluation' }))
  expect(await screen.findByText('cida_project.fiscal_year')).toBeInTheDocument()
  const sent = JSON.parse(calls.find((c) => c[0].endsWith('/evaluation/sandbox'))[2])
  expect(sent).toMatchObject({ tau_high: 0.6, tau_low: 0.3, matchers: { name: true, meaning: true, values: false } })
  expect(calls.find((c) => c[0].endsWith('/evaluation/sandbox'))[0]).toBe('/api/projects/1/evaluation/sandbox')

  await userEvent.selectOptions(screen.getByLabelText('Show'), 'differs')
  await waitFor(() => expect(screen.queryByText('cida_project.sector_id')).not.toBeInTheDocument())
  expect(screen.getByText('cida_project.fiscal_year')).toBeInTheDocument()
})

test('refuses tau_low above tau_high', async () => {
  mockFetch([])
  render(<Evaluation />)
  const tl = await screen.findByLabelText('tau_low (reject below)')
  await userEvent.clear(tl); await userEvent.type(tl, '0.9')
  expect(screen.getByText('tau_low must be smaller than tau_high.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Run evaluation' })).toBeDisabled()
})
