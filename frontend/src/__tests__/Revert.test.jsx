import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RevertDialog from '../components/RevertDialog.jsx'
import { layout } from '../components/StepGraph.jsx'

const PREVIEW = {
  rollback: [{ step_no: 3, type: 'map_column', status: 'accepted', message: 'birth_date ← adm_dt' },
             { step_no: 5, type: 'load', status: 'accepted', message: 'x' }],
  keep: [{ step_no: 2, type: 'map_column', status: 'accepted', message: 'gender' }, { step_no: 4, type: 'map_column', status: 'accepted', message: 'y' }],
}

function mockApi(calls) {
  global.fetch = vi.fn(async (url, opts = {}) => {
    calls.push([url, opts.method || 'GET', opts.body])
    let body = PREVIEW
    if (url.endsWith('/revert')) body = { id: 9, reverted_steps: [3, 5], kept_steps: [2, 4] }
    if (url.endsWith('/feedback')) body = { run: { id: 12, status: 'running' }, rules: [] }
    return { ok: true, status: 200, json: async () => body }
  })
}

test('revert dialog previews the cascade, reverts, then asks why and sends the answer', async () => {
  const calls = []
  mockApi(calls)
  const onDone = vi.fn()
  render(<RevertDialog projectId={1} stepNo={3} onClose={() => {}} onDone={onDone} />)

  expect(await screen.findByText('These steps will roll back: 3, 5.')).toBeInTheDocument()
  expect(screen.getByText('These stay: 2, 4.')).toBeInTheDocument()

  await userEvent.click(screen.getByLabelText(/Full rollback after this step/))
  await waitFor(() => expect(calls.some((c) => c[0].includes('mode=full'))).toBe(true))

  await userEvent.click(screen.getByRole('button', { name: 'Revert' }))
  expect(await screen.findByText('Why did you revert?')).toBeInTheDocument()

  await userEvent.type(screen.getByLabelText('What should it do instead?'), 'use bd')
  await userEvent.click(screen.getByRole('button', { name: /Save rule and re-run/ }))
  await waitFor(() => expect(onDone).toHaveBeenCalled())

  const revertCall = calls.find((c) => c[0].endsWith('/revert'))
  expect(JSON.parse(revertCall[2])).toEqual({ mode: 'full' })
  const fb = JSON.parse(calls.find((c) => c[0].endsWith('/reverts/9/feedback'))[2])
  expect(fb).toMatchObject({ reason_type: 'wrong_match', instruction: 'use bd', rerun: true })
})

test('reverting only a load (no column mapping) skips the why question', async () => {
  const calls = []
  mockApi(calls)
  const prevLoad = { rollback: [{ step_no: 5, type: 'load', status: 'accepted', message: 'Loaded 50 rows' }], keep: [] }
  global.fetch = vi.fn(async (url, opts = {}) => {
    calls.push([url, opts.method || 'GET'])
    const body = url.endsWith('/revert') ? { id: 9, reverted_steps: [5], kept_steps: [] } : prevLoad
    return { ok: true, status: 200, json: async () => body }
  })
  const onDone = vi.fn()
  render(<RevertDialog projectId={1} stepNo={5} onClose={() => {}} onDone={onDone} />)
  await screen.findByText('These steps will roll back: 5.')
  await userEvent.click(screen.getByRole('button', { name: 'Revert' }))
  await waitFor(() => expect(onDone).toHaveBeenCalled())
  expect(screen.queryByText('Why did you revert?')).not.toBeInTheDocument()
})

test('graph layout puts a step one column right of its dependency', () => {
  const nodes = [
    { step_no: 1, depends_on: [] }, { step_no: 2, depends_on: [1] }, { step_no: 3, depends_on: [1] }, { step_no: 4, depends_on: [3] },
  ]
  const by = Object.fromEntries(layout(nodes).map((n) => [n.step_no, n]))
  expect(by[2].x).toBeGreaterThan(by[1].x)
  expect(by[4].x).toBeGreaterThan(by[3].x)
  expect(by[2].x).toBe(by[3].x)
  expect(by[2].y).not.toBe(by[3].y)
})
