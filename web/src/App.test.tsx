import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, test, vi } from 'vitest'

import { askKaizen, getAllowance, getDemoUsers, getProduct, getRecommendations } from './api/client'
import App from './App'

vi.mock('./api/client')

beforeEach(() => {
  window.location.hash = ''
  vi.mocked(getAllowance).mockResolvedValue({ free_available: true, free_used: 0 })
  vi.mocked(getDemoUsers).mockResolvedValue([
    { id: 'shopper-1', label: 'Shopper 1' },
    { id: 'shopper-2', label: 'Shopper 2' },
  ])
  vi.mocked(getRecommendations).mockImplementation(async (user) => ({
    user,
    as_of: '2023-01-01',
    model_version: 'rf-v1',
    percentage_shown: true,
    picks: [
      {
        rank: 1,
        product_id: 'P1',
        product_name: `Pick for ${user}`,
        brand: 'Acme',
        category: 'Headphones & Audio',
        price: 199.99,
        best_match_pct: 72.5,
        decision: 'Buy',
        decision_reason: 'Well rated and steady',
      },
    ],
  }))
})

test("shows the first shopper's picks, and says what the match % means", async () => {
  render(<App />)

  expect(screen.getByRole('heading', { level: 1, name: 'Kaizen' })).toBeInTheDocument()
  expect(await screen.findByText('#1 Pick for shopper-1')).toBeInTheDocument()
  expect(screen.getByText(/based on reviews, not actual purchases/i)).toBeInTheDocument()
  expect(screen.getByText(/the decision is yours/i)).toBeInTheDocument()
})

test('choosing another shopper loads their picks', async () => {
  render(<App />)
  await screen.findByText('#1 Pick for shopper-1')

  fireEvent.change(screen.getByLabelText('Shopping as'), { target: { value: 'shopper-2' } })

  expect(await screen.findByText('#1 Pick for shopper-2')).toBeInTheDocument()
  expect(screen.queryByText('#1 Pick for shopper-1')).not.toBeInTheDocument()
})

test('says so when the API fails', async () => {
  vi.mocked(getDemoUsers).mockRejectedValue(new Error('status 503'))
  render(<App />)

  expect(await screen.findByRole('alert')).toHaveTextContent('status 503')
})

test('opening a product and coming back keeps the chosen shopper', async () => {
  vi.mocked(getProduct).mockReturnValue(new Promise(() => {})) // stays on "Loading"
  render(<App />)
  await screen.findByText('#1 Pick for shopper-1')
  fireEvent.change(screen.getByLabelText('Shopping as'), { target: { value: 'shopper-2' } })
  const link = await screen.findByRole('link', { name: '#1 Pick for shopper-2' })
  expect(link).toHaveAttribute('href', '#/product/P1')

  window.location.hash = '#/product/P1'
  const back = await screen.findByRole('link', { name: 'Back to picks' })
  expect(getProduct).toHaveBeenCalledWith('P1')
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument() // Home is hidden

  window.location.hash = back.getAttribute('href') ?? ''
  expect(await screen.findByRole('combobox')).toHaveValue('shopper-2')
})

test('questions are asked as the chosen shopper', async () => {
  vi.mocked(askKaizen).mockReturnValue(new Promise(() => {}))
  render(<App />)
  await screen.findByText('#1 Pick for shopper-1')
  fireEvent.change(screen.getByLabelText('Shopping as'), { target: { value: 'shopper-2' } })

  window.location.hash = '#/ask'
  fireEvent.click(await screen.findByRole('button', { name: 'What should I buy?' }))
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))

  expect(askKaizen).toHaveBeenCalledWith('What should I buy?', 'shopper-2', '')
})

test('changing page renames the tab and moves focus to the new page', async () => {
  render(<App />)
  await screen.findByText('#1 Pick for shopper-1')
  expect(document.title).toBe('Picks · Kaizen')
  expect(screen.getByRole('main')).not.toHaveFocus() // not on the first load

  window.location.hash = '#/ask'
  await screen.findByRole('button', { name: 'Ask' })
  expect(document.title).toBe('Ask · Kaizen')
  expect(screen.getByRole('main')).toHaveFocus()
})
