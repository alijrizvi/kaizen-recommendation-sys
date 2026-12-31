import { afterEach, expect, test, vi } from 'vitest'

import { getDemoUsers, getRecommendations } from './client'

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
