import { fireEvent, render, screen, within } from '@testing-library/react'
import { expect, test, vi } from 'vitest'

import { getProduct } from './api/client'
import type { ProductPage } from './api/client'
import Product from './Product'

vi.mock('./api/client')

const page: ProductPage = {
  product_id: 'P1',
  product_name: 'Quiet Headphones',
  brand: 'Acme',
  category: 'Headphones & Audio',
  price: 199.99,
  as_of: '2023-01-01',
  decision: 'Buy',
  decision_reason: 'Well rated and steady',
  avg_rating: 4.264,
  fair_rating: 4.2,
  review_count: 1234,
  verified_share: 0.914,
  price_percentile: 72.4,
  warnings: [],
  monthly_reviews: [
    { month: '2022-11', reviews: 0 },
    { month: '2022-12', reviews: 48 },
  ],
}

test('shows the numbers, the dated price and the advice', async () => {
  vi.mocked(getProduct).mockResolvedValue(page)
  render(<Product productId="P1" />)

  expect(await screen.findByRole('heading', { name: 'Quiet Headphones' })).toBeInTheDocument()
  expect(screen.getByText('$199.99 as of 2023-01-01')).toBeInTheDocument()
  expect(screen.getByText('Buy')).toBeInTheDocument()
  expect(screen.getByText('4.26 out of 5')).toBeInTheDocument() // exact, never "4.5 stars"
  expect(screen.getByText('1,234')).toBeInTheDocument()
  expect(screen.getByText('91%')).toBeInTheDocument()
  expect(screen.getByText('Costs more than 72% of its category')).toBeInTheDocument()
  expect(screen.getByText(/the decision is yours/i)).toBeInTheDocument()
})

test('every bar in the chart is also in a table', async () => {
  vi.mocked(getProduct).mockResolvedValue(page)
  render(<Product productId="P1" />)
  fireEvent.click(await screen.findByText('Show as a table'))

  const row = screen.getByText('December 2022').closest('tr')
  expect(within(row as HTMLElement).getByText('48')).toBeInTheDocument()
})

test('a flagged product shows why, and no made-up numbers', async () => {
  vi.mocked(getProduct).mockResolvedValue({
    ...page,
    decision: 'Skip',
    decision_reason: 'Suspicious listing',
    avg_rating: null,
    fair_rating: null,
    review_count: null,
    verified_share: null,
    price_percentile: null,
    warnings: ['Priced far below its category.'],
  })
  render(<Product productId="P1" />)

  expect(await screen.findByText('Warning: Priced far below its category.')).toBeInTheDocument()
  expect(screen.getByText(/ratings are hidden because this listing looks suspicious/i)).toBeInTheDocument()
  expect(screen.queryByText('Average rating')).not.toBeInTheDocument()
})

test('says so when the product cannot be loaded', async () => {
  vi.mocked(getProduct).mockRejectedValue(new Error('status 404'))
  render(<Product productId="NOPE" />)

  expect(await screen.findByRole('alert')).toHaveTextContent('status 404')
})
