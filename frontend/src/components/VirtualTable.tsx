import { useEffect, useRef } from 'react'
import type { MouseEvent, ReactNode } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import {
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material'

export interface VirtualColumn<R> {
  id: string
  header: ReactNode
  renderCell: (row: R, index: number) => ReactNode
  align?: 'left' | 'right'
}

export interface VirtualTableProps<R> {
  rows: R[]
  columns: VirtualColumn<R>[]
  getRowKey: (row: R, index: number) => string | number
  height?: number
  onRowClick?: (row: R, index: number) => void
  onRowContextMenu?: (row: R, index: number, event: MouseEvent) => void
  onApproachBottom?: () => void
}

const ROW_HEIGHT = 56
const OVERSCAN = 10
const APPROACH_MARGIN = 10
const DEFAULT_HEIGHT = 480

// D4: the one dumb virtualized renderer every central view reuses. Fixed
// 56 px rows are estimated, never DOM-measured — the spacer pattern keeps
// MUI Table semantics (header + spacer rows + only the visible rows) so the
// review grounding stays MUI, and the total height is deterministic.
export function VirtualTable<R>({
  rows,
  columns,
  getRowKey,
  height = DEFAULT_HEIGHT,
  onRowClick,
  onRowContextMenu,
  onApproachBottom,
}: VirtualTableProps<R>) {
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: OVERSCAN,
  })

  const items = virtualizer.getVirtualItems()
  const first = items[0]
  const last = items[items.length - 1]
  const topPad = first !== undefined ? first.start : 0
  const bottomPad = last !== undefined ? Math.max(0, virtualizer.getTotalSize() - last.end) : 0

  // The load-more hook (unit-05's pagination contract): fires when the last
  // *visible* item's index is within APPROACH_MARGIN of the end, at most once
  // per distinct rows.length. Deliberately no dependency array — scrolling
  // re-renders without changing anything here; the ref keyed on rows.length
  // is the entire guard, so after the parent appends rows it may fire again.
  const firedLengthRef = useRef<number | null>(null)
  useEffect(() => {
    if (onApproachBottom === undefined || rows.length === 0) {
      return
    }
    if (firedLengthRef.current === rows.length) {
      return
    }
    const lastItem = virtualizer.getVirtualItems().at(-1)
    if (lastItem !== undefined && lastItem.index >= rows.length - 1 - APPROACH_MARGIN) {
      firedLengthRef.current = rows.length
      onApproachBottom()
    }
  })

  return (
    <TableContainer
      ref={scrollRef}
      data-testid="virtual-scroll"
      style={{ height, overflow: 'auto' }}
    >
      <Table>
        <TableHead>
          <TableRow>
            {columns.map((column) => (
              <TableCell key={column.id} align={column.align}>
                {column.header}
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        {rows.length > 0 && (
          <TableBody>
            <TableRow data-testid="top-spacer">
              <TableCell colSpan={columns.length} sx={{ p: 0 }} style={{ height: topPad }} />
            </TableRow>
            {items.map((item) => {
              const row = rows[item.index]
              return (
                <TableRow
                  key={getRowKey(row, item.index)}
                  data-index={item.index}
                  style={{
                    height: ROW_HEIGHT,
                    ...(onRowClick !== undefined ? { cursor: 'pointer' } : null),
                  }}
                  onClick={onRowClick !== undefined ? () => onRowClick(row, item.index) : undefined}
                  onContextMenu={
                    onRowContextMenu !== undefined
                      ? (event) => {
                          event.preventDefault()
                          onRowContextMenu(row, item.index, event)
                        }
                      : undefined
                  }
                >
                  {columns.map((column) => (
                    <TableCell key={column.id} align={column.align}>
                      {column.renderCell(row, item.index)}
                    </TableCell>
                  ))}
                </TableRow>
              )
            })}
            <TableRow data-testid="bottom-spacer">
              <TableCell colSpan={columns.length} sx={{ p: 0 }} style={{ height: bottomPad }} />
            </TableRow>
          </TableBody>
        )}
      </Table>
      {rows.length === 0 && (
        <Typography color="text.secondary" sx={{ p: 2 }}>
          No rows to display
        </Typography>
      )}
    </TableContainer>
  )
}

export default VirtualTable
