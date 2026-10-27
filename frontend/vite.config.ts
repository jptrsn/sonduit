import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// D1 (intent 4): `base: './'` is load-bearing — one build serves the bare
// path and every Ingress prefix because the browser resolves the relative
// asset URLs in index.html against the *document* URL. The first vitest
// test (src/vite-config.test.ts) pins this value directly.
export const BASE = './'

export const config = defineConfig({
  base: BASE,
  plugins: [react()],
  build: {
    outDir: 'dist',
  },
  test: {
    environment: 'jsdom',
    setupFiles: 'src/test/setup.ts',
    // The Playwright specs in e2e/ are @playwright/test files, not vitest
    // ones — they run through `npm run test:e2e`, never `vitest run`.
    exclude: ['**/node_modules/**', '**/dist/**', 'e2e/**'],
  },
})

export default config
