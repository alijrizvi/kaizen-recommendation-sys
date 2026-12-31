import Advice from './Advice'
import type { ProductPick } from './api/client'
import GeoArt from './GeoArt'
import { productLink } from './route'

type Props = {
  pick: ProductPick
  asOf: string
  percentageShown: boolean
}

export default function PickCard({ pick, asOf, percentageShown }: Props) {
  const price = pick.price === null ? 'Price unavailable' : `$${pick.price.toFixed(2)} as of ${asOf}`

  return (
    <article className="pick">
      <GeoArt seed={pick.product_id} columns={2} rows={2} />
      <div>
        <h2>
          <a href={productLink(pick.product_id)}>{`#${pick.rank} ${pick.product_name}`}</a>
        </h2>
        <Advice label={pick.decision} reason={pick.decision_reason} />
        <p>{`${pick.brand ?? 'Unknown brand'} · ${pick.category}`}</p>
        <p>{price}</p>
        {percentageShown && pick.best_match_pct !== null && <p>{`${pick.best_match_pct.toFixed(1)}% match`}</p>}
      </div>
    </article>
  )
}
