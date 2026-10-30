import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { Artwork } from './Artwork'

// The mock MA's imageproxy URLs (e2e criterion 3): the mock does not serve
// images, so the onError fallback is the live path for every artwork.
const IMAGEPROXY_URL = 'http://127.0.0.1:12291/imageproxy/9f3a2c'

afterEach(cleanup)

// Unit spec, criterion 3: "Artwork (vitest): artwork_url present → <img>
// with exactly that src; null → placeholder, no <img>; a simulated onError
// → placeholder (tests)."
describe('Artwork (D8) — criterion 3', () => {
  it('artwork_url present → <img> with exactly that src', () => {
    render(<Artwork src={IMAGEPROXY_URL} alt="Midnight City cover" />)
    const img = screen.getByTestId('artwork-img')
    expect(img).toHaveAttribute('src', IMAGEPROXY_URL)
    expect(img).toHaveAttribute('alt', 'Midnight City cover')
    expect(screen.queryByTestId('artwork-placeholder')).toBeNull()
  })

  it('defaults alt to the empty string', () => {
    render(<Artwork src={IMAGEPROXY_URL} />)
    expect(screen.getByTestId('artwork-img')).toHaveAttribute('alt', '')
  })

  it('artwork_url null (or empty) → placeholder, no <img>', () => {
    render(<Artwork src={null} />)
    expect(screen.getByTestId('artwork-placeholder')).toBeInTheDocument()
    expect(screen.queryByTestId('artwork-img')).toBeNull()

    cleanup()
    render(<Artwork src="" />)
    expect(screen.getByTestId('artwork-placeholder')).toBeInTheDocument()
    expect(screen.queryByTestId('artwork-img')).toBeNull()
  })

  it('a simulated onError → placeholder (swallowed, never a broken-image icon)', () => {
    render(<Artwork src={IMAGEPROXY_URL} />)
    fireEvent.error(screen.getByTestId('artwork-img'))
    expect(screen.getByTestId('artwork-placeholder')).toBeInTheDocument()
    expect(screen.queryByTestId('artwork-img')).toBeNull()
  })
})
