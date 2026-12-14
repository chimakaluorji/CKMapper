import { render, screen } from '@testing-library/react'
import ColumnTable from '../components/ColumnTable.jsx'

const profile = {
  null_rate: 0.1, distinct_count: 5, distinct_ratio: 0.5, min: '1', max: '9',
  format: { pattern: '9', coverage: 1 }, samples: ['1', '2', '3', '4', '5', '6', '7'],
}

test('shows profile stats, key badge and collapses long sample lists', () => {
  render(<ColumnTable columns={[{ name: 'pt_no', data_type: 'integer', is_key: true, profile }]} />)
  expect(screen.getByText('pt_no')).toBeInTheDocument()
  expect(screen.getByText('key')).toBeInTheDocument()
  expect(screen.getByText('10.0%')).toBeInTheDocument()
  expect(screen.getByText('show all 7')).toBeInTheDocument()
})

test('global columns show descriptions instead of profiles', () => {
  render(<ColumnTable columns={[{ name: 'birth_date', data_type: 'date', description: 'Date of birth' }]} />)
  expect(screen.getByText('Date of birth')).toBeInTheDocument()
  expect(screen.queryByText('Nulls')).not.toBeInTheDocument()
})
