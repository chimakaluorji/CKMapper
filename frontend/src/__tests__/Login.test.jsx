import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Login from '../auth/Login.jsx'
import { AuthProvider } from '../auth/AuthContext.jsx'

test('login page shows branding and the dev credentials banner', () => {
  global.fetch = vi.fn().mockResolvedValue({ ok: false, status: 401, json: async () => ({}) })
  render(
    <MemoryRouter>
      <AuthProvider><Login /></AuthProvider>
    </MemoryRouter>,
  )
  expect(screen.getByRole('heading', { name: 'CKMapper' })).toBeInTheDocument()
  expect(screen.getByText(/Human in the Loop by Design/)).toBeInTheDocument()
  expect(screen.getByText(/Development credentials, change before deployment/)).toBeInTheDocument()
})
