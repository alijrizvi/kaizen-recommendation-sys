import type { ProductPick } from './api/client'

type Props = {
  pick: ProductPick
  asOf: string
  percentageShown: boolean
}

export default function PickCard({ pick, asOf, percentageShown }: Props) {
  const price = pick.price === null ? 'Price unavailable' : `$${pick.price.toFixed(2)} as of ${asOf}`

  return (
    <article>
      <h2>{`#${pick.rank} ${pick.product_name}`}</h2>
      <p>
        <strong className="advice" data-decision={pick.decision}>
          {pick.decision}
        </strong>{' '}
        <span>{pick.decision_reason}</span>
      </p>
      <p>{`${pick.brand ?? 'Unknown brand'} · ${pick.category}`}</p>
      <p>{price}</p>
      {percentageShown && pick.best_match_pct !== null && <p>{`${pick.best_match_pct.toFixed(1)}% match`}</p>}
    </article>
  )
}
