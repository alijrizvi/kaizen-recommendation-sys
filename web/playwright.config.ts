import { defineConfig } from '@playwright/test'

// Real-browser tests on made-up data (kaizen.demo): no key, no cost.
//   site: the full app with its API        public-demo: the server-free build for GitHub Pages
// Uses the installed Google Chrome, which GitHub's Ubuntu runners also have.
const DEMO_URL = 'http://127.0.0.1:8102/kaizen-recommendation-sys/'

export default defineConfig({
  testDir: './e2e',
  reporter: 'list',
  use: { channel: 'chrome', trace: 'retain-on-failure' },
  projects: [
    { name: 'site', testMatch: 'site.spec.ts', use: { baseURL: 'http://127.0.0.1:8100' } },
    { name: 'public-demo', testMatch: 'demo.spec.ts', use: { baseURL: DEMO_URL } },
  ],
  webServer: [
    {
      command: 'uv run python scripts/demo_site.py',
      cwd: '..',
      url: 'http://127.0.0.1:8100/api/health',
      timeout: 60_000,
    },
    {
      command:
        'npx vite preview --mode demo --base /kaizen-recommendation-sys/ --outDir dist-demo --host 127.0.0.1 --port 8102 --strictPort',
      url: DEMO_URL,
      timeout: 60_000,
    },
  ],
})
