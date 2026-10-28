import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { RouterProvider } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createAppRouter } from './router'
import { stubFetch } from './test/fetch-stub'
import { providersList } from './test/fixtures'

const SECTION_LABELS = ['Library', 'Providers', 'Smart Playlists', 'Static Playlists']

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.location.hash = ''
})

// Mirrors src/main.tsx: ThemeProvider (default theme) + hash router.
function renderApp() {
  return render(
    <ThemeProvider theme={createTheme()}>
      <RouterProvider router={createAppRouter()} />
    </ThemeProvider>,
  )
}

describe('app shell (D3 / FR-1.1, criterion 2)', () => {
  it('renders the drawer with all four sections, the app bar, and the central pane', async () => {
    window.location.hash = '#/library'
    renderApp()
    const nav = await screen.findByRole('navigation', { name: 'Sonduit sections' })
    for (const label of SECTION_LABELS) {
      expect(within(nav).getByRole('link', { name: label })).toBeInTheDocument()
    }
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByRole('main')).toBeInTheDocument()
  })

  it('titles the app bar with the current view', async () => {
    window.location.hash = '#/library'
    renderApp()
    expect(await screen.findByRole('heading', { level: 1, name: 'Library' })).toBeInTheDocument()
  })

  it('redirects #/ to #/library and renders the Library placeholder', async () => {
    window.location.hash = ''
    renderApp()
    expect(await screen.findByText(/Library placeholder/)).toBeInTheDocument()
    // Hash-routed (D1): the redirect lands in the hash, not the pathname.
    expect(window.location.hash).toBe('#/library')
    expect(window.location.pathname).toBe('/')
  })

  it('navigates from the drawer by hash and lists providers with the inactive state', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: providersList }))
    window.location.hash = '#/library'
    renderApp()
    const nav = await screen.findByRole('navigation', { name: 'Sonduit sections' })
    await userEvent.click(within(nav).getByRole('link', { name: 'Providers' }))

    expect(await screen.findByRole('heading', { level: 1, name: 'Providers' })).toBeInTheDocument()
    expect(window.location.hash).toBe('#/providers')

    const list = await screen.findByRole('list', { name: 'music providers' })
    expect(within(list).getByText('Local Files')).toBeInTheDocument()
    expect(within(list).getByText('Spotify')).toBeInTheDocument()
    // Tidal is inactive in the mock MA fixtures → rendered in a disabled state.
    const tidalButton = within(list).getByRole('button', { name: /Tidal/ })
    expect(tidalButton).toHaveAttribute('aria-disabled', 'true')
    expect(tidalButton).toHaveTextContent('inactive')

    // The client sent no identity header on that fetch (D7).
    const headers = new Headers((calls[0]?.init.headers as HeadersInit | undefined) ?? {})
    expect(headers.has('x-remote-user-id')).toBe(false)
  })
})
