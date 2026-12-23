import { formatNumber } from './format'

// Recharts paints its own white box, unreadable in the dark theme.
// DE: Recharts malt sonst einen weißen Kasten, im dunklen Thema unlesbar.
export const TOOLTIP_STYLE = {
  contentStyle: {
    background: 'var(--surface-2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
  },
  labelStyle: { color: 'var(--text)' },
  itemStyle: { color: 'var(--text)' },
  cursor: { fill: 'var(--court-invisible)', stroke: 'var(--border)' },
}

export const oneDecimal = (value: number | string) => formatNumber(Number(value), 1)
