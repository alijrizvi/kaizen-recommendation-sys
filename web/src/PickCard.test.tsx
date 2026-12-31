import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'

import type { ProductPick } from './api/client'
import PickCard from './PickCard'

const pick: ProductPick = {
  rank: 1,
  product_id: 'P1',
  product_name: 'Quiet Headphones',
  brand: 'Acme',
  category: 'Headphones & Audio',
  price: 199.99,
  best_match_pct: 72.5,
  decision: 'Strong Buy',
  decision_reason: 'Highly rated, lately too',
}

test('shows the rank, name and brand', () => {
  render(<PickCard pick={pick} asOf="2023-01-01" percentageShown />)

  expect(screen.getByRole('heading', { name: '#1 Quiet Headphones' })).toBeInTheDocument()
  expect(screen.getByText('Acme · Headphones & Audio')).toBeInTheDocument()
})

test('a price always carries its date (INV-04)', () => {
  render(<PickCard pick={pick} asOf="2023-01-01" percentageShown />)

  expect(screen.getByText('$199.99 as of 2023-01-01')).toBeInTheDocument()
})

test('a missing price or brand is handled', () => {
  render(<PickCard pick={{ ...pick, price: null, brand: null }} asOf="2023-01-01" percentageShown />)

  expect(screen.getByText('Price unavailable')).toBeInTheDocument()
  expect(screen.getByText('Unknown brand · Headphones & Audio')).toBeInTheDocument()
})

test('shows the match % only when the API allows it (INV-10)', () => {
  const { rerender } = render(<PickCard pick={pick} asOf="2023-01-01" percentageShown />)
  expect(screen.getByText('72.5% match')).toBeInTheDocument()

  rerender(<PickCard pick={pick} asOf="2023-01-01" percentageShown={false} />)
  expect(screen.queryByText(/% match/)).not.toBeInTheDocument()
})

test('rounds the match % to one decimal', () => {
  render(<PickCard pick={{ ...pick, best_match_pct: 1.2000000000000002 }} asOf="2023-01-01" percentageShown />)

  expect(screen.getByText('1.2% match')).toBeInTheDocument()
})

test('shows the advice with its reason (INV-17)', () => {
  render(<PickCard pick={pick} asOf="2023-01-01" percentageShown />)

  expect(screen.getByText('Strong Buy')).toBeInTheDocument()
  expect(screen.getByText('Highly rated, lately too')).toBeInTheDocument()
})
