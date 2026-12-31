// Two pages, so the address after "#" is enough: no routing library needed.
//   #/product/B0123  -> that product;  anything else -> Home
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

/** The product id in the address bar, or null on Home. Redraws the page when it changes. */
export function useProductId(): string | null {
  return productIdFrom(useSyncExternalStore(subscribe, () => window.location.hash))
}
