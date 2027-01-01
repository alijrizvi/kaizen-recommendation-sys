// The only file that talks to the Kaizen API. Types come from the generated contract.
import type { components } from './types'

type Schemas = components['schemas']
export type DemoUser = Schemas['DemoUser']
export type ProductPick = Schemas['Pick'] // "Pick" alone is already a built-in TypeScript type
export type Recommendations = Schemas['Recommendations']
export type ProductPage = Schemas['ProductPage']
export type MonthlyReviews = Schemas['MonthlyReviews']
export type Allowance = Schemas['Allowance']
export type AskAnswer = Schemas['AskAnswer']

/** The public demo (`npm run build:demo`) has no server: it reads the demo API's answers from files. */
export const IS_DEMO = import.meta.env.MODE === 'demo'

async function get<T>(path: string): Promise<T> {
  const response = await fetch(IS_DEMO ? `${import.meta.env.BASE_URL}demo${path}.json` : `/api${path}`)
  if (response.status === 404) throw new Error("Kaizen doesn't know that one.")
  if (!response.ok) throw new Error(`The Kaizen API answered with status ${response.status}. Please try again.`)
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

export function getAllowance(): Promise<Allowance> {
  return get('/ask/allowance')
}

/** The visitor's key travels in a header for this one request; it is never saved in the browser. */
export async function askKaizen(question: string, user: string | null, key: string): Promise<AskAnswer> {
  if (IS_DEMO) return demoAnswer(question, user)
  const response = await fetch('/api/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(key && { 'X-Visitor-Key': key }) },
    body: JSON.stringify({ question, user }),
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    // The API explains itself in `detail`; anything else gets a general message.
    const detail = (body as { detail?: unknown } | null)?.detail
    throw new Error(typeof detail === 'string' ? detail : 'That question could not be answered. Please try again.')
  }
  return body as AskAnswer
}

async function demoAnswer(question: string, user: string | null): Promise<AskAnswer> {
  const answers = await get<Record<string, Record<string, AskAnswer>>>('/ask')
  const answer = answers[user ?? '']?.[question]
  if (!answer) throw new Error('This online demo can only answer the three example questions.')
  return answer
}
