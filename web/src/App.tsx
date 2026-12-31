import Home from './Home'
import Product from './Product'
import { useProductId } from './route'

export default function App() {
  const productId = useProductId()

  return (
    <main>
      <h1>Kaizen</h1>
      {/* Home is hidden, not removed, so the chosen shopper is still there on the way back. */}
      <div hidden={productId !== null}>
        <Home />
      </div>
      {productId !== null && <Product key={productId} productId={productId} />}
    </main>
  )
}
