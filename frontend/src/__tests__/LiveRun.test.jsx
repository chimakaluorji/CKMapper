import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { buildRows } from '../pages/LiveRun.jsx'
import DecisionDialog from '../components/DecisionDialog.jsx'

const ev = (id, kind, extra = {}) => ({ id, kind, ts: '2026-10-09T12:00:00Z', message: `m${id}`, payload: {}, ...extra })

test('feed updates a step in place and links its question', () => {
  const rows = buildRows([
    ev(1, 'log'),
    ev(2, 'step', { step_no: 1, status: 'asked' }),
    ev(3, 'question', { step_no: 1, payload: { question_id: 7 } }),
    ev(4, 'step', { step_no: 1, status: 'accepted', message: 'You accepted it' }),
  ])
  expect(rows).toHaveLength(2)
  expect(rows[1]).toMatchObject({ step_no: 1, status: 'accepted', message: 'You accepted it', question_id: 7 })
})

const question = {
  id: 7, step_no: 3, source: 'clinic_b', reason: 'score between thresholds',
  global: { table: 'person', column: 'birth_date', data_type: 'date', description: 'Date of birth', is_key: false },
  source_columns: [{ table: 'patients', column: 'bd', data_type: 'date' }],
  candidates: [{
    id: 1, source_table: 'patients', source_column: 'bd', data_type: 'date', combined: 0.67, is_top: true,
    scores: { name: 0.85, meaning: 0.45, values: 0.7 }, rationale: 'bd is birth date', samples: ['1990-01-01', '1985-05-05'],
  }],
}

test('decision dialog shows evidence and sends the accepted candidate', async () => {
  const calls = []
  global.fetch = vi.fn(async (url, opts) => {
    calls.push([url, opts?.method, opts?.body])
    const body = opts?.method === 'POST' ? { step_no: 3, status: 'accepted', message: 'ok' } : question
    return { ok: true, status: 200, json: async () => body }
  })
  const onAnswered = vi.fn()
  render(<DecisionDialog questionId={7} onClose={() => {}} onAnswered={onAnswered} />)
  expect(await screen.findByText('person.birth_date')).toBeInTheDocument()
  expect(screen.getByText('patients.bd')).toBeInTheDocument()
  expect(screen.getByText(/bd is birth date/)).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Accept' }))
  await waitFor(() => expect(onAnswered).toHaveBeenCalled())
  const post = calls.find((c) => c[1] === 'POST')
  expect(post[0]).toBe('/api/questions/7/answer')
  expect(JSON.parse(post[2])).toMatchObject({ action: 'accept', source_table: 'patients', source_column: 'bd', clicks: 1 })
})

test('command box sends a free-text command', async () => {
  const calls = []
  global.fetch = vi.fn(async (url, opts) => {
    calls.push([url, opts?.method, opts?.body])
    return { ok: true, status: 200, json: async () => (opts?.method === 'POST' ? {} : question) }
  })
  render(<DecisionDialog questionId={7} onClose={() => {}} onAnswered={() => {}} />)
  await screen.findByText('person.birth_date')
  await userEvent.type(screen.getByLabelText('Command'), 'use bd; it means birth date')
  await userEvent.click(screen.getByRole('button', { name: 'Send' }))
  await waitFor(() => expect(calls.some((c) => c[1] === 'POST')).toBe(true))
  expect(JSON.parse(calls.find((c) => c[1] === 'POST')[2])).toMatchObject({ action: 'command', command: 'use bd; it means birth date' })
})
