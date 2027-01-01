import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

test('every page works without a server, and says it is a demo', async ({ page }) => {
  const outside: string[] = []
  page.on('request', (r) => !r.url().startsWith('http://127.0.0.1:8102/kaizen-recommendation-sys/') && outside.push(r.url()))
  page.on('response', (r) => expect.soft(r.status(), r.url()).toBeLessThan(400))

  await page.goto('./')
  await expect(page.getByText('Demo with made-up products.')).toBeVisible()
  await page.getByLabel('Shopping as').selectOption('Shopper 3')
  for (const name of await page.getByRole('article').getByRole('link').allInnerTexts()) {
    await page.getByRole('link', { name, exact: true }).click()
    await expect(page.getByText('Reviews per month')).toBeVisible()
    await page.getByRole('link', { name: 'Back to picks' }).click()
  }
  expect(outside).toEqual([]) // nothing leaves the page's own address
})

test('Ask answers each example, never asks for a key, and is honest about its limits', async ({ page }) => {
  await page.goto('./#/ask')
  await expect(page.getByText(/no ai is called/i)).toBeVisible()
  await expect(page.getByLabel(/OpenAI key/)).toHaveCount(0)

  for (const example of ['What should I buy?', 'Which laptops have the best ratings?', 'Which headphones are getting more popular?']) {
    await page.getByRole('button', { name: example }).click()
    await page.getByRole('button', { name: 'Ask', exact: true }).click()
    await expect(page.getByRole('heading', { name: example })).toBeVisible()
    await expect(page.getByText(/\[Demo answer\]/)).toBeVisible()
  }

  await page.getByLabel('Your question').fill('Something else?')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('only answer the three example questions')
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
})
