import { useEffect, useState } from 'react'

import Advice from './Advice'
import { getProduct } from './api/client'
import type { ProductPage } from './api/client'
import GeoArt from './GeoArt'
import ReviewsChart from './ReviewsChart'

const stars = (value: number | null) => (value === null ? 'Not enough data' : `${value.toFixed(2)} out of 5`)
const percent = (share: number | null) => (share === null ? 'Not enough data' : `${(share * 100).toFixed(0)}%`)

function priceLevel(percentile: number | null): string {
  if (percentile === null) return 'Not enough data'
  return `Costs more than ${percentile.toFixed(0)}% of its category`
}

export default function Product({ productId }: { productId: string }) {
  const [page, setPage] = useState<ProductPage | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let ignore = false
    getProduct(productId)
      .then((p) => {
        if (!ignore) setPage(p)
      })
      .catch((e: Error) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
  }, [productId])

  return (
    <>
      <p>
        <a href="#/">Back to picks</a>
      </p>
      {error && <p role="alert">Something went wrong: {error}</p>}
      {!error && !page && <p role="status">Loading…</p>}
      {page && (
        <article className="product">
          <GeoArt seed={page.product_id} columns={6} rows={1} />
          <h2>{page.product_name}</h2>
          <p>{`${page.brand ?? 'Unknown brand'} · ${page.category}`}</p>
          <p>{page.price === null ? 'Price unavailable' : `$${page.price.toFixed(2)} as of ${page.as_of}`}</p>
          <Advice label={page.decision} reason={page.decision_reason} />
          {page.warnings.map((w) => (
            <p key={w}>Warning: {w}</p>
          ))}
          {page.warnings.length > 0 ? (
            <p>Ratings are hidden because this listing looks suspicious.</p>
          ) : (
            <dl>
              <div>
                <dt>Average rating</dt>
                <dd>{stars(page.avg_rating)}</dd>
              </div>
              <div>
                <dt>Fair rating</dt>
                <dd>{stars(page.fair_rating)}</dd>
              </div>
              <div>
                <dt>Reviews</dt>
                <dd>{page.review_count === null ? 'Not enough data' : page.review_count.toLocaleString('en-US')}</dd>
              </div>
              <div>
                <dt>Verified purchases</dt>
                <dd>{percent(page.verified_share)}</dd>
              </div>
              <div>
                <dt>Price level</dt>
                <dd>{priceLevel(page.price_percentile)}</dd>
              </div>
            </dl>
          )}
          <ReviewsChart months={page.monthly_reviews} />
          <p className="muted">
            Based on reviews before {page.as_of}. Fair rating pulls products with few reviews towards their category's
            average. The label is advice, not based on your budget. The decision is yours.
          </p>
        </article>
      )}
    </>
  )
}
