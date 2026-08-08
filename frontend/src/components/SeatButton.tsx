import type { Seat } from '../types'
import { formatMoney } from '../utils/format'

interface SeatButtonProps {
  seat: Seat
  selected: boolean
  onSelect: (seat: Seat) => void
}

export function SeatButton({ seat, selected, onSelect }: SeatButtonProps) {
  const unavailable = seat.status !== 'AVAILABLE'
  const stateLabel = unavailable ? seat.status.toLowerCase() : selected ? 'selected' : 'available'
  return (
    <button
      className={`seat seat--${stateLabel}`}
      type="button"
      disabled={unavailable}
      aria-pressed={selected}
      aria-label={`${seat.label}, ${stateLabel}, ${formatMoney(seat.price_minor, seat.currency)}`}
      title={`${seat.label} · ${formatMoney(seat.price_minor, seat.currency)}`}
      onClick={() => onSelect(seat)}
    >
      {seat.label}
    </button>
  )
}
