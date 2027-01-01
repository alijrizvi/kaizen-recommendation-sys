import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, test, vi } from 'vitest'

import { askKaizen, getAllowance } from './api/client'
import Ask from './Ask'

vi.mock('./api/client')

const answer = { answer: 'Fast Laptop, 4.46 stars.', blocked: false, sources: ['bayesian_rating, as of 2022-12-31'], cost_usd: 0.004, free_used: 0.05 }

function ask(question: string) {
  fireEvent.change(screen.getByLabelText('Your question'), { target: { value: question } })
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
}

beforeEach(() => {
  vi.mocked(getAllowance).mockResolvedValue({ free_available: true, free_used: 0.05 })
  vi.mocked(askKaizen).mockResolvedValue(answer)
})

test('shows the answer, what it was checked against, and the free allowance', async () => {
  render(<Ask user="shopper-1" />)
  ask('Best laptop?')

  expect(await screen.findByText('Fast Laptop, 4.46 stars.')).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Best laptop?' })).toBeInTheDocument()
  expect(screen.getByText(/bayesian_rating, as of 2022-12-31/)).toBeInTheDocument()
  expect(screen.getByText('Free allowance used: 5%')).toBeInTheDocument()
})

test('the key is hidden on screen, sent with the question, and never saved in the browser', async () => {
  render(<Ask user="shopper-1" />)
  const field = screen.getByLabelText('Your OpenAI key (optional)')
  expect(field).toHaveAttribute('type', 'password')
  fireEvent.change(field, { target: { value: ' sk-visitor ' } })
  ask('Best laptop?')

  expect(await screen.findByText('Estimated cost to your key: $0.0040')).toBeInTheDocument()
  expect(askKaizen).toHaveBeenCalledWith('Best laptop?', 'shopper-1', 'sk-visitor')
  expect(JSON.stringify({ ...localStorage, ...sessionStorage }) + document.cookie).not.toContain('sk-visitor')
})

test('explains when the free questions are used up', async () => {
  vi.mocked(getAllowance).mockResolvedValue({ free_available: false, free_used: 1 })
  vi.mocked(askKaizen).mockRejectedValue(new Error('The free questions are used up for now.'))
  render(<Ask user="shopper-1" />)
  ask('Best laptop?')

  expect(await screen.findByRole('alert')).toHaveTextContent('The free questions are used up for now.')
  expect(screen.getByText(/add your own openai key/i)).toBeInTheDocument()
})
