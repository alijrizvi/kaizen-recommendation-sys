// Decorative geometric tiles. The seed picks shapes and colors, so a product always looks the same.
const COLORS = ['red', 'ochre', 'navy', 'ink', 'mist']

// Each shape fills a 100 x 100 tile; `turn` (0-3 quarter turns) gives the variety.
const SHAPES = [
  'M0,0 H100 L0,100 Z', // triangle
  'M0,0 H100 A100,100 0 0 1 0,100 Z', // quarter circle
  'M0,0 H100 A50,50 0 0 1 0,0 Z', // half circle
  'M0,100 A100,100 0 0 1 100,0 A100,100 0 0 1 0,100 Z', // leaf
  'M50,0 L100,50 L50,100 L0,50 Z', // diamond
]

/** A repeatable stream of whole numbers from a text seed (FNV-1a hash, then xorshift). */
function numbersFrom(seed: string): (below: number) => number {
  let h = 2166136261
  for (const char of seed) h = Math.imul(h ^ char.charCodeAt(0), 16777619)
  h ||= 1
  return (below) => {
    h ^= h << 13
    h ^= h >>> 17
    h ^= h << 5
    return (h >>> 0) % below
  }
}

type Props = { seed: string; columns: number; rows: number }

export default function GeoArt({ seed, columns, rows }: Props) {
  const next = numbersFrom(seed)
  next(1) // the first number after a short seed is the least mixed
  const ring = next(columns * rows) // exactly one tile is a target of rings: the focal point

  return (
    <svg className="art" viewBox={`0 0 ${columns * 100} ${rows * 100}`} aria-hidden="true">
      {Array.from({ length: columns * rows }, (_, i) => {
        const back = next(COLORS.length)
        const front = (back + 1 + next(COLORS.length - 1)) % COLORS.length
        const shape = SHAPES[next(SHAPES.length)]
        const turn = next(4) * 90
        return (
          <g key={i} transform={`translate(${(i % columns) * 100} ${Math.floor(i / columns) * 100})`}>
            <rect width="100" height="100" className={COLORS[back]} />
            {i === ring ? (
              <>
                <circle cx="50" cy="50" r="38" className={COLORS[front]} />
                <circle cx="50" cy="50" r="22" className={COLORS[back]} />
                <circle cx="50" cy="50" r="9" className={COLORS[front]} />
              </>
            ) : (
              <path d={shape} transform={`rotate(${turn} 50 50)`} className={COLORS[front]} />
            )}
          </g>
        )
      })}
    </svg>
  )
}
