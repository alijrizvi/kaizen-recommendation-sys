import GeoArt from './GeoArt'
import Home from './Home'
import Product from './Product'
import { useProductId } from './route'

export default function App() {
  const productId = useProductId()

  return (
    <main>
      <header>
        <div>
          <h1>Kaizen</h1>
          <p>What to buy, when to buy it, and when not to.</p>
        </div>
        <GeoArt seed="kaizen-5" columns={4} rows={1} />
      </header>
      {/* Home is hidden, not removed, so the chosen shopper is still there on the way back. */}
      <div hidden={productId !== null}>
        <Home />
      </div>
      {productId !== null && <Product key={productId} productId={productId} />}
    </main>
  )
}
