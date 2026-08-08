import { useEffect, useState } from 'react'

export type Route =
  | { page: 'movies' }
  | { page: 'showtimes'; movieId: string }
  | { page: 'seats'; showtimeId: string }
  | { page: 'booking'; bookingId: string }
  | { page: 'confirmation'; bookingId: string }
  | { page: 'not-found' }

function parsePath(pathname: string): Route {
  const parts = pathname.split('/').filter(Boolean)
  if (parts.length === 0) return { page: 'movies' }
  if (parts.length === 2 && parts[0] === 'movies') {
    return { page: 'showtimes', movieId: decodeURIComponent(parts[1]) }
  }
  if (parts.length === 2 && parts[0] === 'showtimes') {
    return { page: 'seats', showtimeId: decodeURIComponent(parts[1]) }
  }
  if (parts.length === 2 && parts[0] === 'bookings') {
    return { page: 'booking', bookingId: decodeURIComponent(parts[1]) }
  }
  if (parts.length === 2 && parts[0] === 'confirmation') {
    return { page: 'confirmation', bookingId: decodeURIComponent(parts[1]) }
  }
  return { page: 'not-found' }
}

export function navigate(path: string, replace = false): void {
  window.history[replace ? 'replaceState' : 'pushState']({}, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parsePath(window.location.pathname))
  useEffect(() => {
    const update = () => setRoute(parsePath(window.location.pathname))
    window.addEventListener('popstate', update)
    return () => window.removeEventListener('popstate', update)
  }, [])
  return route
}
