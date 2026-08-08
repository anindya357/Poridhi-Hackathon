import { useCallback, useEffect, useState } from 'react'

import { api, errorMessage } from '../api/client'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingState } from '../components/LoadingState'
import { MovieCard } from '../components/MovieCard'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import type { Movie } from '../types'

export function MoviesPage() {
  useDocumentTitle('Now showing')
  const [movies, setMovies] = useState<Movie[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [requestKey, setRequestKey] = useState(0)
  const retry = useCallback(() => setRequestKey((value) => value + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    api.movies(controller.signal)
      .then((response) => setMovies(response.movies))
      .catch((requestError: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(requestError))
      })
    return () => controller.abort()
  }, [requestKey])

  return (
    <main className="page-shell">
      <section className="hero">
        <div>
          <p className="eyebrow">Now showing</p>
          <h1>Your next story starts with one seat.</h1>
          <p className="lede">Choose a movie, find a showtime, and hold your seat in seconds.</p>
        </div>
        <div className="hero__ticket" aria-hidden="true">
          <span>Tonight</span>
          <strong>One seat</strong>
          <small>No account needed</small>
        </div>
      </section>

      {error && <ErrorBanner message={error} onRetry={retry} />}
      {!movies && !error && <LoadingState label="Loading movies…" />}
      {movies?.length === 0 && (
        <div className="empty-state">
          <h2>No movies are showing yet</h2>
          <p>Check back soon for the next screening.</p>
          <button className="button button--secondary" type="button" onClick={retry}>Refresh</button>
        </div>
      )}
      {movies && movies.length > 0 && (
        <section className="section-block" aria-labelledby="movies-heading">
          <div className="section-heading">
            <div>
              <p className="meta-label">CinemaSeat selection</p>
              <h2 id="movies-heading">Pick a movie</h2>
            </div>
            <p>{movies.length} films</p>
          </div>
          <div className="movie-grid">
            {movies.map((movie) => <MovieCard key={movie.id} movie={movie} />)}
          </div>
        </section>
      )}
    </main>
  )
}
