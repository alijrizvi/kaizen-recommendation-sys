import { render } from '@testing-library/react'
import { expect, test } from 'vitest'

import GeoArt from './GeoArt'

const draw = (seed: string) => render(<GeoArt seed={seed} columns={2} rows={2} />).container.innerHTML

test('a product always gets the same art, and different products differ', () => {
  expect(draw('P1')).toBe(draw('P1'))
  expect(new Set(['P1', 'P2', 'P3', 'P4', 'P5'].map(draw)).size).toBe(5)
})

test('is decoration, so screen readers skip it', () => {
  const { container } = render(<GeoArt seed="P1" columns={2} rows={2} />)

  expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
})
