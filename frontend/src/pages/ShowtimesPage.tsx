import { useCallback, useEffect, useState } from 'react'

import { api, errorMessage } from '../api/client'
import { AppLink } from '../components/AppLink'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingState } from '../components/LoadingState'
import { ShowtimeCard } from '../components/ShowtimeCard'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import type { MovieShowtimesResponse } from '../types'

export function ShowtimesPage({ movieId }: { movieId: string }) {
  const [data, setData] = useState<MovieShowtimesResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [requestKey, setRequestKey] = useState(0)
  const retry = useCallback(() => setRequestKey((value) => value + 1), [])
  useDocumentTitle(data?.movie.title ?? 'Showtimes')

  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    api.showtimes(movieId, controller.signal)
      .then(setData)
      .catch((requestError: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(requestError))
      })
    return () => controller.abort()
  }, [movieId, requestKey])

  return (
    <main className="page-shell page-shell--narrow">
      <AppLink className="back-link" href="/">← All movies</AppLink>
      {error && <ErrorBanner message={error} onRetry={retry} />}
      {!data && !error && <LoadingState label="Finding showtimes…" />}
      {data && (
        <>
          <header className="page-header">
            <p className="eyebrow">Choose when and where</p>
            <h1>{data.movie.title}</h1>
            <p className="lede">
              {data.movie.duration_minutes ? `${data.movie.duration_minutes} minutes` : 'Feature presentation'}
            </p>
          </header>
          {data.showtimes.length === 0 ? (
            <div className="empty-state">
              <h2>No future showtimes</h2>
              <p>This movie has no scheduled screenings right now.</p>
              <AppLink className="button button--secondary" href="/">Choose another movie</AppLink>
            </div>
          ) : (
            <section className="showtime-list" aria-label="Available showtimes">
              {data.showtimes.map((showtime) => (
                <ShowtimeCard key={showtime.id} showtime={showtime} />
              ))}
            </section>
          )}
        </>
      )}
    </main>
  )
}
