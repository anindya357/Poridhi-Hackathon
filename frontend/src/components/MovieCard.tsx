import type { Movie } from '../types'
import { AppLink } from './AppLink'

export function MovieCard({ movie }: { movie: Movie }) {
  return (
    <article className="movie-card">
      <AppLink className="movie-card__poster" href={`/movies/${movie.id}`} aria-label={movie.title}>
        {movie.poster_url ? (
          <img
            src={movie.poster_url}
            alt=""
            loading="lazy"
            onError={(event) => {
              event.currentTarget.hidden = true
            }}
          />
        ) : null}
        <span className="movie-card__monogram" aria-hidden="true">
          {movie.title.slice(0, 1)}
        </span>
      </AppLink>
      <div className="movie-card__body">
        <p className="meta-label">Now showing</p>
        <h2>{movie.title}</h2>
        <p className="muted">
          {movie.duration_minutes ? `${movie.duration_minutes} minutes` : 'Duration unavailable'}
        </p>
        <AppLink className="text-link" href={`/movies/${movie.id}`}>
          View showtimes <span aria-hidden="true">→</span>
        </AppLink>
      </div>
    </article>
  )
}
