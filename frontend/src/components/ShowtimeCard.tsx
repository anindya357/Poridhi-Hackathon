import type { Showtime } from '../types'
import { formatDateTime } from '../utils/format'
import { AppLink } from './AppLink'

export function ShowtimeCard({ showtime }: { showtime: Showtime }) {
  return (
    <article className="showtime-card">
      <div>
        <p className="showtime-card__time">{formatDateTime(showtime.starts_at)}</p>
        <h2>{showtime.theatre_name}</h2>
        <p className="muted">
          {showtime.theatre_location} · {showtime.screen_name}
        </p>
      </div>
      <AppLink className="button button--primary" href={`/showtimes/${showtime.id}`}>
        Choose seats
      </AppLink>
    </article>
  )
}
