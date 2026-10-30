import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { VirtualTable } from './VirtualTable'
import type { VirtualColumn, VirtualTableProps } from './VirtualTable'
import { fireResize, fireScroll, stubViewportRect } from '../test/virtual'

const ROW_HEIGHT = 56
const VIEWPORT_HEIGHT = 480

interface TestRow {
  id: number
  label: string
}

function makeRows(count: number): TestRow[] {
  return Array.from({ length: count }, (_, index) => ({ id: index, label: `row-${index}` }))
}

const columns: VirtualColumn<TestRow>[] = [
  { id: 'label', header: 'Label', renderCell: (row) => row.label },
]

function prime(scroller: HTMLElement, rowCount: number): void {
  stubViewportRect(scroller, VIEWPORT_HEIGHT, rowCount * ROW_HEIGHT)
  fireResize()
}

function spacerHeight(testId: string): number {
  const cell = screen.getByTestId(testId).querySelector('td') as HTMLElement
  return parseFloat(cell.style.height)
}

function renderTable(props: Partial<VirtualTableProps<TestRow>> = {}) {
  const rows = props.rows ?? makeRows(1000)
  return render(
    <VirtualTable<TestRow>
      {...props}
      rows={rows}
      columns={columns}
      getRowKey={(row) => row.id}
      height={VIEWPORT_HEIGHT}
    />,
  )
}

afterEach(cleanup)

// Unit spec, criterion 1: "Virtualization (vitest): with 1000 rows in a
// fixed-height test container, the DOM contains only the visible window's
// rows plus overscan (assert getAllByRole('row') count ≪ 1000 and that it
// grows on scroll); the top spacer + bottom spacer heights sum with the
// visible rows to the virtualizer's total size (rows never overlap, nothing
// missing) (tests)."
describe('VirtualTable — criterion 1: virtualization', () => {
  it('renders only the visible window (+overscan) for 1000 rows, and the window grows on scroll', () => {
    renderTable()
    const scroller = screen.getByTestId('virtual-scroll')
    expect(scroller).toHaveStyle({ overflow: 'auto', height: '480px' })

    prime(scroller, 1000)
    const initial = screen.getAllByRole('row')
    // header + 2 spacers + visible window (480/56) + overscan — ≪ 1000.
    expect(initial.length).toBeLessThan(100)
    expect(initial.length).toBeGreaterThan(3)

    fireScroll(scroller, 49944)
    const after = screen.getAllByRole('row')
    expect(after.length).toBeGreaterThan(initial.length)
  })

  it('top spacer + visible rows + bottom spacer sum to the virtualizer total size', () => {
    renderTable()
    const scroller = screen.getByTestId('virtual-scroll')
    prime(scroller, 1000)
    fireScroll(scroller, 49944)

    const top = spacerHeight('top-spacer')
    const bottom = spacerHeight('bottom-spacer')
    const visibleRows = screen.getAllByRole('row').length - 3
    expect(top).toBeGreaterThan(0)
    expect(bottom).toBeGreaterThan(0)
    expect(visibleRows).toBeGreaterThan(0)

    const total = 1000 * ROW_HEIGHT
    expect(Math.abs(top + visibleRows * ROW_HEIGHT + bottom - total)).toBeLessThanOrEqual(ROW_HEIGHT)
  })
})

// Unit spec, criterion 2: "onApproachBottom (vitest): fires once when the
// visible window's last index is within 10 of the end, does not re-fire
// while rows.length is unchanged, fires again after the parent appends rows
// (the contract unit-05's library pagination builds on) (tests)."
describe('VirtualTable — criterion 2: onApproachBottom', () => {
  it('fires once near the end, not again while rows.length is unchanged, again after an append', () => {
    const onApproachBottom = vi.fn()
    const rows1000 = makeRows(1000)
    const { rerender } = renderTable({ rows: rows1000, onApproachBottom })
    const scroller = screen.getByTestId('virtual-scroll')
    prime(scroller, 1000)
    expect(onApproachBottom).not.toHaveBeenCalled()

    // Bottom of the 1000-row list: last visible index 999, within 10 of 999.
    fireScroll(scroller, 1000 * ROW_HEIGHT - VIEWPORT_HEIGHT)
    expect(onApproachBottom).toHaveBeenCalledTimes(1)

    // Scroll more inside the same list — rows.length unchanged → no re-fire.
    fireScroll(scroller, 1000 * ROW_HEIGHT - VIEWPORT_HEIGHT - 56)
    expect(onApproachBottom).toHaveBeenCalledTimes(1)

    // Parent appends rows: same scroll position is no longer near the end.
    const rows1100 = makeRows(1100)
    rerender(
      <VirtualTable<TestRow>
        rows={rows1100}
        columns={columns}
        getRowKey={(row) => row.id}
        height={VIEWPORT_HEIGHT}
        onApproachBottom={onApproachBottom}
      />,
    )
    expect(onApproachBottom).toHaveBeenCalledTimes(1)

    // Back to the bottom of the grown list → fires again.
    stubViewportRect(scroller, VIEWPORT_HEIGHT, 1100 * ROW_HEIGHT)
    fireScroll(scroller, 1100 * ROW_HEIGHT - VIEWPORT_HEIGHT)
    expect(onApproachBottom).toHaveBeenCalledTimes(2)
  })
})

// Unit spec, step-1 test coverage (3): empty state + row interaction callbacks.
describe('VirtualTable — empty state and row callbacks', () => {
  it('renders the "No rows to display" Typography for zero rows and never calls onApproachBottom', () => {
    const onApproachBottom = vi.fn()
    renderTable({ rows: [], onApproachBottom })
    expect(screen.getByText('No rows to display')).toBeInTheDocument()
    expect(screen.queryByTestId('top-spacer')).toBeNull()
    expect(screen.queryByTestId('bottom-spacer')).toBeNull()
    expect(onApproachBottom).not.toHaveBeenCalled()
  })

  it('row click and contextmenu callbacks receive (row, index); contextmenu is preventDefault-ed', async () => {
    const rows = makeRows(50)
    const onRowClick = vi.fn()
    const onRowContextMenu = vi.fn()
    renderTable({ rows, onRowClick, onRowContextMenu })
    prime(screen.getByTestId('virtual-scroll'), 50)

    const clickedRow = screen.getByText('row-3').closest('tr') as HTMLElement
    expect(clickedRow).toHaveStyle({ cursor: 'pointer' })
    await userEvent.click(clickedRow)
    expect(onRowClick).toHaveBeenCalledTimes(1)
    expect(onRowClick).toHaveBeenCalledWith(rows[3], 3)

    const defaultNotPrevented = fireEvent.contextMenu(
      screen.getByText('row-4').closest('tr') as HTMLElement,
    )
    expect(defaultNotPrevented).toBe(false)
    expect(onRowContextMenu).toHaveBeenCalledTimes(1)
    const [rowArg, indexArg, eventArg] = onRowContextMenu.mock.calls[0]
    expect(rowArg).toEqual(rows[4])
    expect(indexArg).toBe(4)
    expect(eventArg).toBeTruthy()
  })
})
