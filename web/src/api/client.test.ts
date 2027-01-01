import { afterEach, expect, test, vi } from 'vitest'

import { askKaizen, getDemoUsers, getRecommendations } from './client'

afterEach(() => vi.unstubAllGlobals())

test('unwraps the list of demo users', async () => {
  const users = [{ id: 'shopper-1', label: 'Shopper 1' }]
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ users }))
  vi.stubGlobal('fetch', fetchMock)

  expect(await getDemoUsers()).toEqual(users)
  expect(fetchMock).toHaveBeenCalledWith('/api/demo-users')
})

test('an error status becomes an error, not empty data', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 503 })))

  await expect(getRecommendations('shopper-1')).rejects.toThrow('503')
})

test('sends the key as a header, never in the address, and shows the reason for a refusal', async () => {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ detail: 'Add your own key.' }, { status: 402 }))
  vi.stubGlobal('fetch', fetchMock)

  await expect(askKaizen('Best laptop?', null, 'sk-visitor')).rejects.toThrow('Add your own key.')
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
  expect(url).toBe('/api/ask')
  expect(init.headers).toMatchObject({ 'X-Visitor-Key': 'sk-visitor' })
  expect(init.body).not.toContain('sk-visitor')
})
