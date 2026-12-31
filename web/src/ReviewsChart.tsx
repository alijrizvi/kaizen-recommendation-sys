import { useState } from 'react'

import type { MonthlyReviews } from './api/client'

const WIDTH = 600
const HEIGHT = 160
const BASE = HEIGHT - 24 // room for the month labels
const BAR = 24
const TOP = 12

function monthName(month: string, style: 'short' | 'long'): string {
  const date = new Date(`${month}-01T00:00:00Z`)
  return date.toLocaleDateString('en-US', {
    month: style,
    timeZone: 'UTC',
    ...(style === 'long' && { year: 'numeric' }),
  })
}

export default function ReviewsChart({ months }: { months: MonthlyReviews[] }) {
  const [active, setActive] = useState<number | null>(null)
  const max = Math.max(...months.map((m) => m.reviews), 1)
  const slot = WIDTH / months.length
  const shown = active === null ? undefined : months[active]

  return (
    <figure>
      <figcaption>Reviews per month</figcaption>
      <p className="muted">
        {shown
          ? `${monthName(shown.month, 'long')}: ${shown.reviews.toLocaleString('en-US')} reviews`
          : `Busiest month: ${max.toLocaleString('en-US')} reviews. Point at a bar for its number.`}
      </p>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label="Bar chart of reviews per month; numbers in the table below">
        {months.map((m, i) => {
          const height = (m.reviews / max) * (BASE - TOP)
          const r = Math.min(4, height)
          const x = i * slot + (slot - BAR) / 2
          return (
            <g key={m.month} onPointerEnter={() => setActive(i)} onPointerLeave={() => setActive(null)}>
              <rect x={i * slot} y={0} width={slot} height={HEIGHT} fill="transparent" />
              {m.reviews > 0 && (
                <path
                  className={active === null || active === i ? 'bar' : 'bar dim'}
                  d={`M${x},${BASE} v${r - height} q0,${-r} ${r},${-r} h${BAR - 2 * r} q${r},0 ${r},${r} v${height - r} z`}
                />
              )}
              <text x={x + BAR / 2} y={HEIGHT - 6} textAnchor="middle">
                {monthName(m.month, 'short')}
              </text>
            </g>
          )
        })}
        <line className="baseline" x1={0} x2={WIDTH} y1={BASE} y2={BASE} />
      </svg>
      <details>
        <summary>Show as a table</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col">Reviews</th>
            </tr>
          </thead>
          <tbody>
            {months.map((m) => (
              <tr key={m.month}>
                <td>{monthName(m.month, 'long')}</td>
                <td>{m.reviews.toLocaleString('en-US')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}
