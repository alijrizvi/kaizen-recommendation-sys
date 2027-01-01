import { useEffect, useRef, useState } from 'react'

import { IS_DEMO } from './api/client'
import Ask from './Ask'
import GeoArt from './GeoArt'
import Home from './Home'
import Product from './Product'
import { useRoute } from './route'

const TITLES = { home: 'Picks · Kaizen', ask: 'Ask · Kaizen', product: 'Product · Kaizen' }

export default function App() {
  const route = useRoute()
  const [user, setUser] = useState('')
  const main = useRef<HTMLElement>(null)
  const place = route.page === 'product' ? route.productId : route.page
  const lastPlace = useRef(place)

  // A page change inside the app is silent to screen readers and keeps the old scroll position,
  // so name the page and move focus to its top, as a real page load would.
  useEffect(() => {
    document.title = TITLES[route.page]
    if (lastPlace.current !== place) main.current?.focus()
    lastPlace.current = place
  }, [route.page, place])

  return (
    <main ref={main} tabIndex={-1}>
      <header>
        <div>
          <h1>Kaizen</h1>
          <p>What to buy, when to buy it, and when not to.</p>
        </div>
        <GeoArt seed="kaizen-5" columns={4} rows={1} />
      </header>
      {IS_DEMO && (
        <p className="demo-note">
          Demo with made-up products. <a href="https://github.com/alijrizvi/kaizen-recommendation-sys">See the code on GitHub</a>
        </p>
      )}
      <nav>
        <a href="#/" aria-current={route.page === 'home' ? 'page' : undefined}>
          Picks
        </a>
        <a href="#/ask" aria-current={route.page === 'ask' ? 'page' : undefined}>
          Ask
        </a>
      </nav>
      {/* Home and Ask are hidden, not removed, so the shopper, answer and key are still there on the way back. */}
      <div hidden={route.page !== 'home'}>
        <Home user={user} onUserChange={setUser} />
      </div>
      <div hidden={route.page !== 'ask'}>
        <Ask user={user} />
      </div>
      {route.page === 'product' && <Product key={route.productId} productId={route.productId} />}
    </main>
  )
}
