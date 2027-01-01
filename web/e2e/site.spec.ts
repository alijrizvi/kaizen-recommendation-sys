import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

// Anything the browser complains about (a blocked script, a failed request) fails the test.
test.beforeEach(({ page }) => {
  page.on('console', (message) => expect.soft(message.type(), message.text()).not.toBe('error'))
  page.on('pageerror', (error) => expect.soft(error.message).toBe(''))
})

test('choose a shopper, open a product, and come back', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '#1 Quiet Headphones (demo)' })).toBeVisible()
  await expect(page.getByRole('article').last()).toContainText('Skip') // Skips are listed last

  await page.getByLabel('Shopping as').selectOption('Shopper 2')
  await page.getByRole('link', { name: /Paper Tablet/ }).click()
  await expect(page.getByRole('heading', { name: 'Paper Tablet (demo)' })).toBeVisible()
  await expect(page.getByRole('article').getByText('Ratings are slipping')).toBeVisible()
  await expect(page.getByRole('article').getByText('$329.00 as of 2023-01-01')).toBeVisible()

  await page.goBack()
  await expect(page.getByLabel('Shopping as')).toHaveValue('shopper-2')
})

test('ask a question with a free allowance', async ({ page }) => {
  await page.goto('/#/ask')
  await page.getByRole('button', { name: 'What should I buy?' }).click()
  await page.getByRole('button', { name: 'Ask', exact: true }).click()

  await expect(page.getByText(/\[Demo answer\].*Quiet Headphones/)).toBeVisible()
  await expect(page.getByText('Checked against: recommend')).toBeVisible()
  await expect(page.getByText(/Free allowance used: [1-9]/)).toBeVisible()
})

test('a suspicious product explains itself', async ({ page }) => {
  await page.goto('/#/product/D6')
  await expect(page.getByText(/possible scam listing/)).toBeVisible()
  await expect(page.getByText(/ratings are hidden/i)).toBeVisible()
})

for (const colorScheme of ['light', 'dark'] as const) {
  for (const [name, path] of [['Picks', '/'], ['Product', '/#/product/D1'], ['Ask', '/#/ask']]) {
    test(`${name} is accessible and fits a phone (${colorScheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width: 360, height: 740 })
      await page.goto(path ?? '/')
      await expect(page.getByRole('article').first()).toBeVisible()

      const { violations } = await new AxeBuilder({ page }).analyze()
      expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
    })
  }
}
