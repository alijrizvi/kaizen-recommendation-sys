import { useState } from 'react'

import Ask from './Ask'
import GeoArt from './GeoArt'
import Home from './Home'
import Product from './Product'
import { useRoute } from './route'

export default function App() {
  const route = useRoute()
  const [user, setUser] = useState('')

  return (
    <main>
      <header>
        <div>
          <h1>Kaizen</h1>
          <p>What to buy, when to buy it, and when not to.</p>
        </div>
        <GeoArt seed="kaizen-5" columns={4} rows={1} />
      </header>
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
