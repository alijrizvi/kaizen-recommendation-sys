import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  // In dev, /api/... goes to the local FastAPI server (scripts/serve_api.py), so no CORS setup.
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  test: {
    include: ['src/**/*.test.{ts,tsx}'], // e2e/ belongs to Playwright
    environment: 'jsdom',
    setupFiles: './src/setupTests.ts',
  },
})
