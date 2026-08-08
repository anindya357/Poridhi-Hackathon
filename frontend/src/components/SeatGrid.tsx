import type { Seat } from '../types'
import { SeatButton } from './SeatButton'

interface SeatGridProps {
  seats: Seat[]
  selectedSeatId: string | null
  onSelect: (seat: Seat) => void
}

export function SeatGrid({ seats, selectedSeatId, onSelect }: SeatGridProps) {
  const rows = new Map<string, Seat[]>()
  for (const seat of seats) {
    const row = rows.get(seat.row_label) ?? []
    row.push(seat)
    rows.set(seat.row_label, row)
  }

  return (
    <div className="seat-map" aria-label="Cinema seat map">
      <div className="screen" aria-hidden="true">
        <span>Screen</span>
      </div>
      <div className="seat-map__scroll">
        {[...rows.entries()].map(([rowLabel, rowSeats]) => (
          <div className="seat-row" key={rowLabel}>
            <span className="seat-row__label">{rowLabel}</span>
            <div className="seat-row__seats">
              {rowSeats.map((seat) => (
                <SeatButton
                  key={seat.seat_id}
                  seat={seat}
                  selected={seat.seat_id === selectedSeatId}
                  onSelect={onSelect}
                />
              ))}
            </div>
            <span className="seat-row__label" aria-hidden="true">
              {rowLabel}
            </span>
          </div>
        ))}
      </div>
      <div className="seat-legend" aria-label="Seat legend">
        <span><i className="legend-swatch legend-swatch--available" />Available</span>
        <span><i className="legend-swatch legend-swatch--selected" />Selected</span>
        <span><i className="legend-swatch legend-swatch--held" />Held</span>
        <span><i className="legend-swatch legend-swatch--booked" />Booked</span>
      </div>
    </div>
  )
}
