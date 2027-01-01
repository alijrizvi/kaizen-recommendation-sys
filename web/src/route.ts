// Three pages, so the address after "#" is enough: no routing library needed.
//   #/product/B0123 -> that product;  #/ask -> Ask;  anything else -> Home
import { useSyncExternalStore } from 'react'

const PREFIX = '#/product/'

export function productLink(productId: string): string {
  return PREFIX + encodeURIComponent(productId)
}

function productIdFrom(hash: string): string | null {
  if (!hash.startsWith(PREFIX)) return null
  try {
    return decodeURIComponent(hash.slice(PREFIX.length)) || null
  } catch {
    return null // a badly typed address, such as "%zz"
  }
}

function subscribe(onChange: () => void) {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

export type Route = { page: 'home' } | { page: 'ask' } | { page: 'product'; productId: string }

/** The page named in the address bar. Redraws when it changes. */
export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash)
  if (hash === '#/ask') return { page: 'ask' }
  const productId = productIdFrom(hash)
  return productId === null ? { page: 'home' } : { page: 'product', productId }
}
