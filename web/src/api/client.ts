// The only file that talks to the Kaizen API. Types come from the generated contract.
import type { components } from './types'

type Schemas = components['schemas']
export type DemoUser = Schemas['DemoUser']
export type ProductPick = Schemas['Pick'] // "Pick" alone is already a built-in TypeScript type
export type Recommendations = Schemas['Recommendations']
export type ProductPage = Schemas['ProductPage']
export type MonthlyReviews = Schemas['MonthlyReviews']

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`)
  if (!response.ok) throw new Error(`The Kaizen API answered with status ${response.status}.`)
  return (await response.json()) as T
}

export async function getDemoUsers(): Promise<DemoUser[]> {
  return (await get<Schemas['DemoUsers']>('/demo-users')).users
}

export function getRecommendations(user: string): Promise<Recommendations> {
  return get(`/recommendations/${encodeURIComponent(user)}`)
}

export function getProduct(productId: string): Promise<ProductPage> {
  return get(`/products/${encodeURIComponent(productId)}`)
}
