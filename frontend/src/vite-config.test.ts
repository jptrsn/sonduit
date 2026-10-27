// @vitest-environment node
// (Importing the vite config pulls in esbuild, which asserts node realm
// invariants — this test pins config values and needs no DOM.)
import { describe, expect, it } from 'vitest'
import { BASE, config } from '../vite.config'

// D1 pin (criterion 1): one build serves the bare path and every Ingress
// prefix. `base: './'` keeps the built index.html's asset references
// relative (./assets/…), so the browser resolves them against the document
// URL — the prefixed e2e (e2e/app-shell.spec.ts) proves that live; with
// `base: '/'` the assets would 404 under the prefix.
describe('vite config (D1)', () => {
  it('is exported with the document-relative base', () => {
    expect(BASE).toBe('./')
    expect(config.base).toBe('./')
  })

  it('outputs to dist — the path resolve_static_dir() prefers (invariant 24)', () => {
    expect(config.build?.outDir).toBe('dist')
  })
})
