import { AppLink } from './components/AppLink'
import { BookingPage } from './pages/BookingPage'
import { ConfirmationPage } from './pages/ConfirmationPage'
import { MoviesPage } from './pages/MoviesPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { SeatMapPage } from './pages/SeatMapPage'
import { ShowtimesPage } from './pages/ShowtimesPage'
import { useRoute } from './router'

function CurrentPage() {
  const route = useRoute()
  if (route.page === 'movies') return <MoviesPage />
  if (route.page === 'showtimes') return <ShowtimesPage movieId={route.movieId} />
  if (route.page === 'seats') return <SeatMapPage showtimeId={route.showtimeId} />
  if (route.page === 'booking') return <BookingPage bookingId={route.bookingId} />
  if (route.page === 'confirmation') return <ConfirmationPage bookingId={route.bookingId} />
  return <NotFoundPage />
}

function App() {
  return (
    <div className="app-frame">
      <header className="site-header">
        <AppLink className="brand" href="/" aria-label="CinemaSeat home">
          <span className="brand__mark" aria-hidden="true">C</span>
          <span>CinemaSeat</span>
        </AppLink>
        <span className="site-header__tagline">Fast seats. Fair booking.</span>
      </header>
      <CurrentPage />
      <footer className="site-footer">
        <span>CinemaSeat</span>
        <span>Concurrency-safe cinema booking</span>
      </footer>
    </div>
  )
}

export default App
