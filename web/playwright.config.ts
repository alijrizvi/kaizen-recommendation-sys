import { defineConfig } from '@playwright/test'

// Real-browser tests against the built site on made-up data (kaizen.demo): no key, no cost.
// Uses the installed Google Chrome, which GitHub's Ubuntu runners also have.
export default defineConfig({
  testDir: './e2e',
  reporter: 'list',
  use: { baseURL: 'http://127.0.0.1:8100', channel: 'chrome', trace: 'retain-on-failure' },
  webServer: {
    command: 'uv run python scripts/demo_site.py',
    cwd: '..',
    url: 'http://127.0.0.1:8100/api/health',
    timeout: 60_000,
  },
})
