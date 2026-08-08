import { AppLink } from '../components/AppLink'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

export function NotFoundPage() {
  useDocumentTitle('Page not found')
  return (
    <main className="page-shell not-found">
      <p className="eyebrow">404</p>
      <h1>This screening ended.</h1>
      <p className="lede">The page you requested does not exist.</p>
      <AppLink className="button button--primary" href="/">Back to movies</AppLink>
    </main>
  )
}
